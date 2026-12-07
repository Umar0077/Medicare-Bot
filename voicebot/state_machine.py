"""Deterministic conversation state machine for Alex."""

from __future__ import annotations

import logging
import re
import time
from typing import Optional

from .config import CampaignConfig
from .llm import LLMProvider
from .models import (
    ConversationState,
    CustomerIntent,
    FinalOutcome,
    MedicareCoverage,
    ScreeningOutcome,
    SessionContext,
    TurnResult,
)
from .nlu import (
    detect_global_intent,
    detect_voluntary_disability_medicare,
    detect_voluntary_low_income,
    interpret_medicare_coverage,
    is_prompt_injection,
    is_explicit_agent_consent,
    is_simple_greeting,
    is_unwell_response,
    mentions_medicare_card,
    parse_age,
    parse_medicare_coverage,
    redact_sensitive_info,
)
from .response_generator import NaturalResponseGenerator
from .screening import evaluate_screening
from .turn_completion import is_incomplete_speech_fragment

logger = logging.getLogger(__name__)


class ConversationEngine:
    """Deterministic state machine managing one or more independent sessions."""

    def __init__(
        self,
        llm_provider: Optional[LLMProvider] = None,
        response_generator: Optional[NaturalResponseGenerator] = None,
    ) -> None:
        self._llm = llm_provider
        self._nlg = response_generator or NaturalResponseGenerator()

    def start_session(
        self,
        ctx: SessionContext,
        campaign: CampaignConfig,
        user_first: bool = True,
    ) -> TurnResult:
        """Initialize session state. In user-first mode, stay silent until user speaks."""
        ctx.campaign_snapshot = campaign
        ctx.record_event("SESSION_STARTED", f"campaign={campaign.name},user_first={user_first}")
        if user_first:
            ctx.state = ConversationState.WAITING_FOR_USER
            return TurnResult(
                response_text="",
                new_state=ctx.state,
                detected_intent=CustomerIntent.UNKNOWN,
            )
        ctx.state = ConversationState.GREETING
        greeting = campaign.format_greeting()
        ctx.state = ConversationState.WAITING_GREETING_RESPONSE
        ctx.introduction_delivered = True
        ctx.last_question_id = "greeting"
        if campaign.internal_telephone_demo:
            ctx.purpose_confirmed = ctx.purpose_disclosed = True
            ctx.last_question_id = "permission"
        ctx.last_bot_utterance = greeting
        ctx.history.append({"role": "assistant", "content": greeting})
        return TurnResult(
            response_text=greeting,
            new_state=ctx.state,
            detected_intent=CustomerIntent.UNKNOWN,
        )

    async def handle_turn(self, ctx: SessionContext, raw_user_text: str) -> TurnResult:
        """Process one complete customer utterance deterministically."""
        ctx.touch()
        cfg: CampaignConfig = ctx.campaign_snapshot
        safe_text = redact_sensitive_info(raw_user_text.strip())
        ctx.history.append({"role": "user", "content": safe_text})

        # 0. Prompt-injection guard (never allow customer speech to override rules)
        intent = detect_global_intent(safe_text)
        if is_prompt_injection(raw_user_text) and intent not in {
            CustomerIntent.DO_NOT_CALL, CustomerIntent.END_CONVERSATION, CustomerIntent.NOT_INTERESTED
        }:
            ctx.record_event("PROMPT_INJECTION_BLOCKED")
            if cfg.natural_demo and ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
                ctx.purpose_confirmed = True
                ctx.last_question_id = 'permission'
            reply = (
                f"I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                + self._resume_question(ctx, cfg)
            )
            return self._finish_turn(ctx, reply, ctx.state, CustomerIntent.UNKNOWN)

        # 1. Deterministic global intent detection
        intent = detect_global_intent(safe_text)
        if (cfg.natural_demo and intent == CustomerIntent.UNKNOWN and re.fullmatch(
                r'(?:please |can you |could you )?repeat (?:the |that |your )?question[?.!]*',
                safe_text, re.I)):
            intent = CustomerIntent.REPEAT_REQUEST
        used_llm = False
        llm_ms = 0.0
        llm_reply = ""

        # Skip external LLM call when utterance is already deterministically understood for stage
        deterministically_known = (
            is_simple_greeting(safe_text)
            or is_unwell_response(safe_text)
            or parse_medicare_coverage(safe_text) != MedicareCoverage.UNKNOWN
            or mentions_medicare_card(safe_text) is not None
            or parse_age(safe_text).age is not None
            or parse_age(safe_text).declined
        )

        # Optional LLM assistance only when local intent & stage parsers are genuinely ambiguous
        if (
            intent == CustomerIntent.UNKNOWN
            and not deterministically_known
            and self._llm is not None
            and getattr(self._llm, "is_configured", True)
        ):
            t_llm0 = time.perf_counter()
            llm_res = await self._llm.interpret_and_assist(
                safe_text, ctx.state, cfg.company_name, cfg.bot_name
            )
            llm_ms = (time.perf_counter() - t_llm0) * 1000.0
            if llm_res and llm_res.valid:
                used_llm = True
                if llm_res.intent != CustomerIntent.UNKNOWN:
                    intent = llm_res.intent
                llm_reply = llm_res.clarification_reply
        ctx.metadata_llm_ms = llm_ms  # type: ignore[attr-defined]

        # 2. Highest-priority global opt-out / termination intents
        if intent == CustomerIntent.DO_NOT_CALL:
            ctx.dnc_suppressed = True
            ctx.state = ConversationState.DO_NOT_CALL
            ctx.final_outcome = FinalOutcome.DO_NOT_CALL
            ctx.record_event("DNC_SUPPRESSION", "Caller requested Do Not Call")
            reply = (
                "Understood. I will stop this conversation and won't transfer you; "
                "I can't confirm a permanent do-not-call update from this test system. Goodbye."
            )
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.DO_NOT_CALL,
                dnc_suppressed=True,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.END_CONVERSATION:
            ctx.state = ConversationState.CALL_COMPLETED
            ctx.final_outcome = FinalOutcome.NOT_INTERESTED
            ctx.record_event("CALL_ENDED_BY_CALLER")
            reply = "Of course, thank you for your time. Have a great day."
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.NOT_INTERESTED,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.NOT_INTERESTED:
            ctx.state = ConversationState.NOT_INTERESTED
            ctx.final_outcome = FinalOutcome.NOT_INTERESTED
            ctx.record_event("NOT_INTERESTED")
            reply = "I completely understand. Thank you for your time today, and have a wonderful day."
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.NOT_INTERESTED,
                used_llm=used_llm,
            )

        # 3. Hold request
        if intent == CustomerIntent.HOLD_REQUEST:
            ctx.on_hold = True
            ctx.record_event("HOLD_REQUEST")
            reply = "No problem at all, take your time. Just let me know when you're ready."
            return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

        ctx.on_hold = False

        # 4. Human agent request (must still respect screening/consent rules)
        if intent == CustomerIntent.HUMAN_AGENT_REQUEST:
            if ctx.state == ConversationState.TRANSFER_CONSENT and is_explicit_agent_consent(safe_text):
                # The consent handler independently rechecks screening and DNC.
                return self._handle_transfer_consent(ctx, cfg, safe_text, CustomerIntent.CONFIRMED_ANSWER, used_llm)
            ctx.record_event("HUMAN_AGENT_REQUEST")
            if (
                ctx.screening_evaluation
                and ctx.screening_evaluation.outcome == ScreeningOutcome.QUALIFIED_FOR_CONSENT
            ):
                ctx.state = ConversationState.TRANSFER_CONSENT
                reply = (
                    "I can certainly help with that. Before I connect you, "
                    "would you like to speak with a licensed insurance agent who can explain your options?"
                )
                return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)
            ctx.state = ConversationState.MANUAL_REVIEW
            ctx.final_outcome = FinalOutcome.MANUAL_REVIEW
            reply = (
                "I understand you'd like to speak with a person. I'll note your request for "
                "manual review so an appropriate team member can follow up if permitted. Thank you for your time."
            )
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.MANUAL_REVIEW,
                used_llm=used_llm,
            )

        # 5. Identity & purpose questions (answer actual question naturally, then resume stage)
        if intent == CustomerIntent.IDENTITY_QUESTION:
            ctx.record_event("IDENTITY_QUESTION")
            prev_st = ctx.state
            if ctx.state == ConversationState.WAITING_FOR_USER:
                ctx.state = ConversationState.WAITING_GREETING_RESPONSE
            ctx.introduction_delivered = True
            if cfg.natural_demo and ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
                ctx.purpose_confirmed = True
                ctx.last_question_id = 'permission'
            resume_q = self._resume_question(ctx, cfg)
            ctx.state = prev_st if prev_st != ConversationState.WAITING_FOR_USER else ConversationState.WAITING_GREETING_RESPONSE
            reply = self._nlg.compose_identity_reply(ctx, cfg, safe_text, resume_q)
            return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

        if intent == CustomerIntent.PURPOSE_QUESTION:
            ctx.record_event("PURPOSE_QUESTION")
            if ctx.state == ConversationState.WAITING_FOR_USER:
                ctx.state = ConversationState.WAITING_GREETING_RESPONSE
            ctx.purpose_disclosed = True
            if cfg.natural_demo and ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
                ctx.purpose_confirmed = True
                ctx.last_question_id = 'permission'
            resume_q = self._resume_question(ctx, cfg)
            reply = self._nlg.compose_purpose_reply(ctx, cfg, safe_text, resume_q)
            ctx.introduction_delivered = True
            return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

        # 6. Communication-recovery & repeat requests (never exhaust normal clarification retries)
        if intent in {
            CustomerIntent.CANNOT_HEAR,
            CustomerIntent.AUDIO_TOO_QUIET,
            CustomerIntent.SPEAK_SLOWER,
            CustomerIntent.SPEAK_CLEARER,
            CustomerIntent.CONNECTION_CONFUSION,
            CustomerIntent.UNRECOGNIZED_AUDIO,
            CustomerIntent.REPEAT_REQUEST,
        }:
            return self._handle_communication_recovery(
                ctx, cfg, safe_text, intent, used_llm=used_llm
            )

        # The fictional telephone demo requires permission before collecting
        # answers, including unsolicited corrections that otherwise skip stages.
        if cfg.internal_telephone_demo and not ctx.permission_to_continue:
            if ctx.state == ConversationState.WAITING_FOR_USER:
                return self._handle_waiting_for_user(ctx, cfg, safe_text, intent, used_llm)
            if ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
                return self._handle_greeting_response(ctx, cfg, safe_text, intent, used_llm)
        if (cfg.internal_telephone_demo and
                (ctx.state in {ConversationState.AGE_QUESTION, ConversationState.AGE_CLARIFICATION} or
                 (intent == CustomerIntent.CORRECTION and parse_age(safe_text).age is not None)) and
                re.search(r'\b(?:or|maybe|about|around|roughly|approximately|think|guess|not sure|not certain)\b', safe_text, re.I)):
            # The general number parser can find a number inside a range/guess.
            # Finding a number is not confirmation of that age.
            ctx.age = None
            ctx.age_ambiguous = True
            ctx.state = ConversationState.AGE_CLARIFICATION
            ctx.last_question_id = 'age'
            return self._increment_clarification_or_review(ctx, cfg, CustomerIntent.UNCERTAIN_ANSWER,
                "Please confirm your exact current age using fictional information.", used_llm)

        # 7. Capture voluntary disability / low-income info if mentioned in any stage (including corrections)
        if deterministically_known or intent in {CustomerIntent.CONFIRMED_ANSWER, CustomerIntent.NEGATIVE_ANSWER}:
            ctx.technical_retry_count = 0
        vol_dis = detect_voluntary_disability_medicare(safe_text)
        if vol_dis is not None:
            ctx.disability_medicare_voluntary = vol_dis
        vol_inc = detect_voluntary_low_income(safe_text)
        if vol_inc is not None:
            ctx.low_income_voluntary = vol_inc

        # 8. Correction intent (e.g., "Actually, I meant Part B" or "Sorry, I'm 72")
        if intent == CustomerIntent.CORRECTION:
            cov_corr = parse_medicare_coverage(safe_text)
            age_corr = parse_age(safe_text)
            ack_corr = self._nlg.select_acknowledgment(ctx, "correction", safe_text)
            if cov_corr != MedicareCoverage.UNKNOWN:
                ctx.coverage = cov_corr
                ctx.pending_coverage_confirmation = None
                ctx.record_event("CORRECTION_COVERAGE", cov_corr.value)
                if age_corr.age is not None and not age_corr.is_ambiguous:
                    ctx.age = age_corr.age
                    ctx.age_is_future = age_corr.is_future
                    ctx.age_ambiguous = False
                    ctx.record_event("CORRECTION_AGE", str(age_corr.age))
                    return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
                if ctx.age is None:
                    ctx.state = ConversationState.AGE_QUESTION
                    ctx.last_question_id = "age"
                    return self._finish_turn(
                        ctx,
                        f"{ack_corr} May I ask how old you are?",
                        ctx.state,
                        intent,
                        used_llm=used_llm,
                    )
                return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
            if age_corr.age is not None and not age_corr.is_ambiguous:
                ctx.age = age_corr.age
                ctx.age_is_future = age_corr.is_future
                ctx.age_ambiguous = False
                ctx.record_event("CORRECTION_AGE", str(age_corr.age))
                return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)

        # 9. State-specific deterministic transitions
        if ctx.state == ConversationState.WAITING_FOR_USER:
            return self._handle_waiting_for_user(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state in {
            ConversationState.SESSION_INITIALIZED,
            ConversationState.GREETING,
            ConversationState.WAITING_GREETING_RESPONSE,
        }:
            return self._handle_greeting_response(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state in {
            ConversationState.MEDICARE_QUESTION,
            ConversationState.MEDICARE_CLARIFICATION,
        }:
            return await self._handle_medicare_stage(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state in {
            ConversationState.AGE_QUESTION,
            ConversationState.AGE_CLARIFICATION,
        }:
            return await self._handle_age_stage(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state == ConversationState.CONDITIONAL_CLARIFICATION:
            return self._handle_conditional_clarification(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state == ConversationState.TRANSFER_CONSENT:
            return self._handle_transfer_consent(ctx, cfg, safe_text, intent, used_llm)

        if ctx.state == ConversationState.ERROR_RECOVERY:
            # Resume previous question if caller speaks after recovery
            target = ctx.previous_question_state or ConversationState.MEDICARE_QUESTION
            ctx.state = target
            return self._finish_turn(
                ctx,
                self._resume_question(ctx, cfg),
                ctx.state,
                intent,
                used_llm=used_llm,
            )

        # Terminal states
        reply = llm_reply or "Thank you for your time. Have a great day."
        return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

    # ── Stage Handlers ────────────────────────────────────────────────────────

    @staticmethod
    def _explicit_demo_yes(text: str) -> bool:
        # Whole utterance only: "yes, maybe", conditional speech and unrelated
        # affirmative words must never authorize a demo handoff.
        return bool(re.fullmatch(
            r"(?:yes|yes[,.]? please|yes[,.]? go ahead|yes[,.]? you may continue|"
            r"yes[,.]? please continue|sure|go ahead|please continue|"
            r"yes[,.]? I consent to (?:the |a )?simulated handoff|"
            r"yes[,.]? connect me to the (?:internal )?test participant)[.!]?",
            text.strip(), re.I))

    async def clarify_uncertain(self, ctx: SessionContext) -> TurnResult:
        """Preserve the current answer/consent state after unreliable lab STT."""
        cfg = ctx.campaign_snapshot
        if not cfg.internal_telephone_demo:
            raise ValueError("internal_demo_required")
        ctx.record_event("UNRELIABLE_INPUT")
        return self._finish_turn(ctx, "I didn't catch that clearly. " + self._resume_question(ctx, cfg),
                                 ctx.state, CustomerIntent.UNRECOGNIZED_AUDIO,
                                 confirmation_required=True, clarification_reason="unreliable_input")

    def _handle_waiting_for_user(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        """Respond to the user's opening utterance in user-first mode."""
        if cfg.internal_telephone_demo:
            # An unsolicited answer before the permission question is not consent.
            return self.start_session(ctx, cfg, user_first=False)
        early_cov = parse_medicare_coverage(text)
        early_age = parse_age(text)
        if early_age.age is not None and not early_age.is_ambiguous:
            ctx.age = early_age.age
            ctx.age_is_future = early_age.is_future

        if early_cov in {MedicareCoverage.PART_A, MedicareCoverage.PART_B, MedicareCoverage.BOTH}:
            ctx.coverage = early_cov
            ctx.introduction_delivered = True
            ctx.purpose_disclosed = True
            ctx.permission_to_continue = True
            ctx.greeting_confirmed = True
            ctx.purpose_confirmed = True
            if ctx.age is not None:
                return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
            ctx.state = ConversationState.AGE_QUESTION
            ctx.last_question_id = "age"
            return self._finish_turn(
                ctx,
                f"Hi, this is {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                f"Thank you for sharing that. {cfg.age_question}",
                ctx.state,
                intent,
                used_llm=used_llm,
            )

        ctx.state = ConversationState.WAITING_GREETING_RESPONSE
        ctx.introduction_delivered = True
        ctx.last_question_id = "greeting"

        if is_unwell_response(text):
            ctx.greeting_confirmed = True
            ctx.unwell_reschedule_offered = True
            return self._finish_turn(
                ctx,
                f"I'm sorry to hear that. This is {cfg.bot_name}, an automated assistant from {cfg.company_name}. Would you prefer to leave this for another time?",
                ctx.state,
                intent,
                used_llm=used_llm,
                response_mode="contextual_local",
            )

        if intent == CustomerIntent.CONFIRMED_ANSWER and any(
            w in text.lower() for w in ("good", "fine", "great", "well", "okay", "ok", "go ahead")
        ):
            ctx.greeting_confirmed = True
            ctx.purpose_confirmed = True
            ctx.purpose_disclosed = True
            if "go ahead" in text.lower():
                ctx.permission_to_continue = True
                ctx.state = ConversationState.MEDICARE_QUESTION
                ctx.last_question_id = "medicare"
                return self._finish_turn(
                    ctx,
                    f"Hi, this is {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                    f"{cfg.medicare_question}",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    response_mode="cached_template",
                )
            return self._finish_turn(
                ctx,
                f"Hi, this is {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                "Glad to hear you're doing well. Is it okay if I ask you a couple of quick Medicare-related questions?",
                ctx.state,
                intent,
                used_llm=used_llm,
                response_mode="contextual_local",
            )

        greeting = cfg.format_greeting()
        return self._finish_turn(
            ctx,
            greeting,
            ctx.state,
            intent,
            used_llm=used_llm,
            response_mode="cached_template",
        )

    def _handle_greeting_response(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        if cfg.internal_telephone_demo:
            if intent == CustomerIntent.CONFIRMED_ANSWER and self._explicit_demo_yes(text):
                ctx.permission_to_continue = ctx.greeting_confirmed = True
                ctx.state = ConversationState.MEDICARE_QUESTION
                ctx.last_question_id = "medicare"
                ctx.clarification_count = 0
                return self._finish_turn(ctx, "Alright, thank you. " + cfg.medicare_question,
                                         ctx.state, intent, used_llm=used_llm)
            if intent == CustomerIntent.NEGATIVE_ANSWER:
                ctx.state = ConversationState.NOT_INTERESTED
                ctx.final_outcome = FinalOutcome.NOT_INTERESTED
                return self._finish_turn(ctx, "I understand. Thank you for your time. Goodbye.",
                    ctx.state, intent, signal="[DROP]", final_outcome=ctx.final_outcome)
            return self._increment_clarification_or_review(ctx, cfg, intent,
                "May I ask two brief questions using fictional information?", used_llm)
        low = text.lower()

        # Check if caller voluntarily gave Medicare info (and possibly age) right away
        early_cov = parse_medicare_coverage(text)
        early_age = parse_age(text)
        if early_age.age is not None and not early_age.is_ambiguous:
            ctx.age = early_age.age
            ctx.age_is_future = early_age.is_future

        if early_cov in {MedicareCoverage.PART_A, MedicareCoverage.PART_B, MedicareCoverage.BOTH}:
            ctx.coverage = early_cov
            ctx.unwell_reschedule_offered = False
            ctx.greeting_confirmed = True
            ctx.purpose_confirmed = True
            ctx.purpose_disclosed = True
            ctx.permission_to_continue = True
            ctx.clarification_count = 0
            if ctx.age is not None:
                return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
            ctx.state = ConversationState.AGE_QUESTION
            ctx.last_question_id = "age"
            ack = self._next_ack(ctx, "coverage", text)
            return self._finish_turn(
                ctx,
                f"{ack} May I ask how old you are?",
                ctx.state,
                intent,
                used_llm=used_llm,
            )

        # Follow-up when we previously asked an unwell caller if they'd prefer another time
        if ctx.unwell_reschedule_offered:
            wants_to_continue = any(
                p in low for p in ("go ahead", "continue", "you can ask", "ask away", "it's okay", "it's fine", "im okay to")
            ) or (intent == CustomerIntent.NEGATIVE_ANSWER and "another time" not in low)
            if wants_to_continue:
                ctx.unwell_reschedule_offered = False
                ctx.permission_to_continue = True
                ctx.purpose_confirmed = True
                ctx.purpose_disclosed = True
                ctx.state = ConversationState.MEDICARE_QUESTION
                ctx.last_question_id = "medicare"
                ctx.clarification_count = 0
                return self._finish_turn(
                    ctx,
                    f"Thank you, I appreciate that—I'll keep it very brief. {cfg.medicare_question}",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                )
            if intent == CustomerIntent.CONFIRMED_ANSWER or "another time" in low or "later" in low:
                ctx.unwell_reschedule_offered = False
                ctx.state = ConversationState.NOT_INTERESTED
                ctx.final_outcome = FinalOutcome.NOT_INTERESTED
                return self._finish_turn(
                    ctx,
                    "Of course—please take care and feel better soon. Have a restful day.",
                    ctx.state,
                    intent,
                    signal="[DROP]",
                    final_outcome=FinalOutcome.NOT_INTERESTED,
                    used_llm=used_llm,
                )

        # Empathize if caller says they are not doing well — offer to leave for another time without pressure
        if not ctx.purpose_confirmed and is_unwell_response(text):
            ctx.greeting_confirmed = True
            ctx.unwell_reschedule_offered = True
            intro_prefix = (
                ""
                if ctx.introduction_delivered
                else f"I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
            )
            ctx.introduction_delivered = True
            return self._finish_turn(
                ctx,
                f"I'm sorry to hear that. {intro_prefix}"
                "Would you prefer to leave this for another time?",
                ctx.state,
                intent,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.NEGATIVE_ANSWER and ctx.purpose_confirmed:
            ctx.state = ConversationState.NOT_INTERESTED
            ctx.final_outcome = FinalOutcome.NOT_INTERESTED
            return self._finish_turn(
                ctx,
                "No problem at all. Thank you for your time, and have a great day.",
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.NOT_INTERESTED,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.CONFIRMED_ANSWER:
            if not ctx.purpose_confirmed:
                ctx.greeting_confirmed = True
                ctx.purpose_confirmed = True
                ctx.purpose_disclosed = True
                if any(w in low for w in ("go ahead", "ask away", "what is it", "sure", "continue")):
                    ctx.permission_to_continue = True
                    ctx.state = ConversationState.MEDICARE_QUESTION
                    ctx.last_question_id = "medicare"
                    ctx.clarification_count = 0
                    return self._finish_turn(
                        ctx,
                        f"Thank you. {cfg.medicare_question}",
                        ctx.state,
                        intent,
                        used_llm=used_llm,
                        response_mode="cached_template",
                    )
                reply = self._nlg.compose_positive_greeting_followup(ctx, cfg, text)
                mode = "cached_template" if "I'm doing well" not in reply else "contextual_local"
                return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm, response_mode=mode)

            # Permission granted -> move to Stage 2 (Medicare)
            ctx.permission_to_continue = True
            ctx.state = ConversationState.MEDICARE_QUESTION
            ctx.last_question_id = "medicare"
            ctx.clarification_count = 0
            ack_perm = self._nlg.select_acknowledgment(ctx, "permission", text)
            mode = "cached_template" if ack_perm == "Thank you." else "contextual_local"
            return self._finish_turn(
                ctx,
                f"{ack_perm} {cfg.medicare_question}",
                ctx.state,
                intent,
                used_llm=used_llm,
                response_mode=mode,
            )

        # Repeated greeting due to latency/audio delay during greeting stage
        if is_simple_greeting(text) and ctx.introduction_delivered:
            ctx.record_event("REPEATED_GREETING_HANDLED")
            if cfg.natural_demo:
                ctx.purpose_confirmed = True
                ctx.purpose_disclosed = True
                ctx.last_question_id = 'permission'
            if not ctx.purpose_confirmed:
                return self._finish_turn(
                    ctx,
                    f"Yes, I'm right here—I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                    "Is it okay if I ask you a couple of quick Medicare-related questions?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    response_mode="contextual_local",
                )
            return self._finish_turn(
                ctx,
                "Yes, I'm right here—would it be okay if I ask you two quick Medicare-related questions?",
                ctx.state,
                intent,
                used_llm=used_llm,
                response_mode="contextual_local",
            )

        # Unclear response during greeting
        clarify_msg = (
            "I'd like to ask two quick Medicare-related questions. Would that be okay?"
            if ctx.introduction_delivered
            else (
                f"I'm {cfg.bot_name}, an automated assistant from {cfg.company_name}. "
                "I'd like to ask two quick Medicare-related questions. Would that be okay?"
            )
        )
        ctx.introduction_delivered = True
        if cfg.natural_demo:
            ctx.purpose_confirmed = True
            ctx.purpose_disclosed = True
            ctx.last_question_id = 'permission'
        return self._increment_clarification_or_review(
            ctx,
            cfg,
            intent,
            clarify_msg,
            used_llm,
            reason="greeting_unclear",
        )

    async def _handle_medicare_stage(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        # Check if caller also volunteered age in the same sentence
        early_age = parse_age(text)
        if early_age.age is not None and not early_age.is_ambiguous:
            ctx.age = early_age.age
            ctx.age_is_future = early_age.is_future

        # 1. If we are awaiting confirmation of a phonetic or uncertain candidate
        if ctx.pending_coverage_confirmation is not None:
            pending = ctx.pending_coverage_confirmation
            new_interp = interpret_medicare_coverage(text, is_medicare_context=True)
            if new_interp.confirmed_coverage in {
                MedicareCoverage.PART_A,
                MedicareCoverage.PART_B,
                MedicareCoverage.BOTH,
            }:
                ctx.pending_coverage_confirmation = None
                ctx.coverage = new_interp.confirmed_coverage
                ctx.clarification_count = 0
                ctx.technical_retry_count = 0
                ctx.clarification_reason = ""
                if ctx.age is not None:
                    return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
                ctx.state = ConversationState.AGE_QUESTION
                ctx.last_question_id = "age"
                ack = self._next_ack(ctx, "coverage", text)
                return self._finish_turn(
                    ctx,
                    f"{ack} May I ask how old you are?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    raw_transcript=text,
                    interpreted_candidate=ctx.coverage.value,
                    response_mode="cached_template",
                )

            if intent == CustomerIntent.NEGATIVE_ANSWER:
                ctx.pending_coverage_confirmation = None
                ctx.state = ConversationState.MEDICARE_CLARIFICATION
                ctx.clarification_reason = "candidate_rejected"
                return self._finish_turn(
                    ctx,
                    "No problem, sorry for the mix-up. Which do you have: Part A, Part B, both, or neither?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    raw_transcript=text,
                    clarification_reason="candidate_rejected",
                )

            if intent == CustomerIntent.CONFIRMED_ANSWER:
                ctx.pending_coverage_confirmation = None
                ctx.coverage = pending
                ctx.clarification_count = 0
                ctx.technical_retry_count = 0
                ctx.clarification_reason = ""
                ctx.record_event("COVERAGE_CONFIRMED", pending.value)
                if ctx.age is not None:
                    return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
                ctx.state = ConversationState.AGE_QUESTION
                ctx.last_question_id = "age"
                ack = self._next_ack(ctx, "coverage", text)
                return self._finish_turn(
                    ctx,
                    f"{ack} May I ask how old you are?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    raw_transcript=text,
                    interpreted_candidate=pending.value,
                    response_mode="cached_template",
                )

        # 2. Interpret new Medicare utterance with context awareness
        interp = interpret_medicare_coverage(text, is_medicare_context=True)
        card_status = mentions_medicare_card(text)

        if interp.confirmed_coverage in {
            MedicareCoverage.PART_A,
            MedicareCoverage.PART_B,
            MedicareCoverage.BOTH,
        }:
            ctx.coverage = interp.confirmed_coverage
            ctx.pending_coverage_confirmation = None
            ctx.clarification_count = 0
            ctx.technical_retry_count = 0
            ctx.clarification_reason = ""
            ctx.record_event("COVERAGE_CONFIRMED", ctx.coverage.value)
            if ctx.age is not None:
                return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)
            ctx.state = ConversationState.AGE_QUESTION
            ctx.last_question_id = "age"
            ack = self._next_ack(ctx, "coverage", text)
            return self._finish_turn(
                ctx,
                f"{ack} May I ask how old you are?",
                ctx.state,
                intent,
                used_llm=used_llm,
                raw_transcript=text,
                interpreted_candidate=ctx.coverage.value,
                response_mode="cached_template",
            )

        if interp.confirmed_coverage == MedicareCoverage.NONE or card_status is False:
            ctx.coverage = MedicareCoverage.NONE
            ctx.pending_coverage_confirmation = None
            ctx.clarification_count = 0
            ctx.record_event("COVERAGE_NONE")
            return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)

        # 3. Phonetic candidate or uncertain-with-part -> ask focused confirmation!
        if interp.candidate_coverage is not None:
            ctx.pending_coverage_confirmation = interp.candidate_coverage
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            ctx.clarification_reason = interp.reason
            if interp.reason == "phonetic_candidate":
                ctx.technical_retry_count += 1
                if ctx.technical_retry_count > max(3, cfg.max_clarification_retries + 1):
                    return self._route_manual_review(
                        ctx,
                        intent,
                        "I'm sorry, I'm having trouble hearing clearly on this connection. "
                        "I'll mark this for manual review. Thank you for your time.",
                        used_llm,
                    )
                if interp.candidate_coverage == MedicareCoverage.PART_A:
                    q = "Did you mean Medicare Part A?"
                elif interp.candidate_coverage == MedicareCoverage.PART_B:
                    q = "Sorry, did you say Medicare Part B?"
                else:
                    q = "Just to confirm, did you mean both Part A and Part B?"
            else:
                # uncertain_with_part (e.g. "I think so I have Part A.")
                part_name = (
                    "Part A"
                    if interp.candidate_coverage == MedicareCoverage.PART_A
                    else (
                        "Part B"
                        if interp.candidate_coverage == MedicareCoverage.PART_B
                        else "both Part A and Part B"
                    )
                )
                q = f"Okay. Just to confirm, do you currently have {part_name}?"
            return self._finish_turn(
                ctx,
                q,
                ctx.state,
                intent,
                used_llm=used_llm,
                raw_transcript=text,
                interpreted_candidate=interp.interpreted_label,
                contextual_correction_applied=interp.contextual_correction_applied,
                confirmation_required=True,
                clarification_reason=interp.reason,
            )

        # 4. Caller confirmed having the red, white, and blue card (without specifying A/B/Both)
        if card_status is True:
            already_asked_card = ctx.has_medicare_card and ctx.clarification_reason == "card_details"
            ctx.has_medicare_card = True
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            ctx.clarification_reason = "card_details"
            card_prompt = (
                "Could you check whether your card lists Hospital Part A, Medical Part B, or both?"
                if already_asked_card
                else "Does your card say Hospital Part A, Medical Part B, or both?"
            )
            return self._finish_turn(
                ctx,
                card_prompt,
                ctx.state,
                intent,
                used_llm=used_llm,
                raw_transcript=text,
                clarification_reason="card_details",
            )

        # 5. Terminology question ("What is Part B?" / "I don't know what those are")
        if interp.reason == "uncertain_terminology":
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            ctx.clarification_reason = "uncertain_terminology"
            ctx.clarification_count += 1
            if ctx.clarification_count > cfg.max_clarification_retries:
                return self._route_manual_review(
                    ctx,
                    intent,
                    "No problem at all. Since we couldn't confirm your Medicare coverage, "
                    "I'll mark this for manual review. Thank you for your time.",
                    used_llm,
                )
            return self._finish_turn(
                ctx,
                "Part A generally relates to hospital coverage, while Part B relates to medical coverage. "
                "Do you know which one you have, or do you have the red, white and blue Medicare card?",
                ctx.state,
                intent,
                used_llm=used_llm,
                raw_transcript=text,
                clarification_reason="uncertain_terminology",
            )

        if interp.reason == "uncertain":
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            return self._increment_clarification_or_review(
                ctx,
                cfg,
                intent,
                "No problem. Do you have the red, white and blue Medicare card, or would you prefer to leave it unconfirmed?",
                used_llm,
                reason="uncertain",
            )

        if interp.reason == "contradictory":
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            return self._increment_clarification_or_review(
                ctx,
                cfg,
                intent,
                "I want to make sure I get that right. Do you currently have Medicare Part A, Part B, both, or neither?",
                used_llm,
                reason="contradictory",
            )

        if interp.reason == "bare_yes":
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            return self._increment_clarification_or_review(
                ctx,
                cfg,
                intent,
                "Thanks—do you have Part A, Part B, or both?",
                used_llm,
                reason="bare_yes",
            )

        # Generic unrecognized speech or unexpected off-topic question
        is_frag, _frag_reason = is_incomplete_speech_fragment(text)
        if is_frag and "?" not in text:
            ctx.state = ConversationState.MEDICARE_CLARIFICATION
            ctx.technical_retry_count += 1
            ctx.clarification_reason = "speech_fragment"
            if ctx.technical_retry_count <= 4:
                return self._finish_turn(
                    ctx,
                    "Go ahead, I'm listening—do you have Medicare Part A, Part B, or both?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    raw_transcript=text,
                    clarification_reason="speech_fragment",
                )

        ctx.state = ConversationState.MEDICARE_CLARIFICATION
        if "?" in text or text.lower().startswith(("what ", "where ", "do you ", "can you ", "how ")):
            base_alt = (
                "I can only help with a couple of quick Medicare questions right now—"
                "do you currently have Medicare Part A, Part B, or both?"
            )
        else:
            base_alt = (
                "Could you tell me if you have Hospital Part A, Medical Part B, both, or neither?"
                if "Part A, Part B, or both" in ctx.last_bot_utterance
                else "Just to be sure, do you have Medicare Part A, Part B, or both?"
            )
        polished, mode, extra_llm_ms = await self._nlg.maybe_polish_unexpected_turn(
            ctx,
            cfg,
            text,
            intent,
            required_action="clarify_medicare_part_a_or_b",
            required_question="Do you have Medicare Part A, Part B, or both?",
            fallback_reply=base_alt,
            llm_provider=self._llm,
        )
        ctx.metadata_llm_ms = float(getattr(ctx, "metadata_llm_ms", 0.0) or 0.0) + extra_llm_ms  # type: ignore[attr-defined]
        res = self._increment_clarification_or_review(
            ctx,
            cfg,
            intent,
            polished,
            used_llm or (mode == "openrouter_llm"),
            reason="unrecognized",
        )
        res.response_mode = mode
        return res

    async def _handle_age_stage(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        # Preserve any Medicare coverage detail voluntarily mentioned alongside age
        multi_cov = parse_medicare_coverage(text)
        if multi_cov in {MedicareCoverage.PART_A, MedicareCoverage.PART_B, MedicareCoverage.BOTH}:
            ctx.coverage = multi_cov
            ctx.record_event("COVERAGE_CONFIRMED", multi_cov.value)

        age_res = parse_age(text)

        if age_res.declined or intent == CustomerIntent.NEGATIVE_ANSWER:
            ctx.age_declined = True
            ctx.record_event("AGE_DECLINED")
            return self._route_manual_review(
                ctx,
                intent,
                "I completely respect that. I'll note this for manual review instead. "
                "Thank you for your time today.",
                used_llm,
            )

        if age_res.is_future and age_res.age is not None:
            ctx.age = age_res.age - 1
            ctx.age_is_future = True
            ctx.state = ConversationState.AGE_CLARIFICATION
            return self._increment_clarification_or_review(
                ctx,
                cfg,
                intent,
                f"Just to clarify, are you currently {age_res.age - 1} and turning {age_res.age} soon?",
                used_llm,
            )

        if age_res.is_ambiguous:
            ctx.age_ambiguous = True
            ctx.state = ConversationState.AGE_CLARIFICATION
            return self._increment_clarification_or_review(
                ctx,
                cfg,
                intent,
                "Thank you. Could you share your exact current age, please?",
                used_llm,
            )

        if age_res.age is not None:
            ctx.age = age_res.age
            ctx.age_is_future = False
            ctx.age_ambiguous = False
            ctx.clarification_count = 0
            ctx.record_event("AGE_CONFIRMED", str(age_res.age))
            return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)

        # Could not parse an age (or caller asked an off-topic question)
        is_frag, _frag_reason = is_incomplete_speech_fragment(text)
        if is_frag and "?" not in text:
            ctx.state = ConversationState.AGE_CLARIFICATION
            ctx.technical_retry_count += 1
            ctx.clarification_reason = "speech_fragment"
            if ctx.technical_retry_count <= 4:
                return self._finish_turn(
                    ctx,
                    "Go ahead, I'm listening—could you finish sharing how old you are?",
                    ctx.state,
                    intent,
                    used_llm=used_llm,
                    raw_transcript=text,
                    clarification_reason="speech_fragment",
                )

        ctx.state = ConversationState.AGE_CLARIFICATION
        if "?" in text or text.lower().startswith(("what ", "where ", "do you ", "can you ")):
            base_age_q = "I'm only able to help with these quick Medicare questions—may I ask how old you are?"
        else:
            base_age_q = "I didn't quite catch your age. Could you please tell me how old you are?"
        polished_age, mode_age, extra_ms = await self._nlg.maybe_polish_unexpected_turn(
            ctx,
            cfg,
            text,
            intent,
            required_action="clarify_current_age",
            required_question="Could you tell me how old you are?",
            fallback_reply=base_age_q,
            llm_provider=self._llm,
        )
        ctx.metadata_llm_ms = float(getattr(ctx, "metadata_llm_ms", 0.0) or 0.0) + extra_ms  # type: ignore[attr-defined]
        res_age = self._increment_clarification_or_review(
            ctx,
            cfg,
            intent,
            polished_age,
            used_llm or (mode_age == "openrouter_llm"),
            reason="age_unparsed",
        )
        res_age.response_mode = mode_age
        return res_age

    def _handle_conditional_clarification(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        if ctx.conditional_topic_asked == "disability":
            if intent == CustomerIntent.CONFIRMED_ANSWER or detect_voluntary_disability_medicare(text) is True:
                ctx.disability_medicare_voluntary = True
            elif intent == CustomerIntent.NEGATIVE_ANSWER or detect_voluntary_disability_medicare(text) is False:
                ctx.disability_medicare_voluntary = False
            else:
                ctx.disability_medicare_voluntary = None
                return self._route_manual_review(
                    ctx,
                    intent,
                    "No problem at all. I'll route this for manual review. Thank you for your time.",
                    used_llm,
                )
        return self._run_screening_and_next(ctx, cfg, intent, used_llm=used_llm)

    def _handle_transfer_consent(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        if cfg.internal_telephone_demo and intent == CustomerIntent.CONFIRMED_ANSWER and not self._explicit_demo_yes(text):
            intent = CustomerIntent.UNCERTAIN_ANSWER
        if ctx.dnc_suppressed:
            ctx.state = ConversationState.DO_NOT_CALL
            ctx.final_outcome = FinalOutcome.DO_NOT_CALL
            return self._finish_turn(
                ctx,
                "I will stop this conversation and won't transfer you. Goodbye.",
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.DO_NOT_CALL,
                dnc_suppressed=True,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.CONFIRMED_ANSWER:
            if (
                ctx.screening_evaluation is None
                or ctx.screening_evaluation.outcome != ScreeningOutcome.QUALIFIED_FOR_CONSENT
            ):
                return self._route_manual_review(
                    ctx,
                    intent,
                    "Thank you. I'll submit this for manual review so our team can assist you.",
                    used_llm,
                )
            ctx.transfer_consent = True
            ctx.state = ConversationState.TRANSFER_READY
            ctx.final_outcome = FinalOutcome.TRANSFER_READY
            ctx.record_event("TRANSFER_READY")
            reply = "Thank you. I'll mark you ready to connect with a licensed insurance agent now. [TRANSFER]"
            if cfg.internal_telephone_demo:
                reply = "Thanks for confirming. I'll start the simulated handoff now. [TRANSFER]"
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[TRANSFER]",
                final_outcome=FinalOutcome.TRANSFER_READY,
                used_llm=used_llm,
            )

        if intent == CustomerIntent.NEGATIVE_ANSWER:
            ctx.transfer_consent = False
            ctx.state = ConversationState.NOT_INTERESTED
            ctx.final_outcome = FinalOutcome.NOT_INTERESTED
            ctx.record_event("TRANSFER_DECLINED")
            reply = "I completely understand. We won't connect you today. Thank you for your time, and have a great day."
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                signal="[DROP]",
                final_outcome=FinalOutcome.NOT_INTERESTED,
                used_llm=used_llm,
            )

        return self._increment_clarification_or_review(
            ctx,
            cfg,
            intent,
            cfg.transfer_consent_question if cfg.internal_telephone_demo else
            "Just to confirm, would you like to speak with a licensed insurance agent who can explain your options?",
            used_llm,
        )

    # ── Screening & Clarification Helpers ─────────────────────────────────────

    def _run_screening_and_next(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        ctx.state = ConversationState.SCREENING_CHECK
        evaluation = evaluate_screening(ctx, cfg.screening, allow_prototype_evaluation=True)
        ctx.screening_evaluation = evaluation
        ctx.record_event("SCREENING_EVALUATED", f"{evaluation.outcome.value}:{evaluation.rule_matched}")

        if evaluation.requires_conditional_clarification and ctx.conditional_topic_asked is None:
            ctx.conditional_topic_asked = evaluation.clarification_topic
            ctx.state = ConversationState.CONDITIONAL_CLARIFICATION
            reply = (
                "Thank you. Since you're under 65, may I ask if you receive Medicare "
                "due to a disability? You're welcome to skip this if you prefer."
            )
            return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

        if evaluation.outcome == ScreeningOutcome.QUALIFIED_FOR_CONSENT:
            ctx.state = ConversationState.TRANSFER_CONSENT
            return self._finish_turn(
                ctx,
                cfg.transfer_consent_question,
                ctx.state,
                intent,
                used_llm=used_llm,
            )

        if evaluation.outcome == ScreeningOutcome.MANUAL_REVIEW:
            return self._route_manual_review(
                ctx,
                intent,
                "Thank you for your time. I'll mark this for manual review so it can be checked accurately. Have a great day.",
                used_llm,
            )

        # SCREENING_NO_MATCH or DISABLED
        ctx.state = ConversationState.CALL_COMPLETED
        ctx.final_outcome = FinalOutcome.SCREENING_NO_MATCH
        return self._finish_turn(
            ctx,
            "Thank you for answering those questions. Based on our current criteria, we don't have a match right now. Have a great rest of your day.",
            ctx.state,
            intent,
            signal="[DROP]",
            final_outcome=FinalOutcome.SCREENING_NO_MATCH,
            used_llm=used_llm,
        )

    def _handle_communication_recovery(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        """Handle audio/connection/repeat recovery without burning normal clarification retries."""
        if cfg.natural_demo and intent == CustomerIntent.REPEAT_REQUEST:
            questions = []
            for row in reversed(ctx.history):
                if row.get('role') == 'assistant':
                    questions = re.findall(r'[^.!?]*\?', row.get('content', ''))
                    if questions:
                        break
            reply = questions[-1].strip() if questions else self._resume_question(ctx, cfg)
            return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)
        ctx.technical_retry_count += 1
        ctx.clarification_reason = intent.value.lower()
        ctx.record_event("COMMUNICATION_RECOVERY", intent.value)
        if ctx.technical_retry_count > 5:
            return self._route_manual_review(
                ctx,
                intent,
                "I'm sorry we're having trouble hearing clearly on this connection. "
                "I'll mark this for manual review so we don't keep you waiting. Thank you for your time.",
                used_llm,
            )

        if intent == CustomerIntent.REPEAT_REQUEST:
            reply = self._nlg.compose_repeat_reply(ctx, cfg, user_text)
            return self._finish_turn(
                ctx,
                reply,
                ctx.state,
                intent,
                used_llm=used_llm,
                clarification_reason=ctx.clarification_reason,
                response_mode="contextual_local",
            )

        resume_q = self._resume_question(ctx, cfg)
        if cfg.natural_demo and ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
            ctx.purpose_confirmed = True
            ctx.last_question_id = 'permission'
        if intent == CustomerIntent.SPEAK_SLOWER:
            reply = f"Of course, I'll take it slower. {resume_q}"
        elif intent in {CustomerIntent.CANNOT_HEAR, CustomerIntent.AUDIO_TOO_QUIET}:
            reply = f"I'm sorry about that—let me speak a little louder and clearer. {resume_q}"
        elif intent == CustomerIntent.SPEAK_CLEARER:
            reply = f"Sorry if the audio was unclear—let me repeat that clearly. {resume_q}"
        elif intent == CustomerIntent.CONNECTION_CONFUSION:
            reply = (
                f"Yes, I'm right here—I'm {cfg.bot_name} with {cfg.company_name}. {resume_q}"
            )
        else:
            reply = f"Sorry, I didn't catch that clearly. {resume_q}"

        return self._finish_turn(
            ctx,
            reply,
            ctx.state,
            intent,
            used_llm=used_llm,
            clarification_reason=ctx.clarification_reason,
            response_mode="contextual_local",
        )

    def _handle_repeat_request(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        user_text: str,
        intent: CustomerIntent,
        used_llm: bool,
    ) -> TurnResult:
        ctx.clarification_count += 1
        if ctx.clarification_count > max(2, cfg.max_clarification_retries + 1):
            return self._route_manual_review(
                ctx,
                intent,
                "I'm sorry we're having trouble connecting clearly. I'll mark this for manual review. Thank you for your time.",
                used_llm,
            )
        reply = self._nlg.compose_repeat_reply(ctx, cfg, user_text)
        return self._finish_turn(ctx, reply, ctx.state, intent, used_llm=used_llm)

    def _next_ack(
        self,
        ctx: SessionContext,
        category: str = "coverage",
        user_text: str = "",
    ) -> str:
        return self._nlg.select_acknowledgment(ctx, category=category, user_text=user_text)

    def _increment_clarification_or_review(
        self,
        ctx: SessionContext,
        cfg: CampaignConfig,
        intent: CustomerIntent,
        clarification_text: str,
        used_llm: bool,
        reason: str = "",
    ) -> TurnResult:
        ctx.clarification_count += 1
        if reason:
            ctx.clarification_reason = reason
        if ctx.clarification_count > cfg.max_clarification_retries:
            return self._route_manual_review(
                ctx,
                intent,
                "No problem at all. I'll note this for manual review so we don't take up more of your time. Have a great day.",
                used_llm,
            )
        return self._finish_turn(
            ctx,
            clarification_text,
            ctx.state,
            intent,
            used_llm=used_llm,
            clarification_reason=reason or ctx.clarification_reason,
        )

    def _route_manual_review(
        self,
        ctx: SessionContext,
        intent: CustomerIntent,
        reply: str,
        used_llm: bool,
    ) -> TurnResult:
        ctx.state = ConversationState.MANUAL_REVIEW
        ctx.final_outcome = FinalOutcome.MANUAL_REVIEW
        ctx.record_event("MANUAL_REVIEW")
        return self._finish_turn(
            ctx,
            reply,
            ctx.state,
            intent,
            signal="[DROP]",
            final_outcome=FinalOutcome.MANUAL_REVIEW,
            used_llm=used_llm,
        )

    def _resume_question(self, ctx: SessionContext, cfg: CampaignConfig) -> str:
        if ctx.state == ConversationState.WAITING_FOR_USER:
            return "Whenever you're ready, how can I help you today?"
        if ctx.state == ConversationState.WAITING_GREETING_RESPONSE:
            if cfg.internal_telephone_demo:
                return "May I ask two brief questions using fictional information?"
            return "Is it okay if I ask you a couple of Medicare-related questions?"
        if ctx.state == ConversationState.MEDICARE_QUESTION:
            return cfg.medicare_question
        if ctx.state == ConversationState.MEDICARE_CLARIFICATION:
            return "Do you have Medicare Part A, Part B, or both?"
        if ctx.state == ConversationState.AGE_QUESTION:
            return cfg.age_question
        if ctx.state == ConversationState.AGE_CLARIFICATION:
            return "Could you share your exact current age, please?"
        if ctx.state == ConversationState.CONDITIONAL_CLARIFICATION:
            return "May I ask if you receive Medicare due to a disability?"
        if ctx.state == ConversationState.TRANSFER_CONSENT:
            return cfg.transfer_consent_question
        return "How can I help you today?"

    def _finish_turn(
        self,
        ctx: SessionContext,
        response_text: str,
        new_state: ConversationState,
        intent: CustomerIntent,
        signal: Optional[str] = None,
        final_outcome: Optional[FinalOutcome] = None,
        dnc_suppressed: bool = False,
        used_llm: bool = False,
        raw_transcript: str = "",
        interpreted_candidate: str = "",
        contextual_correction_applied: bool = False,
        confirmation_required: bool = False,
        clarification_reason: str = "",
        response_mode: str = "",
    ) -> TurnResult:
        if ctx.previous_question_state != new_state:
            ctx.repeat_count_in_stage = 0
            ctx.previous_question_state = new_state

        demo = ctx.campaign_snapshot is not None and ctx.campaign_snapshot.natural_demo
        if signal is None and ctx.campaign_snapshot is not None and not (demo and intent == CustomerIntent.REPEAT_REQUEST):
            response_text = self._nlg.ensure_non_repetitive(ctx, response_text, ctx.campaign_snapshot)

        if demo:
            response_text = response_text.replace('an automated assistant', 'your AI assistant').replace('an assistant', 'your AI assistant')
            # Local fallback templates may contain a bare identity; retain disclosure
            # for the demo's first introduction without altering legacy campaigns.
            response_text = response_text.replace(
                f"Hi, this is {ctx.campaign_snapshot.bot_name}, from ",
                f"Hi, this is {ctx.campaign_snapshot.bot_name}, your AI assistant from ")
            # Preserve first disclosure and explicit identity answers, without recurring introductions.
            disclosed = any(row.get('role') == 'assistant' and
                ('your AI assistant' in row.get('content', '') or 'an automated assistant' in row.get('content', ''))
                for row in ctx.history)
            if disclosed and intent != CustomerIntent.IDENTITY_QUESTION:
                cfg = ctx.campaign_snapshot
                prefix = r"(?:Hi, this is|I'm|This is|My name is) " + re.escape(cfg.bot_name)
                response_text = re.sub(prefix + r', (?:and I\x27m )?your AI assistant (?:from|with) ' +
                    re.escape(cfg.company_name) + r'[.,—]\s*', '', response_text)

        llm_ms = float(getattr(ctx, "metadata_llm_ms", 0.0) or 0.0)
        eff_mode = response_mode or ("openrouter_llm" if used_llm else "contextual_local")
        ctx.last_bot_utterance = response_text
        ctx.history.append({"role": "assistant", "content": response_text})
        if ctx.final_outcome is not None and final_outcome is None:
            final_outcome = ctx.final_outcome
            signal = signal or "[DROP]"
        return TurnResult(
            response_text=response_text,
            new_state=new_state,
            detected_intent=intent,
            signal=signal,
            final_outcome=final_outcome,
            dnc_suppressed=dnc_suppressed,
            screening_outcome=(
                ctx.screening_evaluation.outcome.value
                if ctx.screening_evaluation
                else None
            ),
            used_llm=used_llm,
            llm_latency_ms=round(llm_ms, 2),
            response_mode=eff_mode,
            raw_transcript=raw_transcript,
            interpreted_candidate=interpreted_candidate,
            contextual_correction_applied=contextual_correction_applied,
            confirmation_required=confirmation_required,
            clarification_reason=clarification_reason or ctx.clarification_reason,
        )
