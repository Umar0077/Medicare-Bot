"""Adaptive turn-completion, incomplete-speech detection, and segment overlap merging."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ConversationState, CustomerIntent
from .nlu import (
    detect_global_intent,
    detect_voluntary_disability_medicare,
    detect_voluntary_low_income,
    interpret_medicare_coverage,
    is_simple_greeting,
    is_unwell_response,
    mentions_medicare_card,
    parse_age,
)

# Opening phrases that almost always precede the actual answer or continuation.
_INCOMPLETE_OPENING_PATTERNS = [
    re.compile(r"^\s*(i|we|he|she|they|i\s+am|i'?m|i\s+have|i'?ve|i\s+had|i\s+do|i\s+don'?t|i\s+think|i\s+want|i\s+need|i\s+would)\s*[,.\-?!]*$", re.I),
    re.compile(r"^\s*(my\s+age\s+is|my\s+card\s+(says|has|shows|is)|my\s+medicare(\s+is|\s+has)?|it\s+(says|has|is)|the\s+card\s+(says|has|is))\s*[,.\-?!]*$", re.I),
    re.compile(r"^\s*(but|so|because|actually|wait|i\s+mean|i\s+meant|well|and|or|um+|uh+|hmm+|let\s+me|hold\s+on|you\s+know)\s*[,.\-?!]*$", re.I),
    re.compile(r"^\s*(actually|well|so|but|wait|i\s+mean|i\s+meant)[,\s]+(i\s+am|i'?m|i\s+have|i'?ve|i\s+mean|i\s+meant|my\s+age\s+is|it'?s|the)\s*[,.\-?!]*$", re.I),
]

# Trailing clause patterns indicating the caller was cut off mid-thought, even if punctuated with '.'.
_TRAILING_INCOMPLETE_CLAUSE_PATTERNS = [
    re.compile(r"\b(so|but|and|because|actually|wait|i\s+mean|i\s+meant)\s+(i\s+am|i'?m|i\s+have|i'?ve|i\s+meant|my\s+age\s+is|my|the|a|an)\s*$", re.I),
    re.compile(r"\b(i\s+am|i'?m|i\s+have|i'?ve|i\s+meant|my\s+age\s+is|with\s+a|have\s+a|have\s+an|got\s+a)\s*$", re.I),
    # Truncated partial word like "have a dis" or "with a disab"
    re.compile(r"\b(?:a|an|the|my|with|on|have|am)\s+(dis|disab|med|medic|hosp|insur|opt|agent)\s*$", re.I),
]

_TRAILING_CONTINUATION_WORDS = {
    "and", "but", "or", "so", "because", "since", "although", "though", "if",
    "when", "while", "that", "which", "who", "with", "for", "from", "to",
    "of", "in", "on", "at", "about", "through", "due", "am", "is", "are",
    "was", "were", "have", "has", "had", "a", "an", "the", "my", "your",
    "our", "this", "these", "those", "not", "very", "pretty", "currently",
    "turning", "almost", "nearly", "maybe", "either", "neither",
}

_SHORT_COMPLETE_WORDS = {
    "hello", "hi", "hey", "yes", "yeah", "yep", "yup", "sure", "okay", "ok",
    "no", "nope", "nah", "neither", "none", "both", "good", "great", "fine",
    "well", "correct", "right", "please", "stop", "goodbye", "bye",
}


@dataclass(frozen=True)
class CompletenessAssessment:
    """Result of evaluating whether accumulated speech is a complete conversational turn."""

    is_complete: bool
    is_incomplete: bool
    is_immediate_stop: bool
    reason: str
    continuation_window_ms: int


def _normalize_word_token(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


def merge_transcript_segments(existing: str, new_segment: str) -> str:
    """Combine finalized/interim STT segments while deduplicating overlaps and restarts.

    Handles:
    - Exact duplicate segments ("Part A" + "Part A")
    - Suffix-prefix word overlaps ("I am 58" + "58 years old" -> "I am 58 years old")
    - Super-string replacement ("58 years old" + "58 years old, but I have a disability")
    - Restarted incomplete tail clauses ("58 years old. So I am" + "58 years old, but I have a disability"
      -> "58 years old, but I have a disability")
    """
    prev = re.sub(r"\s+", " ", (existing or "").strip())
    nxt = re.sub(r"\s+", " ", (new_segment or "").strip())
    if not prev:
        return nxt
    if not nxt:
        return prev

    prev_words = prev.split()
    nxt_words = nxt.split()
    prev_norm = [_normalize_word_token(w) for w in prev_words]
    nxt_norm = [_normalize_word_token(w) for w in nxt_words]

    prev_norm_clean = [w for w in prev_norm if w]
    nxt_norm_clean = [w for w in nxt_norm if w]
    if not prev_norm_clean:
        return nxt
    if not nxt_norm_clean:
        return prev

    # 1. If previous text is an exact prefix of new text, return new text
    if len(prev_norm_clean) <= len(nxt_norm_clean) and nxt_norm_clean[: len(prev_norm_clean)] == prev_norm_clean:
        return nxt

    # 2. If new text is already contained verbatim at the end of previous text, keep previous
    if len(nxt_norm_clean) <= len(prev_norm_clean) and prev_norm_clean[-len(nxt_norm_clean) :] == nxt_norm_clean:
        return prev

    # 3. Check if previous ends with an aborted/restarted clause like "... 58 years old. So I am"
    # and the new segment starts by repeating an anchor phrase from earlier in previous ("58 years old, ...")
    if len(nxt_norm_clean) >= 2:
        anchor_len = min(3, len(nxt_norm_clean))
        for k in range(anchor_len, 1, -1):
            anchor = nxt_norm_clean[:k]
            for idx in range(0, len(prev_norm_clean) - k + 1):
                if prev_norm_clean[idx : idx + k] == anchor:
                    # Only replace from `idx` if the trailing portion after `idx` looks like a
                    # short restarted/incomplete fragment (<= 6 words after the anchor)
                    tail_after_anchor = len(prev_norm_clean) - (idx + k)
                    if tail_after_anchor <= 6:
                        # Map cleaned index `idx` back to original `prev_words` position
                        orig_idx = _map_clean_index(prev_words, idx)
                        prefix_kept = " ".join(prev_words[:orig_idx]).strip()
                        return f"{prefix_kept} {nxt}".strip() if prefix_kept else nxt

    # 4. Longest suffix-of-prev == prefix-of-next word overlap
    max_ov = min(len(prev_norm_clean), len(nxt_norm_clean), 10)
    for ov in range(max_ov, 0, -1):
        if prev_norm_clean[-ov:] == nxt_norm_clean[:ov]:
            orig_cut = _map_clean_index(nxt_words, ov)
            remainder = " ".join(nxt_words[orig_cut:]).strip()
            if not remainder:
                return prev
            if remainder[0] in {",", ".", "!", "?"}:
                return f"{prev}{remainder}"
            return f"{prev} {remainder}"

    # 5. Normal concatenation — strip dangling comma/ellipsis spacing nicely
    if nxt[0] in {",", ";", "."}:
        return f"{prev}{nxt}"
    return f"{prev} {nxt}"


def _map_clean_index(words: list[str], clean_idx: int) -> int:
    seen = 0
    for i, w in enumerate(words):
        if _normalize_word_token(w):
            if seen == clean_idx:
                return i
            seen += 1
    return len(words)


def is_immediate_stop_or_optout(text: str) -> bool:
    """Return True for explicit stop, hang-up, refusal, or Do-Not-Call requests."""
    intent = detect_global_intent((text or "").strip())
    return intent in {
        CustomerIntent.DO_NOT_CALL,
        CustomerIntent.END_CONVERSATION,
        CustomerIntent.NOT_INTERESTED,
    }


def is_incomplete_speech_fragment(text: str) -> tuple[bool, str]:
    """Detect whether text looks syntactically incomplete or cut off mid-thought.

    Intentionally does NOT treat Deepgram's automatic period `.` as guaranteed
    sentence completion because Deepgram adds `.` on short pauses.
    """
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return True, "empty"

    if is_immediate_stop_or_optout(raw):
        return False, "immediate_stop"

    if raw.endswith(","):
        return True, "trailing_comma"

    # Strip trailing punctuation added by ASR auto-punctuation before inspecting tails
    stripped = re.sub(r"[.,!?;:\-]+$", "", raw).strip()
    if not stripped:
        return True, "punctuation_only"

    for pat in _INCOMPLETE_OPENING_PATTERNS:
        if pat.match(stripped):
            return True, "incomplete_opening_phrase"

    for pat in _TRAILING_INCOMPLETE_CLAUSE_PATTERNS:
        if pat.search(stripped):
            return True, "incomplete_trailing_clause"

    words = [w for w in (_normalize_word_token(t) for t in stripped.split()) if w]
    if not words:
        return True, "empty_tokens"

    last_word = words[-1]
    if len(words) == 1 and last_word in _SHORT_COMPLETE_WORDS:
        return False, "complete_short_answer"
    prev_word = words[-2] if len(words) >= 2 else ""
    if last_word == "a" and prev_word in {"part", "parts", "park"}:
        return False, "syntactically_complete"
    if last_word in _TRAILING_CONTINUATION_WORDS:
        return True, f"trailing_connector:{last_word}"

    return False, "syntactically_complete"


def assess_utterance_completeness(
    text: str,
    conv_state: ConversationState,
    has_active_interim: bool = False,
    speech_active: bool = False,
    disability_already_known: bool = False,
) -> CompletenessAssessment:
    """Decide whether to finalize immediately or hold in a bounded continuation window."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return CompletenessAssessment(
            is_complete=False,
            is_incomplete=True,
            is_immediate_stop=False,
            reason="empty",
            continuation_window_ms=900,
        )

    # 1. Explicit stop / opt-out / DNC always wins immediately (0 ms delay)
    if is_immediate_stop_or_optout(cleaned):
        return CompletenessAssessment(
            is_complete=True,
            is_incomplete=False,
            is_immediate_stop=True,
            reason="immediate_stop_or_optout",
            continuation_window_ms=0,
        )

    # 2. Check syntactic / mid-clause incompleteness (independent of ASR punctuation)
    incomplete, inc_reason = is_incomplete_speech_fragment(cleaned)
    if incomplete:
        window = 1650 if inc_reason in {"incomplete_opening_phrase", "incomplete_trailing_clause"} else 1450
        return CompletenessAssessment(
            is_complete=False,
            is_incomplete=True,
            is_immediate_stop=False,
            reason=inc_reason,
            continuation_window_ms=window,
        )

    # 3. If Deepgram still has live speech/interim tokens being spoken, allow brief settle window
    if speech_active or has_active_interim:
        return CompletenessAssessment(
            is_complete=False,
            is_incomplete=False,
            is_immediate_stop=False,
            reason="active_speech_continuing",
            continuation_window_ms=700,
        )

    low = re.sub(r"[.,!?]+$", "", cleaned.lower()).strip()
    words = low.split()

    # 4. Context-aware adaptive check in AGE stage:
    # If caller mentions an age < 65 without yet mentioning disability/low-income,
    # e.g. "I am 58 years old" right before ", but I have a disability", allow a short
    # bounded continuation grace window (~800ms) while keeping 65+ instant (0ms).
    if conv_state in {ConversationState.AGE_QUESTION, ConversationState.AGE_CLARIFICATION}:
        age_res = parse_age(cleaned)
        if (
            age_res.age is not None
            and not age_res.is_ambiguous
            and age_res.age < 65
            and not disability_already_known
            and detect_voluntary_disability_medicare(cleaned) is None
            and detect_voluntary_low_income(cleaned) is None
        ):
            return CompletenessAssessment(
                is_complete=False,
                is_incomplete=False,
                is_immediate_stop=False,
                reason="under_65_continuation_grace",
                continuation_window_ms=800,
            )
        if age_res.age is not None and not age_res.is_ambiguous:
            # Slow speaker saying a bare spoken tens word like "I am seventy" may follow with "four"
            if re.search(r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\s*$", low):
                return CompletenessAssessment(
                    is_complete=False,
                    is_incomplete=False,
                    is_immediate_stop=False,
                    reason="spoken_tens_continuation_grace",
                    continuation_window_ms=700,
                )
            return CompletenessAssessment(
                is_complete=True,
                is_incomplete=False,
                is_immediate_stop=False,
                reason="complete_age_answer",
                continuation_window_ms=0,
            )

    # 5. Fast completion for clear short answers matching current context
    intent = detect_global_intent(cleaned)
    if len(words) <= 4 and (words[0] in _SHORT_COMPLETE_WORDS or is_simple_greeting(cleaned)):
        return CompletenessAssessment(
            is_complete=True,
            is_incomplete=False,
            is_immediate_stop=False,
            reason="complete_short_answer",
            continuation_window_ms=0,
        )

    if conv_state in {ConversationState.MEDICARE_QUESTION, ConversationState.MEDICARE_CLARIFICATION}:
        cov = interpret_medicare_coverage(cleaned, is_medicare_context=True)
        if cov.confirmed_coverage is not None or mentions_medicare_card(cleaned) is not None:
            return CompletenessAssessment(
                is_complete=True,
                is_incomplete=False,
                is_immediate_stop=False,
                reason="complete_medicare_answer",
                continuation_window_ms=0,
            )

    if conv_state in {
        ConversationState.WAITING_FOR_USER,
        ConversationState.WAITING_GREETING_RESPONSE,
        ConversationState.TRANSFER_CONSENT,
        ConversationState.CONDITIONAL_CLARIFICATION,
    }:
        if (
            intent in {
                CustomerIntent.CONFIRMED_ANSWER,
                CustomerIntent.NEGATIVE_ANSWER,
                CustomerIntent.IDENTITY_QUESTION,
                CustomerIntent.PURPOSE_QUESTION,
                CustomerIntent.HUMAN_AGENT_REQUEST,
            }
            or is_unwell_response(cleaned)
        ):
            return CompletenessAssessment(
                is_complete=True,
                is_incomplete=False,
                is_immediate_stop=False,
                reason="complete_contextual_answer",
                continuation_window_ms=0,
            )

    # 6. Complete multi-word / multi-clause utterance
    return CompletenessAssessment(
        is_complete=True,
        is_incomplete=False,
        is_immediate_stop=False,
        reason="complete_utterance",
        continuation_window_ms=0,
    )
