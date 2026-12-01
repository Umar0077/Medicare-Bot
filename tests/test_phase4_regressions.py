"""Phase 4: 52+ regression scenarios, phonetic confirmation, negative controls, and audio pipeline tests."""

from __future__ import annotations

import json
import unittest
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from voicebot.config import CampaignConfig, LLMConfig, STTConfig, ScreeningCriteriaConfig
from voicebot.models import (
    ConversationState,
    CustomerIntent,
    MedicareCoverage,
    SessionContext,
)
from voicebot.nlu import parse_age
from voicebot.state_machine import ConversationEngine
from voicebot.stt import VoskModelManager
from voicebot.tts import format_for_tts


@dataclass
class Phase4Record:
    test_id: str
    intended_phrase: str
    actual_stt_transcript: str
    confidence: float
    detected_intent: str
    interpreted_candidate: str
    expected_response_substr: str
    actual_response: str
    previous_state: str
    next_state: str
    confirmation_required: bool
    passed: bool
    failure_explanation: str = ""


def _cfg() -> CampaignConfig:
    return CampaignConfig(
        name="phase4",
        company_name="Low Insurance Cost Medicare",
        bot_name="Lisa",
        screening=ScreeningCriteriaConfig(enabled=True, compliance_approved=True),
        llm=LLMConfig(api_key=""),
    )


def _ctx_at(
    engine: ConversationEngine,
    state: ConversationState,
    pending: Optional[MedicareCoverage] = None,
) -> SessionContext:
    ctx = SessionContext(client_id="p4")
    cfg = _cfg()
    engine.start_session(ctx, cfg, user_first=True)
    if state == ConversationState.WAITING_FOR_USER:
        return ctx
    ctx.introduction_delivered = True
    ctx.greeting_confirmed = True
    ctx.state = ConversationState.WAITING_GREETING_RESPONSE
    if state == ConversationState.WAITING_GREETING_RESPONSE:
        return ctx
    ctx.purpose_disclosed = True
    ctx.purpose_confirmed = True
    ctx.permission_to_continue = True
    ctx.state = ConversationState.MEDICARE_QUESTION
    if state == ConversationState.MEDICARE_QUESTION:
        return ctx
    if state == ConversationState.MEDICARE_CLARIFICATION:
        ctx.state = ConversationState.MEDICARE_CLARIFICATION
        ctx.pending_coverage_confirmation = pending
        return ctx
    ctx.coverage = MedicareCoverage.PART_A
    ctx.state = ConversationState.AGE_QUESTION
    if state == ConversationState.AGE_QUESTION:
        return ctx
    return ctx


# 52 distinct Phase 4 regression cases
PHASE4_CASES: list[
    tuple[str, ConversationState, Optional[MedicareCoverage], str, str, ConversationState, str, bool]
] = [
    # (id, prev_state, pending, intended, stt_input, exp_next_state, exp_substr, exp_confirm_req)
    ("P01", ConversationState.WAITING_FOR_USER, None, "Hello.", "Hello.", ConversationState.WAITING_GREETING_RESPONSE, "Hi, this is Lisa", False),
    ("P02", ConversationState.WAITING_GREETING_RESPONSE, None, "I'm doing good.", "I'm doing good.", ConversationState.WAITING_GREETING_RESPONSE, "Glad to hear that", False),
    ("P03", ConversationState.WAITING_GREETING_RESPONSE, None, "Yes, continue please.", "Yes, continue please.", ConversationState.MEDICARE_QUESTION, "Part A or Part B", False),
    ("P04", ConversationState.MEDICARE_QUESTION, None, "I have Part A.", "I have park a.", ConversationState.MEDICARE_CLARIFICATION, "Did you mean Medicare Part A", True),
    ("P05", ConversationState.MEDICARE_CLARIFICATION, MedicareCoverage.PART_A, "Yes.", "Yes.", ConversationState.AGE_QUESTION, "how old", False),
    ("P06", ConversationState.MEDICARE_QUESTION, None, "I have Part B.", "I have bark be.", ConversationState.MEDICARE_CLARIFICATION, "did you say Medicare Part B", True),
    ("P07", ConversationState.MEDICARE_CLARIFICATION, MedicareCoverage.PART_B, "Yes, Part B.", "Yes, Part B.", ConversationState.AGE_QUESTION, "how old", False),
    ("P08", ConversationState.MEDICARE_QUESTION, None, "I think so I have Part A.", "I think so I have Part A.", ConversationState.MEDICARE_CLARIFICATION, "confirm, do you currently have Part A", True),
    ("P09", ConversationState.MEDICARE_QUESTION, None, "I have Part A.", "I have part eight.", ConversationState.MEDICARE_CLARIFICATION, "Did you mean Medicare Part A", True),
    ("P10", ConversationState.MEDICARE_QUESTION, None, "I have Part A.", "I have part hey.", ConversationState.MEDICARE_CLARIFICATION, "Did you mean Medicare Part A", True),
    ("P11", ConversationState.MEDICARE_QUESTION, None, "I have Part B.", "I have bark b.", ConversationState.MEDICARE_CLARIFICATION, "did you say Medicare Part B", True),
    ("P12", ConversationState.MEDICARE_QUESTION, None, "I have Part B.", "I have part bee.", ConversationState.MEDICARE_CLARIFICATION, "did you say Medicare Part B", True),
    ("P13", ConversationState.MEDICARE_QUESTION, None, "I have Part A and Part B.", "I have park a and bark be.", ConversationState.MEDICARE_CLARIFICATION, "both Part A and Part B", True),
    # Negative controls: must NEVER turn into confirmed coverage!
    ("P14", ConversationState.MEDICARE_QUESTION, None, "I don't have park a.", "I don't have park a.", ConversationState.CALL_COMPLETED, "don't have a match", False),
    ("P15", ConversationState.MEDICARE_QUESTION, None, "Not bark be.", "Not bark be.", ConversationState.CALL_COMPLETED, "don't have a match", False),
    ("P16", ConversationState.MEDICARE_QUESTION, None, "I don't have either.", "I don't have either.", ConversationState.CALL_COMPLETED, "don't have a match", False),
    ("P17", ConversationState.MEDICARE_QUESTION, None, "No Medicare.", "No Medicare.", ConversationState.CALL_COMPLETED, "don't have a match", False),
    ("P18", ConversationState.MEDICARE_CLARIFICATION, MedicareCoverage.PART_A, "No, I meant Part B.", "No, I meant Part B.", ConversationState.AGE_QUESTION, "how old", False),
    ("P19", ConversationState.MEDICARE_CLARIFICATION, MedicareCoverage.PART_A, "No.", "No.", ConversationState.MEDICARE_CLARIFICATION, "Part A, Part B, both, or neither", False),
    # Direct Part A/B variations
    ("P20", ConversationState.MEDICARE_QUESTION, None, "Part A.", "Part A.", ConversationState.AGE_QUESTION, "how old", False),
    ("P21", ConversationState.MEDICARE_QUESTION, None, "Part B.", "Part B.", ConversationState.AGE_QUESTION, "how old", False),
    ("P22", ConversationState.MEDICARE_QUESTION, None, "I have both.", "I have both.", ConversationState.AGE_QUESTION, "how old", False),
    ("P23", ConversationState.MEDICARE_QUESTION, None, "I only have Part A.", "I only have Part A.", ConversationState.AGE_QUESTION, "how old", False),
    ("P24", ConversationState.MEDICARE_QUESTION, None, "I have A but not B.", "I have A but not B.", ConversationState.AGE_QUESTION, "how old", False),
    ("P25", ConversationState.MEDICARE_QUESTION, None, "I have B but not A.", "I have B but not A.", ConversationState.AGE_QUESTION, "how old", False),
    ("P26", ConversationState.MEDICARE_QUESTION, None, "I'm not sure.", "I'm not sure.", ConversationState.MEDICARE_CLARIFICATION, "red, white and blue", False),
    ("P27", ConversationState.MEDICARE_QUESTION, None, "What is Part B?", "What is Part B?", ConversationState.MEDICARE_CLARIFICATION, "hospital coverage", False),
    ("P28", ConversationState.MEDICARE_QUESTION, None, "I have the red, white and blue Medicare card.", "I have the red, white and blue Medicare card.", ConversationState.MEDICARE_CLARIFICATION, "Hospital Part A, Medical Part B, or both", False),
    ("P29", ConversationState.MEDICARE_QUESTION, None, "Could you repeat that?", "Could you repeat that?", ConversationState.MEDICARE_QUESTION, "Part A or Part B", False),
    ("P30", ConversationState.MEDICARE_QUESTION, None, "I think I have Part B.", "I think I have Part B.", ConversationState.MEDICARE_CLARIFICATION, "confirm, do you currently have Part B", True),
    ("P31", ConversationState.MEDICARE_QUESTION, None, "Maybe both.", "Maybe both.", ConversationState.MEDICARE_CLARIFICATION, "both Part A and Part B", True),
    ("P32", ConversationState.MEDICARE_QUESTION, None, "I have Part A and no Medicare.", "I have Part A and no Medicare.", ConversationState.MEDICARE_CLARIFICATION, "make sure", False),
    # Age recognition cases
    ("P33", ConversationState.AGE_QUESTION, None, "I'm sixty-five.", "I'm sixty-five.", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P34", ConversationState.AGE_QUESTION, None, "I'm seventy-two.", "I'm seventy-two.", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P35", ConversationState.AGE_QUESTION, None, "I'm eighty-five.", "I'm eighty-five.", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P36", ConversationState.AGE_QUESTION, None, "I just turned seventy.", "I just turned seventy.", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P37", ConversationState.AGE_QUESTION, None, "I'm sixty-four, almost sixty-five.", "I'm sixty-four, almost sixty-five.", ConversationState.CONDITIONAL_CLARIFICATION, "disability", False),
    ("P38", ConversationState.AGE_QUESTION, None, "I'm seventy, sorry, seventy-two.", "I'm seventy, sorry, seventy-two.", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P39", ConversationState.AGE_QUESTION, None, "My zip is 33101", "My zip is 33101", ConversationState.AGE_CLARIFICATION, "how old", False),
    ("P40", ConversationState.AGE_QUESTION, None, "Born in 1952", "Born in 1952", ConversationState.AGE_CLARIFICATION, "how old", False),
    ("P41", ConversationState.AGE_QUESTION, None, "I prefer not to say", "I prefer not to say", ConversationState.MANUAL_REVIEW, "manual review", False),
    ("P42", ConversationState.AGE_QUESTION, None, "I'm 86", "I'm 86", ConversationState.CALL_COMPLETED, "don't have a match", False),
    # Identity, purpose, refusal, DNC, hold
    ("P43", ConversationState.WAITING_GREETING_RESPONSE, None, "Who are you?", "Who are you?", ConversationState.WAITING_GREETING_RESPONSE, "Low Insurance Cost Medicare", False),
    ("P44", ConversationState.MEDICARE_QUESTION, None, "Where are you calling from?", "Where are you calling from?", ConversationState.MEDICARE_QUESTION, "Low Insurance Cost Medicare", False),
    ("P45", ConversationState.AGE_QUESTION, None, "Why are you asking?", "Why are you asking?", ConversationState.AGE_QUESTION, "how old", False),
    ("P46", ConversationState.MEDICARE_QUESTION, None, "Hold on a second", "Hold on a second", ConversationState.MEDICARE_QUESTION, "take your time", False),
    ("P47", ConversationState.MEDICARE_QUESTION, None, "Stop", "Stop", ConversationState.CALL_COMPLETED, "thank you", False),
    ("P48", ConversationState.AGE_QUESTION, None, "Not interested", "Not interested", ConversationState.NOT_INTERESTED, "understand", False),
    ("P49", ConversationState.MEDICARE_QUESTION, None, "Do not call me", "Do not call me", ConversationState.DO_NOT_CALL, "do-not-call", False),
    ("P50", ConversationState.WAITING_FOR_USER, None, "I have Part A and B and I am 71", "I have Part A and B and I am 71", ConversationState.TRANSFER_CONSENT, "licensed insurance agent", False),
    ("P51", ConversationState.MEDICARE_QUESTION, None, "Hospital coverage", "Hospital coverage", ConversationState.AGE_QUESTION, "how old", False),
    ("P52", ConversationState.MEDICARE_QUESTION, None, "Medical coverage", "Medical coverage", ConversationState.AGE_QUESTION, "how old", False),
]


class TestPhase4Regressions(unittest.IsolatedAsyncioTestCase):
    async def test_52_phase4_regression_scenarios(self) -> None:
        engine = ConversationEngine(llm_provider=None)
        records: list[Phase4Record] = []

        for (
            tid,
            prev_state,
            pending,
            intended,
            stt_in,
            exp_next,
            exp_sub,
            exp_conf,
        ) in PHASE4_CASES:
            ctx = _ctx_at(engine, prev_state, pending=pending)
            turn = await engine.handle_turn(ctx, stt_in)
            reasons: list[str] = []
            if turn.new_state != exp_next:
                reasons.append(f"state {turn.new_state.value} != {exp_next.value}")
            if exp_sub.lower() not in turn.response_text.lower():
                reasons.append(f"missing '{exp_sub}' in '{turn.response_text}'")
            if turn.confirmation_required != exp_conf:
                reasons.append(f"confirmation_required {turn.confirmation_required} != {exp_conf}")
            if tid == "P02" and "Low Insurance Cost Medicare" in turn.response_text:
                reasons.append("repeated full introduction after already introduced")

            records.append(
                Phase4Record(
                    test_id=tid,
                    intended_phrase=intended,
                    actual_stt_transcript=stt_in,
                    confidence=1.0,
                    detected_intent=turn.detected_intent.value,
                    interpreted_candidate=turn.interpreted_candidate,
                    expected_response_substr=exp_sub,
                    actual_response=turn.response_text,
                    previous_state=prev_state.value,
                    next_state=turn.new_state.value,
                    confirmation_required=turn.confirmation_required,
                    passed=len(reasons) == 0,
                    failure_explanation="; ".join(reasons),
                )
            )

        Path("tests/phase4_matrix_results.json").write_text(
            json.dumps([asdict(r) for r in records], indent=2),
            encoding="utf-8",
        )
        failed = [r for r in records if not r.passed]
        self.assertEqual(
            len(failed),
            0,
            "\n".join(f"{r.test_id}: {r.failure_explanation}" for r in failed),
        )

    async def test_exact_reported_sequence_does_not_hit_manual_review(self) -> None:
        engine = ConversationEngine(llm_provider=None)
        ctx = SessionContext(client_id="exact_repro")
        engine.start_session(ctx, _cfg(), user_first=True)

        turns = [
            "Hello.",
            "I'm doing good.",
            "Yes, continue please.",
            "I have park a.",
            "I have bark be.",
            "I think so I have Part A.",
            "Yes.",
            "I'm seventy, sorry, seventy-two.",
            "Yes, please connect me.",
        ]
        for u in turns:
            res = await engine.handle_turn(ctx, u)
        self.assertEqual(ctx.coverage, MedicareCoverage.PART_A)
        self.assertEqual(ctx.age, 72)
        self.assertEqual(res.new_state, ConversationState.TRANSFER_READY)
        self.assertEqual(res.signal, "[TRANSFER]")

    def test_pronunciation_formatting_and_age_edge_cases(self) -> None:
        fmt = format_for_tts("Do you have Medicare Part A or Part B? Or Parts A and B?")
        self.assertIn("Part-A", fmt)
        self.assertIn("Part-B", fmt)
        self.assertIn("Part-A and Part-B", fmt)

        a1 = parse_age("I'm sixty-four, almost sixty-five.")
        self.assertEqual(a1.age, 64)
        self.assertFalse(a1.is_future)

        a2 = parse_age("I'm seventy, sorry, seventy-two.")
        self.assertEqual(a2.age, 72)

    def test_audio_pipeline_noise_and_vad(self) -> None:
        vm = VoskModelManager()
        sess = vm.create_session(16000, STTConfig())
        # Low-level background noise must not be treated as speech
        noise = np.random.normal(0, 25, 4000).astype(np.int16).tobytes()
        r_noise = sess.process_chunk(noise)
        self.assertFalse(r_noise.speech_detected)
        self.assertFalse(r_noise.meaningful)
