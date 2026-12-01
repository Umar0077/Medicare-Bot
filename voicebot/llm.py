"""LLM provider interface and OpenRouter implementation with structured validation."""

from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

import httpx
from openai import AsyncOpenAI

from .config import LLMConfig
from .models import ConversationState, CustomerIntent, MedicareCoverage
from .nlu import is_prompt_injection, redact_sensitive_info

logger = logging.getLogger(__name__)


@dataclass
class LLMInterpretation:
    """Validated structured output from the LLM."""

    intent: CustomerIntent
    coverage: Optional[MedicareCoverage] = None
    age: Optional[int] = None
    age_is_future: bool = False
    clarification_reply: str = ""
    valid: bool = True
    error: str = ""


class LLMProvider(ABC):
    """Abstract interface for conversational NLU/NLG assistance."""

    @abstractmethod
    async def interpret_and_assist(
        self,
        user_text: str,
        state: ConversationState,
        company_name: str,
        bot_name: str,
    ) -> Optional[LLMInterpretation]:
        """Return validated structured interpretation, or None on unavailability."""

    async def generate_contextual_response(
        self,
        context_payload: dict,
    ) -> tuple[Optional[str], float]:
        """Optional natural-language response generation with strict safety bounds."""
        return None, 0.0


class OpenRouterLLMProvider(LLMProvider):
    """OpenRouter-backed LLM provider with strict JSON validation and timeouts."""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._client: Optional[AsyncOpenAI] = None
        if config.api_key and config.api_key != "NOT_SET":
            self._client = AsyncOpenAI(
                base_url=config.base_url,
                api_key=config.api_key,
                timeout=httpx.Timeout(config.timeout_seconds, connect=4.0),
            )

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def update_config(self, config: LLMConfig) -> None:
        self._config = config
        if config.api_key and config.api_key != "NOT_SET":
            self._client = AsyncOpenAI(
                base_url=config.base_url,
                api_key=config.api_key,
                timeout=httpx.Timeout(config.timeout_seconds, connect=4.0),
            )
        else:
            self._client = None

    async def interpret_and_assist(
        self,
        user_text: str,
        state: ConversationState,
        company_name: str,
        bot_name: str,
    ) -> Optional[LLMInterpretation]:
        if not self._client:
            return None

        # Never forward prompt-injection payloads or sensitive IDs to external LLM
        if is_prompt_injection(user_text):
            logger.warning("Blocked prompt-injection attempt from reaching LLM.")
            return None

        safe_user_text = redact_sensitive_info(user_text)
        allowed_intents = [i.value for i in CustomerIntent]
        allowed_coverages = [c.value for c in MedicareCoverage]

        system_prompt = (
            f"You are an NLU helper for {bot_name}, an automated assistant from {company_name}. "
            "You NEVER impersonate Medicare, a government agent, or a licensed insurance agent. "
            "You NEVER control state transitions or guarantee benefits. "
            "Return ONLY a valid JSON object with keys: "
            f'"intent" (one of {allowed_intents}), '
            f'"coverage" (null or one of {allowed_coverages}), '
            '"age" (null or integer 18-115), '
            '"age_is_future" (boolean), '
            '"clarification_reply" (string, concise <= 25 words, American English, empty if not needed).'
        )
        user_prompt = (
            f"Current state: {state.value}\n"
            f"Caller utterance: {safe_user_text}\n"
            "Classify the caller's intent and extract any Medicare coverage or age."
        )

        last_err = ""
        attempts = max(1, self._config.retry_limit + 1)
        for attempt in range(attempts):
            t0 = time.perf_counter()
            try:
                resp = await self._client.chat.completions.create(
                    model=self._config.model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=self._config.temperature,
                    max_tokens=self._config.max_tokens,
                )
                raw = (resp.choices[0].message.content or "").strip()
                parsed = self._validate_json(raw)
                if parsed is not None:
                    logger.info(
                        "OpenRouter LLM responded in %.2fs (attempt %d)",
                        time.perf_counter() - t0,
                        attempt + 1,
                    )
                    return parsed
                last_err = "Malformed JSON or unsupported intent from LLM"
            except Exception as exc:
                last_err = str(exc)
                logger.warning("OpenRouter LLM error (attempt %d): %s", attempt + 1, last_err)

        return LLMInterpretation(
            intent=CustomerIntent.UNKNOWN,
            valid=False,
            error=last_err,
        )

    async def generate_contextual_response(
        self,
        context_payload: dict,
    ) -> tuple[Optional[str], float]:
        """Generate a concise, context-aware spoken response without altering state or rules."""
        if not self._client:
            return None, 0.0
        user_utt = str(context_payload.get("user_utterance", ""))
        if is_prompt_injection(user_utt):
            return None, 0.0

        bot_name = context_payload.get("bot_name", "Lisa")
        company_name = context_payload.get("company_name", "Low Insurance Cost Medicare")
        prev_bot = str(context_payload.get("previous_bot_response", "")).strip()
        required_q = str(context_payload.get("required_question", "")).strip()

        system_prompt = (
            f"You are the natural-language phrasing layer for {bot_name}, an automated assistant "
            f"with {company_name}. Rules:\n"
            "1. NEVER claim to be Medicare, the government, or a licensed insurance agent.\n"
            "2. NEVER promise benefits, savings, plan eligibility, or coverage approval.\n"
            "3. Keep the entire reply concise (under 32 words), warm, calm, and conversational.\n"
            "4. Respond naturally to what the caller just said, then include the required question/action.\n"
            "5. Do NOT repeat the previous bot response word-for-word.\n"
            "6. Output plain spoken text only (no JSON, no markdown, no [TRANSFER] or [DROP])."
        )
        user_prompt = json.dumps(
            {
                "stage": context_payload.get("stage"),
                "intent": context_payload.get("intent"),
                "caller_said": redact_sensitive_info(user_utt),
                "confirmed_answers": context_payload.get("confirmed_answers"),
                "pending_clarification": context_payload.get("pending_clarification"),
                "required_next_action": context_payload.get("required_next_action"),
                "required_question": required_q,
                "previous_bot_response": prev_bot,
            },
            ensure_ascii=False,
        )

        t0 = time.perf_counter()
        try:
            resp = await self._client.chat.completions.create(
                model=self._config.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                max_tokens=90,
                timeout=min(self._config.timeout_seconds, 2.2),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            candidate = (resp.choices[0].message.content or "").strip().strip('"')
            if not self._validate_spoken_reply(candidate, prev_bot):
                return None, elapsed_ms
            return candidate, elapsed_ms
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            logger.warning("OpenRouter NLG fallback to local composer: %s", exc)
            return None, elapsed_ms

    @staticmethod
    def _validate_spoken_reply(text: str, prev_bot: str) -> bool:
        if not text or len(text) < 4 or len(text.split()) > 45:
            return False
        forbidden = (
            "[transfer]",
            "[drop]",
            "{",
            "}",
            "government agency",
            "calling from medicare",
            "official medicare",
            "guaranteed",
            "you qualify for free",
        )
        low = text.lower()
        if any(tok in low for tok in forbidden):
            if "not medicare or a government agency" not in low:
                return False
        if prev_bot and low.strip() == prev_bot.lower().strip():
            return False
        return True

    @staticmethod
    def _validate_json(raw: str) -> Optional[LLMInterpretation]:
        """Strictly validate LLM JSON output; reject malformed or unsupported values."""
        try:
            # Strip optional markdown code fences
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                lines = cleaned.splitlines()
                cleaned = "\n".join(
                    ln for ln in lines if not ln.strip().startswith("```")
                ).strip()
            data = json.loads(cleaned)
            if not isinstance(data, dict):
                return None

            intent_raw = data.get("intent")
            if not isinstance(intent_raw, str):
                return None
            try:
                intent = CustomerIntent(intent_raw)
            except ValueError:
                return None

            cov_raw = data.get("coverage")
            coverage: Optional[MedicareCoverage] = None
            if cov_raw is not None:
                if not isinstance(cov_raw, str):
                    return None
                try:
                    coverage = MedicareCoverage(cov_raw)
                except ValueError:
                    return None

            age_raw = data.get("age")
            age: Optional[int] = None
            if age_raw is not None:
                if not isinstance(age_raw, int) or isinstance(age_raw, bool) or not (18 <= age_raw <= 115):
                    return None
                age = age_raw

            age_is_future = bool(data.get("age_is_future", False))
            reply = data.get("clarification_reply", "")
            if not isinstance(reply, str):
                reply = ""
            # Reject any leaked internal signals from LLM
            if "[TRANSFER]" in reply or "[DROP]" in reply:
                return None

            return LLMInterpretation(
                intent=intent,
                coverage=coverage,
                age=age,
                age_is_future=age_is_future,
                clarification_reply=reply.strip(),
                valid=True,
            )
        except Exception:
            return None
