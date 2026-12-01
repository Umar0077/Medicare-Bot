"""Core data models, enums, and per-session state for Alex."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional
import time
import uuid


class ConversationState(str, Enum):
    """Explicit deterministic conversation states."""

    SESSION_INITIALIZED = "SESSION_INITIALIZED"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    GREETING = "GREETING"
    WAITING_GREETING_RESPONSE = "WAITING_GREETING_RESPONSE"
    MEDICARE_QUESTION = "MEDICARE_QUESTION"
    MEDICARE_CLARIFICATION = "MEDICARE_CLARIFICATION"
    AGE_QUESTION = "AGE_QUESTION"
    AGE_CLARIFICATION = "AGE_CLARIFICATION"
    CONDITIONAL_CLARIFICATION = "CONDITIONAL_CLARIFICATION"
    SCREENING_CHECK = "SCREENING_CHECK"
    TRANSFER_CONSENT = "TRANSFER_CONSENT"
    TRANSFER_READY = "TRANSFER_READY"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    NOT_INTERESTED = "NOT_INTERESTED"
    DO_NOT_CALL = "DO_NOT_CALL"
    CALL_COMPLETED = "CALL_COMPLETED"
    ERROR_RECOVERY = "ERROR_RECOVERY"


class MedicareCoverage(str, Enum):
    """Explicit Medicare coverage classification."""

    PART_A = "PART_A"
    PART_B = "PART_B"
    BOTH = "BOTH"
    NONE = "NONE"
    UNKNOWN = "UNKNOWN"


class CustomerIntent(str, Enum):
    """Global customer intents recognized across all states."""

    CONFIRMED_ANSWER = "CONFIRMED_ANSWER"
    NEGATIVE_ANSWER = "NEGATIVE_ANSWER"
    UNCERTAIN_ANSWER = "UNCERTAIN_ANSWER"
    REPEAT_REQUEST = "REPEAT_REQUEST"
    CANNOT_HEAR = "CANNOT_HEAR"
    AUDIO_TOO_QUIET = "AUDIO_TOO_QUIET"
    SPEAK_SLOWER = "SPEAK_SLOWER"
    SPEAK_CLEARER = "SPEAK_CLEARER"
    CONNECTION_CONFUSION = "CONNECTION_CONFUSION"
    UNRECOGNIZED_AUDIO = "UNRECOGNIZED_AUDIO"
    IDENTITY_QUESTION = "IDENTITY_QUESTION"
    PURPOSE_QUESTION = "PURPOSE_QUESTION"
    INTERRUPTION = "INTERRUPTION"
    CORRECTION = "CORRECTION"
    HOLD_REQUEST = "HOLD_REQUEST"
    HUMAN_AGENT_REQUEST = "HUMAN_AGENT_REQUEST"
    NOT_INTERESTED = "NOT_INTERESTED"
    DO_NOT_CALL = "DO_NOT_CALL"
    END_CONVERSATION = "END_CONVERSATION"
    UNKNOWN = "UNKNOWN"


class TurnPhase(str, Enum):
    """Strict turn-taking lifecycle phases."""

    WAITING_FOR_USER = "WAITING_FOR_USER"
    USER_SPEAKING = "USER_SPEAKING"
    FINALIZING_TRANSCRIPT = "FINALIZING_TRANSCRIPT"
    PROCESSING = "PROCESSING"
    GENERATING_RESPONSE = "GENERATING_RESPONSE"
    BOT_SPEAKING = "BOT_SPEAKING"


class FinalOutcome(str, Enum):
    """Terminal session outcomes."""

    TRANSFER_READY = "TRANSFER_READY"
    NOT_INTERESTED = "NOT_INTERESTED"
    DO_NOT_CALL = "DO_NOT_CALL"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    SCREENING_NO_MATCH = "SCREENING_NO_MATCH"
    NO_RESPONSE = "NO_RESPONSE"
    CUSTOMER_DISCONNECTED = "CUSTOMER_DISCONNECTED"
    TECHNICAL_ERROR = "TECHNICAL_ERROR"


class ScreeningOutcome(str, Enum):
    """Internal campaign screening evaluation result."""

    QUALIFIED_FOR_CONSENT = "QUALIFIED_FOR_CONSENT"
    MANUAL_REVIEW = "MANUAL_REVIEW"
    SCREENING_NO_MATCH = "SCREENING_NO_MATCH"
    DISABLED = "DISABLED"


@dataclass
class ScreeningEvaluation:
    """Result returned by the campaign screening engine."""

    outcome: ScreeningOutcome
    reason: str
    rule_matched: str = ""
    requires_conditional_clarification: bool = False
    clarification_topic: Optional[str] = None
    disclaimer: str = (
        "Internal campaign screening only; does not determine official "
        "Medicare or insurance plan eligibility."
    )


@dataclass
class TurnResult:
    """Output of processing a single customer turn."""

    response_text: str
    new_state: ConversationState
    detected_intent: CustomerIntent
    signal: Optional[str] = None  # "[TRANSFER]" or "[DROP]" (never spoken aloud)
    final_outcome: Optional[FinalOutcome] = None
    dnc_suppressed: bool = False
    screening_outcome: Optional[str] = None
    used_llm: bool = False
    llm_latency_ms: float = 0.0
    response_mode: str = "contextual_local"
    raw_transcript: str = ""
    interpreted_candidate: str = ""
    contextual_correction_applied: bool = False
    confirmation_required: bool = False
    clarification_reason: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class SessionContext:
    """Independent per-session conversation state."""

    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    client_id: str = "unknown"
    created_at: float = field(default_factory=time.time)
    last_activity_at: float = field(default_factory=time.time)

    state: ConversationState = ConversationState.SESSION_INITIALIZED
    previous_question_state: Optional[ConversationState] = None

    # Collected screening attributes (no SSN, no Medicare ID, no raw financials)
    introduction_delivered: bool = False
    purpose_disclosed: bool = False
    permission_to_continue: bool = False
    greeting_confirmed: bool = False
    purpose_confirmed: bool = False
    unwell_reschedule_offered: bool = False
    coverage: MedicareCoverage = MedicareCoverage.UNKNOWN
    pending_coverage_confirmation: Optional[MedicareCoverage] = None
    has_medicare_card: Optional[bool] = None
    age: Optional[int] = None
    age_is_future: bool = False
    age_ambiguous: bool = False
    age_declined: bool = False
    disability_medicare_voluntary: Optional[bool] = None
    low_income_voluntary: Optional[bool] = None
    conditional_topic_asked: Optional[str] = None
    last_question_id: str = ""
    clarification_reason: str = ""
    technical_retry_count: int = 0
    acknowledgment_index: int = 0
    last_acknowledgment: str = ""
    repeat_count_in_stage: int = 0

    # Consent & screening
    screening_evaluation: Optional[ScreeningEvaluation] = None
    transfer_consent: Optional[bool] = None
    dnc_suppressed: bool = False
    final_outcome: Optional[FinalOutcome] = None

    # Clarification, silence & error counters
    clarification_count: int = 0
    silence_count: int = 0
    error_count: int = 0
    on_hold: bool = False

    # Voice & audio state
    voice_profile_id: str = "default_synthetic"
    generation_id: int = 0
    turn_id: int = 0
    turn_phase: TurnPhase = TurnPhase.WAITING_FOR_USER
    last_bot_utterance: str = ""

    # Conversation history (sanitized)
    history: list[dict[str, str]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)

    # Snapshot of campaign config at session start
    campaign_snapshot: Any = None

    def touch(self) -> None:
        self.last_activity_at = time.time()

    def next_generation(self) -> int:
        self.generation_id += 1
        return self.generation_id

    def next_turn(self) -> int:
        self.turn_id += 1
        return self.turn_id

    def record_event(self, event_type: str, detail: str = "") -> None:
        self.events.append(
            {
                "ts": round(time.time(), 3),
                "type": event_type,
                "state": self.state.value,
                "detail": detail,
            }
        )
