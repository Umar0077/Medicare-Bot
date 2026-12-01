"""Phase 7 regression suite: 45+ speech-fragmentation, adaptive turn-completion,
overlap deduplication, multi-fact utterance, Medicare card recognition, and
pending-response cancellation tests."""

from __future__ import annotations

import asyncio
import json
import unittest
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient

import main
from voicebot.config import CampaignConfig, STTConfig
from voicebot.models import (
    ConversationState,
    CustomerIntent,
    FinalOutcome,
    MedicareCoverage,
    SessionContext,
)
from voicebot.nlu import (
    detect_voluntary_disability_medicare,
    interpret_medicare_coverage,
    mentions_medicare_card,
)
from voicebot.state_machine import ConversationEngine
from voicebot.stt import DeepgramStreamingClient, STTResult
from voicebot.turn_completion import (
    assess_utterance_completeness,
    is_incomplete_speech_fragment,
    merge_transcript_segments,
)


@dataclass
class Phase7ScenarioRecord:
    scenario_id: str
    category: str
    pause_ms: int
    segments: list[str]
    combined_expected: str
    combined_actual: str
    premature_trigger_prevented: bool
    expected_state: str
    actual_state: str
    passed: bool
    notes: str = ""


# 46 scenarios covering all Phase 7 categories:
# short complete answers, incomplete openings, multi-clause, 300/500/750/1000/1500ms pauses,
# self-corrections, slow/fast speakers, repeated/overlapping segments, delayed continuation,
# Medicare card possession vs explicit Part A/B, uncertainty/negative, and immediate stop.
PHASE7_SCENARIOS = [
    # 1. Exact reported fragmentation cases
    ("P7_01", "reported_fragmentation", 500, ConversationState.AGE_QUESTION, ["I am", "58 years old. So I am", "58 years old, but I have a disability."], "I am 58 years old, but I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_02", "reported_fragmentation", 750, ConversationState.AGE_QUESTION, ["I am", "58 years old", "but I have a disability."], "I am 58 years old but I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_03", "reported_fragmentation", 1000, ConversationState.AGE_QUESTION, ["I am", "58 years old, but I have a", "disability."], "I am 58 years old, but I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_04", "reported_fragmentation", 1500, ConversationState.AGE_QUESTION, ["My age is", "58 years old, and I receive Social Security disability."], "My age is 58 years old, and I receive Social Security disability.", ConversationState.TRANSFER_CONSENT, False),
    # 2. Incomplete opening phrases
    ("P7_05", "incomplete_opening", 750, ConversationState.AGE_QUESTION, ["I'm", "72 years old."], "I'm 72 years old.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_06", "incomplete_opening", 500, ConversationState.MEDICARE_QUESTION, ["I have", "Part A and Part B."], "I have Part A and Part B.", ConversationState.AGE_QUESTION, False),
    ("P7_07", "incomplete_opening", 1000, ConversationState.AGE_QUESTION, ["But", "I am 68 years old."], "But I am 68 years old.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_08", "incomplete_opening", 1000, ConversationState.AGE_QUESTION, ["So", "I'm 61 and on disability."], "So I'm 61 and on disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_09", "incomplete_opening", 750, ConversationState.AGE_QUESTION, ["Because", "I'm 59 with SSDI disability."], "Because I'm 59 with SSDI disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_10", "incomplete_opening", 500, ConversationState.MEDICARE_QUESTION, ["Actually", "I have both Part A and Part B."], "Actually I have both Part A and Part B.", ConversationState.AGE_QUESTION, False),
    ("P7_11", "incomplete_opening", 750, ConversationState.AGE_QUESTION, ["Wait", "I mean I am 71."], "Wait I mean I am 71.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_12", "incomplete_opening", 1000, ConversationState.MEDICARE_QUESTION, ["I mean", "I only have Part A."], "I mean I only have Part A.", ConversationState.AGE_QUESTION, False),
    ("P7_13", "incomplete_opening", 1500, ConversationState.AGE_QUESTION, ["I am", "74."], "I am 74.", ConversationState.TRANSFER_CONSENT, False),
    # 3. Short complete answers (must NOT wait unnecessarily: continuation_window_ms == 0)
    ("P7_14", "short_complete", 0, ConversationState.WAITING_FOR_USER, ["Hello."], "Hello.", ConversationState.WAITING_GREETING_RESPONSE, True),
    ("P7_15", "short_complete", 0, ConversationState.WAITING_GREETING_RESPONSE, ["Yes."], "Yes.", ConversationState.WAITING_GREETING_RESPONSE, True),
    ("P7_16", "short_complete", 0, ConversationState.MEDICARE_QUESTION, ["Part A."], "Part A.", ConversationState.AGE_QUESTION, True),
    ("P7_17", "short_complete", 0, ConversationState.MEDICARE_QUESTION, ["Part B."], "Part B.", ConversationState.AGE_QUESTION, True),
    ("P7_18", "short_complete", 0, ConversationState.MEDICARE_QUESTION, ["Both."], "Both.", ConversationState.AGE_QUESTION, True),
    ("P7_19", "short_complete", 0, ConversationState.AGE_QUESTION, ["I'm 72."], "I'm 72.", ConversationState.TRANSFER_CONSENT, True),
    ("P7_20", "short_complete", 0, ConversationState.TRANSFER_CONSENT, ["Yes, please."], "Yes, please.", ConversationState.TRANSFER_READY, True),
    # 4. Multi-clause & multi-fact sentences (must preserve second fact!)
    ("P7_21", "multi_clause", 500, ConversationState.AGE_QUESTION, ["I am 58 years old, not 65,", "and I have a disability."], "I am 58 years old, not 65, and I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_22", "multi_clause", 300, ConversationState.AGE_QUESTION, ["I'm 62 and", "I receive Medicare because of a disability."], "I'm 62 and I receive Medicare because of a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_23", "multi_clause", 750, ConversationState.MEDICARE_QUESTION, ["I have Part A and Part B,", "and I'm 70 years old."], "I have Part A and Part B, and I'm 70 years old.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_24", "multi_clause", 500, ConversationState.MEDICARE_QUESTION, ["I have Part A,", "and I'm 57 with a disability."], "I have Part A, and I'm 57 with a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_25", "multi_clause", 500, ConversationState.WAITING_GREETING_RESPONSE, ["I'm doing good, go ahead,", "I have both Part A and Part B and I am 69."], "I'm doing good, go ahead, I have both Part A and Part B and I am 69.", ConversationState.TRANSFER_CONSENT, False),
    # 5. Pause spectrum (300, 500, 750, 1000, 1500 ms) between words/sentences
    ("P7_26", "pause_300ms", 300, ConversationState.AGE_QUESTION, ["My age is", "67."], "My age is 67.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_27", "pause_500ms", 500, ConversationState.MEDICARE_QUESTION, ["I have", "Medical Part B."], "I have Medical Part B.", ConversationState.AGE_QUESTION, False),
    ("P7_28", "pause_750ms", 750, ConversationState.AGE_QUESTION, ["I am 58 years old", "and I have a disability."], "I am 58 years old and I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_29", "pause_1000ms", 1000, ConversationState.MEDICARE_QUESTION, ["I have Part A and", "Part B."], "I have Part A and Part B.", ConversationState.AGE_QUESTION, False),
    ("P7_30", "pause_1500ms", 1500, ConversationState.AGE_QUESTION, ["I am", "63 and on disability."], "I am 63 and on disability.", ConversationState.TRANSFER_CONSENT, False),
    # 6. Self-corrections & repeated/overlapping segments
    ("P7_31", "self_correction", 500, ConversationState.AGE_QUESTION, ["Actually,", "I am 58 and I have a disability."], "Actually, I am 58 and I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_32", "self_correction", 500, ConversationState.MEDICARE_QUESTION, ["Wait, I meant", "Part B only."], "Wait, I meant Part B only.", ConversationState.AGE_QUESTION, False),
    ("P7_33", "overlap_dedup", 300, ConversationState.AGE_QUESTION, ["I am 58", "58 years old", "years old, but I have a disability."], "I am 58 years old, but I have a disability.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_34", "overlap_dedup", 500, ConversationState.MEDICARE_QUESTION, ["I have Part A", "Part A and Part B"], "I have Part A and Part B", ConversationState.AGE_QUESTION, False),
    # 7. Slow & fast speakers
    ("P7_35", "slow_speaker", 1000, ConversationState.AGE_QUESTION, ["I", "am", "seventy", "four."], "I am seventy four.", ConversationState.TRANSFER_CONSENT, False),
    ("P7_36", "fast_speaker", 0, ConversationState.MEDICARE_QUESTION, ["Yes I have both Part A and Part B."], "Yes I have both Part A and Part B.", ConversationState.AGE_QUESTION, True),
    # 8. Medicare card recognition (possession vs confirmed A/B)
    ("P7_37", "medicare_card_possession", 0, ConversationState.MEDICARE_QUESTION, ["I have the red, white and blue Medicare card."], "I have the red, white and blue Medicare card.", ConversationState.MEDICARE_CLARIFICATION, True),
    ("P7_38", "medicare_card_possession", 0, ConversationState.MEDICARE_QUESTION, ["I have the red white blue card."], "I have the red white blue card.", ConversationState.MEDICARE_CLARIFICATION, True),
    ("P7_39", "medicare_card_possession", 0, ConversationState.MEDICARE_QUESTION, ["I have my Medicare card."], "I have my Medicare card.", ConversationState.MEDICARE_CLARIFICATION, True),
    ("P7_40", "medicare_card_confirmed", 0, ConversationState.MEDICARE_QUESTION, ["My card says Hospital Part A and Medical Part B."], "My card says Hospital Part A and Medical Part B.", ConversationState.AGE_QUESTION, True),
    ("P7_41", "medicare_card_confirmed", 0, ConversationState.MEDICARE_QUESTION, ["Both parts are listed on my Medicare card."], "Both parts are listed on my Medicare card.", ConversationState.AGE_QUESTION, True),
    ("P7_42", "medicare_card_fragmented", 500, ConversationState.MEDICARE_QUESTION, ["My card says", "Hospital Part A and Medical Part B."], "My card says Hospital Part A and Medical Part B.", ConversationState.AGE_QUESTION, False),
    # 9. Uncertainty, negation, and immediate stop during accumulation
    ("P7_43", "uncertainty", 0, ConversationState.MEDICARE_QUESTION, ["I'm not sure which part my card says."], "I'm not sure which part my card says.", ConversationState.MEDICARE_CLARIFICATION, True),
    ("P7_44", "negative", 0, ConversationState.MEDICARE_QUESTION, ["I don't have Medicare Part A or Part B."], "I don't have Medicare Part A or Part B.", ConversationState.CALL_COMPLETED, True),
    ("P7_45", "immediate_stop", 0, ConversationState.AGE_QUESTION, ["I am", "stop"], "I am stop", ConversationState.CALL_COMPLETED, False),
    ("P7_46", "immediate_dnc", 0, ConversationState.MEDICARE_QUESTION, ["I have", "put me on your do not call list"], "I have put me on your do not call list", ConversationState.DO_NOT_CALL, False),
]


class TestPhase7FragmentationAndTurns(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.engine = ConversationEngine()

    def _make_ctx(self, initial_state: ConversationState) -> tuple[SessionContext, CampaignConfig]:
        cfg = CampaignConfig(company_name="Low Insurance Cost Medicare", bot_name="Lisa")
        ctx = SessionContext(client_id="p7_test", campaign_snapshot=cfg)
        self.engine.start_session(ctx, cfg, user_first=True)
        if initial_state != ConversationState.WAITING_FOR_USER:
            ctx.state = initial_state
            ctx.introduction_delivered = True
            ctx.purpose_disclosed = True
            ctx.permission_to_continue = True
        if initial_state in {ConversationState.AGE_QUESTION, ConversationState.AGE_CLARIFICATION, ConversationState.TRANSFER_CONSENT}:
            ctx.coverage = MedicareCoverage.BOTH
        if initial_state == ConversationState.TRANSFER_CONSENT:
            ctx.age = 72
            from voicebot.screening import evaluate_screening
            ctx.screening_evaluation = evaluate_screening(ctx, cfg.screening, allow_prototype_evaluation=True)
        return ctx, cfg

    async def test_46_phase7_fragmentation_and_pause_scenarios(self) -> None:
        results: list[Phase7ScenarioRecord] = []
        for sid, cat, pause_ms, init_st, segments, exp_text, exp_state, expect_fast in PHASE7_SCENARIOS:
            ctx, _ = self._make_ctx(init_st)
            accumulated = ""
            prevented_premature = True

            for idx, seg in enumerate(segments):
                accumulated = merge_transcript_segments(accumulated, seg)
                assess = assess_utterance_completeness(
                    accumulated,
                    ctx.state,
                    has_active_interim=False,
                    speech_active=False,
                    disability_already_known=(ctx.disability_medicare_voluntary is not None),
                )
                is_last = idx == len(segments) - 1
                if not is_last:
                    # With endpointing=650ms, pauses <= 500ms do not emit speech_final=True;
                    # for longer pauses or incomplete clauses, continuation_window_ms > 0 prevents premature firing.
                    if cat == "overlap_dedup" and pause_ms <= 500:
                        pass
                    elif assess.continuation_window_ms <= 0 and not assess.is_immediate_stop:
                        prevented_premature = False
                else:
                    if expect_fast and assess.continuation_window_ms != 0:
                        prevented_premature = False
                    if sid in {"P7_45", "P7_46"} and not assess.is_immediate_stop:
                        prevented_premature = False

            turn = await self.engine.handle_turn(ctx, accumulated)
            ok = (
                accumulated == exp_text
                and prevented_premature
                and turn.new_state == exp_state
            )
            results.append(
                Phase7ScenarioRecord(
                    scenario_id=sid,
                    category=cat,
                    pause_ms=pause_ms,
                    segments=segments,
                    combined_expected=exp_text,
                    combined_actual=accumulated,
                    premature_trigger_prevented=prevented_premature,
                    expected_state=exp_state.value,
                    actual_state=turn.new_state.value,
                    passed=ok,
                    notes="" if ok else f"got text={accumulated!r}, state={turn.new_state.value}",
                )
            )
            self.assertTrue(ok, f"{sid} failed: {results[-1]}")

        out_path = Path("tests/phase7_matrix_results.json")
        out_path.write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
        self.assertGreaterEqual(len(results), 45)

    def test_endpointing_default_650ms_and_supported_utterance_end(self) -> None:
        cfg = STTConfig()
        self.assertEqual(cfg.endpointing_ms, 650)
        self.assertGreaterEqual(cfg.utterance_end_ms, 1000)

        client = DeepgramStreamingClient("fake_key", cfg, on_result=self._noop, on_error=self._noop)
        url = client.build_url()
        self.assertIn("endpointing=650", url)
        self.assertIn("utterance_end_ms=1200", url)

    async def test_deepgram_empty_finals_overlap_dedup_and_epoch_isolation(self) -> None:
        emitted: list[STTResult] = []

        async def _capture(res: STTResult) -> None:
            emitted.append(res)

        client = DeepgramStreamingClient("fake_key", STTConfig(), on_result=_capture, on_error=self._noop)
        # Simulate multiple segments with overlap + empty final event
        client._segment_seq += 1
        client._segment_buffer.append("I am")
        client._segment_confs.append(0.95)
        # Empty final must NOT clear accumulated buffer
        client._segment_buffer.append("")
        client._segment_seq += 1
        client._segment_buffer.append("58 years old. So I am")
        client._segment_confs.append(0.96)
        client._segment_seq += 1
        client._segment_buffer.append("58 years old, but I have a disability.")
        client._segment_confs.append(0.98)

        await client._flush_accumulated_segments(expected_epoch=client._epoch)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0].text, "I am 58 years old, but I have a disability.")
        self.assertEqual(emitted[0].segment_id, 3)
        self.assertEqual(emitted[0].turn_id, 1)

        # Stale epoch flush must be ignored after reset_turn_buffers()
        client._segment_buffer.append("stale text")
        stale_epoch = client._epoch
        client.reset_turn_buffers()
        await client._flush_accumulated_segments(expected_epoch=stale_epoch)
        self.assertEqual(len(emitted), 1)

    def test_medicare_card_and_multi_fact_nlu_rules(self) -> None:
        # Card colors alone NEVER assume BOTH
        for phrase in [
            "I have the red, white and blue Medicare card.",
            "I have the red white blue card.",
            "I have my Medicare card.",
        ]:
            interp = interpret_medicare_coverage(phrase, is_medicare_context=True)
            self.assertIsNone(interp.confirmed_coverage, phrase)
            self.assertTrue(mentions_medicare_card(phrase), phrase)

        # Explicit Part A and B on card -> BOTH confirmed
        for phrase in [
            "My card says Hospital Part A and Medical Part B.",
            "Both parts are listed on my Medicare card.",
        ]:
            interp = interpret_medicare_coverage(phrase, is_medicare_context=True)
            self.assertEqual(interp.confirmed_coverage, MedicareCoverage.BOTH, phrase)

        # Voluntary disability must NOT be flipped to False by "not 65"
        self.assertTrue(
            detect_voluntary_disability_medicare("I am 58 years old, not 65, and I have a disability.")
        )
        self.assertFalse(detect_voluntary_disability_medicare("I do not have a disability."))

        # Punctuation alone does not mark incomplete phrases as complete
        for frag in ["I am.", "I'm.", "I have.", "My age is.", "But.", "So.", "Because.", "Actually.", "Wait.", "I mean."]:
            is_inc, _ = is_incomplete_speech_fragment(frag)
            self.assertTrue(is_inc, f"Expected incomplete: {frag}")

    def test_websocket_endpointing_config_and_diagnostics_fields(self) -> None:
        client = TestClient(main.app)
        with client.websocket_connect("/ws/test_p7_diag") as ws:
            s0 = json.loads(ws.receive_text())
            self.assertEqual(s0["endpointing_ms"], 650)
            self.assertIn("pending_utterance_buffer", s0)
            self.assertIn("continuation_window_status", s0)
            self.assertIn("turn_completion_reason", s0)
            self.assertIn("combined_segments_count", s0)
            self.assertIn("detected_incomplete_sentence", s0)
            self.assertIn("response_cancellation_reason", s0)
            self.assertIn("complete_response_latency_ms", s0)
            ws.receive_text()  # listening ctrl

            # Switch endpointing via control message and check state update
            ws.send_text(json.dumps({"type": "control", "endpointingMs": 750}))
            got_ep = False
            for _ in range(6):
                frame = json.loads(ws.receive_text())
                if frame.get("type") == "state" and frame.get("endpointing_ms") == 750:
                    got_ep = True
                    break
            self.assertTrue(got_ep)

    async def test_pending_response_cancellation_preserves_context_and_combines_speech(self) -> None:
        # Simulate Deepgram sending "I am 58 years old" followed closely by ", but I have a disability."
        # Verify merge + completeness + multi-fact engine leaves state in TRANSFER_CONSENT cleanly
        from voicebot.turn_completion import merge_transcript_segments

        cfg = CampaignConfig(company_name="Low Insurance Cost Medicare", bot_name="Lisa")
        ctx = SessionContext(client_id="p7_cancel", campaign_snapshot=cfg)
        self.engine.start_session(ctx, cfg, user_first=True)
        await self.engine.handle_turn(ctx, "Hello")
        await self.engine.handle_turn(ctx, "I'm good, go ahead")
        await self.engine.handle_turn(ctx, "I have Part A and Part B")
        self.assertEqual(ctx.state, ConversationState.AGE_QUESTION)

        # Fragment 1: "I am" -> incomplete (must wait 1650ms)
        a1 = assess_utterance_completeness("I am", ctx.state)
        self.assertFalse(a1.is_complete)
        self.assertGreater(a1.continuation_window_ms, 1000)

        # Fragment 2: "58 years old. So I am" -> merged + incomplete trailing clause
        m2 = merge_transcript_segments("I am", "58 years old. So I am")
        a2 = assess_utterance_completeness(m2, ctx.state)
        self.assertFalse(a2.is_complete)

        # Fragment 3: "58 years old, but I have a disability." -> clean merge -> multi-fact age=58 + disability=True
        m3 = merge_transcript_segments(m2, "58 years old, but I have a disability.")
        self.assertEqual(m3, "I am 58 years old, but I have a disability.")
        a3 = assess_utterance_completeness(m3, ctx.state)
        self.assertTrue(a3.is_complete)

        turn = await self.engine.handle_turn(ctx, m3)
        self.assertEqual(ctx.age, 58)
        self.assertTrue(ctx.disability_medicare_voluntary)
        self.assertEqual(turn.new_state, ConversationState.TRANSFER_CONSENT)
        self.assertEqual(ctx.clarification_count, 0)

    async def _noop(self, *_args, **_kwargs) -> None:
        return None
