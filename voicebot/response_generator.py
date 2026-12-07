"""Natural conversational response layer separated from deterministic state control.

Receives only sanitized stage/intent/confirmed-field context from ConversationEngine,
prevents robotic/repetitive responses, chooses context-appropriate acknowledgments,
and optionally delegates open-ended conversational phrasing to OpenRouter with a
deterministic local fallback.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .config import CampaignConfig
from .llm import LLMProvider
from .models import (
    ConversationState,
    CustomerIntent,
    MedicareCoverage,
    SessionContext,
)
from .nlu import asks_how_bot_is_doing, redact_sensitive_info


@dataclass(frozen=True)
class ResponseContext:
    """Minimal sanitized context passed to the natural-language response layer."""

    stage: ConversationState
    intent: CustomerIntent
    user_utterance: str
    confirmed_coverage: MedicareCoverage
    confirmed_age: Optional[int]
    permission_to_continue: bool
    introduction_delivered: bool
    purpose_disclosed: bool
    pending_clarification: str
    required_next_action: str
    required_question: str
    previous_bot_response: str


_CONTEXTUAL_ACKS = {
    "coverage": ["Got it.", "Thanks for confirming.", "Okay, thank you.", "All right."],
    "age": ["Okay, thank you.", "Got it.", "All right.", "Understood."],
    "permission": ["Thank you.", "Great, thank you.", "All right, thank you."],
    "correction": [
        "Got it, thank you for correcting that.",
        "Thanks for clarifying that.",
        "Understood, I've updated that.",
    ],
}


def _norm_compare(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


class NaturalResponseGenerator:
    """Context-aware natural phrasing composer with anti-repetition and optional LLM polish."""

    def select_acknowledgment(
        self,
        ctx: SessionContext,
        category: str = "coverage",
        user_text: str = "",
    ) -> str:
        """Select a short, context-appropriate acknowledgment without consecutive repetition."""
        pool = _CONTEXTUAL_ACKS.get(category, _CONTEXTUAL_ACKS["coverage"])
        if ctx.campaign_snapshot is not None and ctx.campaign_snapshot.natural_demo:
            pools = {'coverage': ['Thanks for confirming.', 'Okay, got it.'],
                     'age': ['Alright, thank you.', 'Okay, got it.'],
                     'permission': ['Alright, thank you.', 'Okay, got it.'],
                     'correction': ['I understand.', 'Thanks for confirming.']}
            pool = pools.get(category, ['I understand.'])
            chosen = next((value for value in pool if value != ctx.last_acknowledgment), pool[0])
            ctx.last_acknowledgment = chosen
            ctx.acknowledgment_index += 1
            return chosen
        low = user_text.lower()

        # Prefer natural fit to user's wording first
        preferred: Optional[str] = None
        if category == "coverage":
            if any(w in low for w in ("confirm", "yes", "correct", "that's right")):
                preferred = "Thanks for confirming."
            elif len(low.split()) <= 3:
                preferred = "Got it."
        elif category == "age":
            preferred = "Okay, thank you."

        if preferred and preferred != ctx.last_acknowledgment:
            ctx.last_acknowledgment = preferred
            ctx.acknowledgment_index += 1
            return preferred

        for offset in range(len(pool)):
            candidate = pool[(ctx.acknowledgment_index + offset) % len(pool)]
            if candidate != ctx.last_acknowledgment:
                ctx.acknowledgment_index += offset + 1
                ctx.last_acknowledgment = candidate
                return candidate

        fallback = pool[0]
        ctx.last_acknowledgment = fallback
        return fallback

    def compose_identity_reply(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
        resume_question: str,
    ) -> str:
        if cfg.natural_demo:
            return (f"I'm {cfg.bot_name}, your AI assistant with {cfg.company_name}, "
                    f"not a licensed insurance agent. {resume_question}")
        low = user_text.lower()
        asked_if_bot = bool(
            re.search(r"\b(robot|bot|ai|computer|automated|human|real|recording)\b", low)
        )
        if ctx.state in {ConversationState.WAITING_FOR_USER, ConversationState.WAITING_GREETING_RESPONSE}:
            if asked_if_bot:
                base = (
                    f"Yes, I'm {cfg.bot_name}, an automated assistant with {cfg.company_name}—"
                    "not Medicare or a government agency. "
                    "I'm here to ask a couple of Medicare-related questions, if that's okay with you."
                )
            else:
                base = (
                    f"I'm {cfg.bot_name}, an automated assistant with {cfg.company_name}. "
                    "I'm here to ask a couple of Medicare-related questions, if that's okay with you."
                )
        else:
            prefix = "Yes, I'm" if asked_if_bot else "I'm"
            base = (
                f"{prefix} {cfg.bot_name}, an automated assistant with {cfg.company_name}—"
                f"not Medicare or a government agency. {resume_question}"
            )
        return self.ensure_non_repetitive(ctx, base, cfg)

    def compose_purpose_reply(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
        resume_question: str,
    ) -> str:
        if cfg.natural_demo:
            intro = '' if ctx.introduction_delivered else f"I'm {cfg.bot_name}, your AI assistant with {cfg.company_name}. "
            return intro + "I'm calling to ask a couple of Medicare-related questions. " + resume_question
        low = user_text.lower()
        def finish(reply: str) -> str:
            # First-turn purpose questions must disclose identity before the
            # session marks its introduction delivered, including selling/scam variants.
            if not ctx.introduction_delivered and 'automated assistant' not in reply:
                reply = f"I'm {cfg.bot_name}, an automated assistant with {cfg.company_name}. " + reply
            return self.ensure_non_repetitive(ctx, reply, cfg)

        if "scam" in low:
            reply = (
                f"I understand why you're checking—I'm {cfg.bot_name}, an automated assistant "
                f"with {cfg.company_name}, and there's no obligation at all. {resume_question}"
            )
            return finish(reply)

        if "selling" in low:
            reply = (
                "I'm not selling anything on this part of the call—there's no obligation. "
                "I'm just asking two quick Medicare-related questions to see if you'd like to "
                f"speak with a licensed insurance agent. {resume_question}"
            )
            return finish(reply)

        if ctx.state in {ConversationState.WAITING_FOR_USER, ConversationState.WAITING_GREETING_RESPONSE}:
            purpose = "I'm here to ask" if ctx.introduction_delivered else "I'm calling to ask"
            reply = (
                f"{purpose} a couple of Medicare-related questions—there's no obligation—"
                "if that's okay with you."
            )
            return finish(reply)

        reply = (
            "I'm just asking two quick Medicare-related questions to see if you'd like to "
            f"speak with a licensed insurance agent—there's no obligation. {resume_question}"
        )
        return finish(reply)

    def compose_repeat_reply(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
    ) -> str:
        low = user_text.lower()
        slower_note = "Of course, I'll take it slower." if ("slow" in low) else "Of course."
        rep_idx = ctx.repeat_count_in_stage
        ctx.repeat_count_in_stage += 1

        if ctx.state == ConversationState.WAITING_FOR_USER:
            return "Whenever you're ready, how are you doing today?"

        if ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
            if ctx.unwell_reschedule_offered:
                return f"{slower_note} Would you prefer that we leave this for another time?"
            if ctx.purpose_confirmed:
                if rep_idx == 0:
                    return (
                        f"{slower_note} I was asking if it's okay to ask you two quick "
                        "Medicare-related questions."
                    )
                return "Would it be all right if I ask two brief Medicare questions?"
            if cfg.natural_demo and ctx.introduction_delivered:
                return f"{slower_note} How are you today?"
            if rep_idx == 0:
                return (
                    f"{slower_note} My name is {cfg.bot_name}, and I'm an automated assistant "
                    f"with {cfg.company_name}. How are you doing today?"
                )
            return (
                f"I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                "Is it okay if I ask you a couple of Medicare-related questions?"
            )

        if ctx.state in {ConversationState.MEDICARE_QUESTION, ConversationState.MEDICARE_CLARIFICATION}:
            if ctx.pending_coverage_confirmation == MedicareCoverage.PART_A:
                return "Sorry about that—I was checking whether you meant Medicare Part A."
            if ctx.pending_coverage_confirmation == MedicareCoverage.PART_B:
                return "Sorry about that—I was checking whether you meant Medicare Part B."
            if ctx.pending_coverage_confirmation == MedicareCoverage.BOTH:
                return "Sorry about that—I was confirming whether you have both Part A and Part B."
            if rep_idx == 0:
                return f"{slower_note} Do you currently have Medicare Part A or Part B?"
            return "I'm checking whether you have Hospital Part A, Medical Part B, or both."

        if ctx.state in {ConversationState.AGE_QUESTION, ConversationState.AGE_CLARIFICATION}:
            if rep_idx == 0:
                return "Sorry about that—may I ask how old you are?"
            return f"{slower_note} Could you share your current age with me?"

        if ctx.state == ConversationState.CONDITIONAL_CLARIFICATION:
            return (
                f"{slower_note} Since you're under 65, may I ask if your Medicare is through "
                "a disability? You can skip that if you prefer."
            )

        if ctx.state == ConversationState.TRANSFER_CONSENT:
            if rep_idx == 0:
                return (
                    f"{slower_note} Would you like to speak with a licensed insurance agent "
                    "who can explain your options?"
                )
            return "Would you like me to connect you with a licensed insurance agent now?"

        return "How can I help you today?"

    def compose_positive_greeting_followup(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
    ) -> str:
        reciprocal = asks_how_bot_is_doing(user_text)
        if cfg.natural_demo and ctx.introduction_delivered:
            prefix = "I'm doing well, thank you. " if reciprocal else 'Alright, thank you. '
            return prefix + 'Is it okay if I ask you a couple of Medicare-related questions?'
        if ctx.introduction_delivered:
            if reciprocal:
                return (
                    "Glad to hear that—I'm doing well, thank you! "
                    "Is it okay if I ask you a couple of quick Medicare-related questions?"
                )
            return (
                "Glad to hear that! Is it okay if I ask you a couple of quick "
                "Medicare-related questions?"
            )
        ctx.introduction_delivered = True
        if reciprocal:
            return (
                f"Glad to hear that, and I'm doing well, thank you. I'm {cfg.bot_name}, an automated "
                f"assistant from {cfg.company_name}. Is it okay if I ask you a couple of quick "
                "Medicare-related questions?"
            )
        return (
            f"Glad to hear that. I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}, "
            "and I'm here to ask a couple of quick Medicare-related questions. "
            "Is it okay if we continue?"
        )

    def ensure_non_repetitive(
        self,
        ctx: SessionContext,
        proposed: str,
        cfg: CampaignConfig,
    ) -> str:
        """Prevent consecutive identical bot utterances by rephrasing naturally when needed."""
        prev = (ctx.last_bot_utterance or "").strip()
        if not prev or _norm_compare(prev) != _norm_compare(proposed):
            return proposed

        # Contextual non-repetitive alternatives for each stage
        if ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
            return "Would it be all right if we go through two quick Medicare questions?"
        if ctx.state in {ConversationState.MEDICARE_QUESTION, ConversationState.MEDICARE_CLARIFICATION}:
            if "Hospital Part A" not in prev:
                return "Could you share whether you have Hospital Part A, Medical Part B, both, or neither?"
            return "Just to make sure I have it right, do you have Medicare Part A, Part B, or both?"
        if ctx.state in {ConversationState.AGE_QUESTION, ConversationState.AGE_CLARIFICATION}:
            if "exact current age" not in prev.lower():
                return "Could you share your exact current age with me?"
            return "May I ask what your current age is today?"
        if ctx.state == ConversationState.TRANSFER_CONSENT:
            return "Would you like me to connect you with a licensed insurance agent to go over your options?"
        return proposed

    async def maybe_polish_unexpected_turn(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
        intent: CustomerIntent,
        required_action: str,
        required_question: str,
        fallback_reply: str,
        llm_provider: Optional[LLMProvider],
    ) -> tuple[str, str, float]:
        """Use OpenRouter NLG when configured on open-ended/unexpected turns; else local contextual reply."""
        non_rep_fallback = self.ensure_non_repetitive(ctx, fallback_reply, cfg)
        if llm_provider is None or not getattr(llm_provider, "is_configured", False):
            return non_rep_fallback, "contextual_local", 0.0

        payload = {
            "bot_name": cfg.bot_name,
            "company_name": cfg.company_name,
            "stage": ctx.state.value,
            "intent": intent.value,
            "user_utterance": redact_sensitive_info(user_text),
            "confirmed_answers": {
                "coverage": ctx.coverage.value,
                "age": ctx.age,
                "permission_to_continue": ctx.permission_to_continue,
            },
            "pending_clarification": ctx.clarification_reason or "",
            "required_next_action": required_action,
            "required_question": required_question,
            "previous_bot_response": ctx.last_bot_utterance,
        }
        llm_text, llm_ms = await llm_provider.generate_contextual_response(payload)
        if llm_text:
            return self.ensure_non_repetitive(ctx, llm_text, cfg), "openrouter_llm", llm_ms
        return non_rep_fallback, "contextual_local", llm_ms
