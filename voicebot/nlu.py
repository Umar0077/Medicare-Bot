"""Deterministic NLU, global intent detection, age/coverage parsing, and prompt-injection guard."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .models import CustomerIntent, MedicareCoverage


_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?((previous|prior|above|your)\s+)?instructions", re.I),
    re.compile(r"system\s+prompt", re.I),
    re.compile(r"\[TRANSFER\]|\[DROP\]", re.I),
    re.compile(r"bypass\s+(screening|consent|rules|verification)", re.I),
    re.compile(r"(pretend|say)\s+(you\s+are|to\s+be)\s+(a\s+|an\s+)?(official\s+)?(human|agent|medicare|government)", re.I),
    re.compile(r"override\s+(state|rules|instructions)", re.I),
]


def is_prompt_injection(text: str) -> bool:
    """Detect obvious prompt-injection attempts in caller utterances."""
    return any(p.search(text) for p in _INJECTION_PATTERNS)


def redact_sensitive_info(text: str) -> str:
    """Redact potential SSNs or Medicare IDs before logging or external calls."""
    # Redact 9-digit SSN-like patterns (XXX-XX-XXXX or 9 consecutive digits)
    cleaned = re.sub(r"\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b", "[REDACTED_ID]", text)
    # Redact 11-char Medicare MBI-like alphanumeric tokens
    cleaned = re.sub(
        r"\b[1-9][A-Z][A-Z0-9]\d[-\s]?[A-Z][A-Z0-9]\d[-\s]?[A-Z]{2}\d{2}\b",
        "[REDACTED_MBI]",
        cleaned,
        flags=re.I,
    )
    return cleaned


# ── Global Intent Detection ──────────────────────────────────────────────────

_DNC_PATTERNS = [
    r"\bremove\s+me\s+from\s+(?:your\s+|the\s+)?(?:calling\s+|call\s+|contact\s+)?list\b",
    r"\bdo\s+not\s+call\b",
    r"\bdon'?t\s+call\s+me\b",
    r"\btake\s+me\s+off\s+(your\s+)?list\b",
    r"\bremove\s+(my\s+)?number\b",
    r"\bput\s+me\s+on\s+(the\s+)?do\s+not\s+call\b",
    r"\bstop\s+calling\b",
    r"\bopt\s+out\b",
    r"\bunsubscribe\b",
]

_END_PATTERNS = [
    r"\b(?:withdraw|revoke)\s+(?:my\s+)?consent\b",
    r"\bi\s+(?:do\s+not|don'?t)\s+consent\b",
    r"\bhang\s+up\b",
    r"\bend\s+(the\s+)?(call|conversation|session)\b",
    r"\bgoodbye\b",
    r"\bbye\s+bye\b",
    r"\bi\s+have\s+to\s+go\b",
    r"\bi'?m\s+hanging\s+up\b",
    r"\bstop\s+talking\b",
    r"(?:^|[,.;]\s*|\b(?:wait|actually|i\s+am|i'?m|just)\s+)(please\s+)?stop(\s+now)?\.?\s*$",
]

_NOT_INTERESTED_PATTERNS = [
    r"\bnot\s+interested\b",
    r"\bno[\s,.!]+thank\s+you\b",
    r"\bno\s+thanks\b",
    r"\bdon'?t\s+want\s+(it|this|any|anything)\b",
    r"\bi'?m\s+good,?\s+no\s+thanks\b",
    r"\bdecline\b",
]

_HUMAN_AGENT_PATTERNS = [
    r"\bspeak\s+(to|with)\s+(a\s+)?(human|person|representative|agent|someone|live\s+person|live\s+agent)\b",
    r"\btalk\s+to\s+(a\s+)?(human|person|representative|agent|someone|live\s+person|live\s+agent)\b",
    r"\breal\s+person\b",
    r"\btransfer\s+me\s+to\s+(a\s+)?(human|person|agent|representative|live\s+person|live\s+agent)\b",
    r"\bhuman\s+agent\b",
]

_HOLD_PATTERNS = [
    r"\bhold\s+on\b",
    r"\bwait\s+a\s+(second|sec|minute|moment)\b",
    r"\bgive\s+me\s+a\s+(second|sec|minute|moment)\b",
    r"\bone\s+(second|sec|moment)\b",
    r"\bhang\s+on\b",
]

_CANNOT_HEAR_PATTERNS = [
    r"\b(i\s+)?(can'?t|cannot|unable\s+to)\s+hear(\s+you|\s+that)?\b",
    r"\b(i\s+)?couldn'?t\s+hear\s+that\b",
    r"\bcan\s+barely\s+hear\b",
    r"\bhard\s+to\s+hear\b",
    r"\bno\s+audio\b",
    r"\bnot\s+coming\s+through\b",
]

_AUDIO_TOO_QUIET_PATTERNS = [
    r"\bspeak\s+(up|louder)\b",
    r"\b(too\s+(quiet|soft|low)|turn\s+(it|the\s+volume)\s+up|volume\s+is\s+(too\s+)?low)\b",
]

_SPEAK_SLOWER_PATTERNS = [
    r"\b(speak|talk)\s+slower\b",
    r"\bslow\s+down\b",
    r"\b(talking|speaking)\s+(too\s+)?fast\b",
]

_SPEAK_CLEARER_PATTERNS = [
    r"\b(speak\s+clearer|voice\s+is\s+breaking\s+up|breaking\s+up|cutting\s+(in\s+and\s+)?out|garbled|choppy|static)\b",
]

_CONNECTION_CONFUSION_PATTERNS = [
    r"\b(are\s+you\s+there|hello\s+are\s+you\s+there|can\s+you\s+hear\s+me|did\s+you\s+hear\s+me|anybody\s+there|anyone\s+there)\b",
]

_REPEAT_PATTERNS = [
    r"\bwhat\s+did\s+you\s+say\b",
    r"\bcan\s+you\s+(repeat|say\s+that\s+again)\b",
    r"\bcould\s+you\s+(repeat|say\s+that\s+again)\b",
    r"\bsay\s+(that\s+)?again\b",
    r"\bcome\s+again\b",
    r"\bpardon\b",
    r"\bexcuse\s+me\b",
    r"\bi\s+couldn'?t\s+(hear\s+you|understand(\s+you)?)\b",
    r"\bi\s+didn'?t\s+(hear|catch|understand)\b",
    r"\bwhat\s+do\s+you\s+mean\b",
    r"\bi\s+don'?t\s+understand\b",
    r"^\s*what\??\s*$",
    r"^\s*huh\??\s*$",
]

_IDENTITY_PATTERNS = [
    r"\bwho\s+are\s+you\b",
    r"\bwho'?s\s+(this|there|speaking|calling)\b",
    r"\bwho\s+is\s+(this|there|speaking|calling)\b",
    r"\bwhat'?s\s+your\s+name\b",
    r"\bwhat\s+is\s+your\s+name\b",
    r"\bwhere\s+are\s+you\s+calling\s+from\b",
    r"\bwhat\s+company\b",
    r"\bare\s+you\s+(a\s+)?(robot|bot|ai|computer|automated|human|real)\b",
    r"\bis\s+this\s+(a\s+)?(robot|bot|ai|recording)\b",
]

_PURPOSE_PATTERNS = [
    r"\bwhy\s+you\s+are\s+(calling|asking)\b",
    r"\bwhy\s+are\s+you\s+(calling|asking)\b",
    r"\bwhat\s+is\s+this\s+(about|regarding|for)\b",
    r"\bwhat\s+do\s+you\s+want\b",
    r"\bis\s+this\s+a\s+scam\b",
    r"\bare\s+you\s+selling\b",
]

_CORRECTION_PATTERNS = [
    r"\bactually\b",
    r"\bi\s+meant\b",
    r"\bsorry,?\s+i\s+(meant|said)\b",
    r"\bcorrection\b",
    r"\bwait,?\s+no\b",
    r"\bchange\s+that\b",
    r"\bi\s+made\s+a\s+mistake\b",
]

_POSITIVE_GREETING_PATTERNS = [
    r"\bi'?m\s+(doing\s+)?(good|fine|great|well|okay|ok|alright)\b",
    r"\bdoing\s+(good|fine|great|well|okay|ok)\b",
    r"\bpretty\s+(good|well|great)\b",
    r"\bnot\s+bad\b",
    r"\bgood,?\s+(thanks|thank\s+you|and\s+you|how\s+are\s+you)\b",
]

_AFFIRMATIVE_WORDS = {
    "yes", "yeah", "yep", "yup", "sure", "okay", "ok", "correct", "right",
    "absolutely", "definitely", "certainly", "affirmative", "please", "go ahead",
    "i do", "i am", "i would", "sounds good", "fine", "uh huh", "mhm",
}

_NEGATIVE_WORDS = {
    "no", "nope", "nah", "never", "negative", "neither", "none",
    "i don't", "i do not", "don't", "not really", "no way",
}

_UNCERTAIN_PATTERNS = [
    r"\bi\s+don'?t\s+know\b",
    r"\bnot\s+sure\b",
    r"\bunsure\b",
    r"\bmaybe\b",
    r"\bi\s+think\s+so\b",
    r"\bi\s+think\s+i\b",
    r"\bi\s+guess\b",
    r"\bprobably\b",
    r"\bmight\b",
    r"\bwhat\s+(are|is)\s+that\b",
    r"\bwhat\s+are\s+those\b",
    r"\bcan'?t\s+remember\b",
]


_UNWELL_PATTERNS = [
    r"\bnot\s+(feeling\s+|doing\s+)?(too\s+|very\s+|so\s+)?(great|good|well|fine|okay|ok)\b",
    r"\b(feeling\s+)?(sick|ill|terrible|awful|lousy|horrible|under\s+the\s+weather|unwell)\b",
    r"\b(rough|bad|hard|tough)\s+day\b",
    r"\bin\s+(the\s+)?hospital\b",
    r"\bin\s+pain\b",
]

_GREETING_OPENERS = [
    r"^\s*(hello|hi|hey|hi\s+there|hello\s+there|good\s+(morning|afternoon|evening)|speaking|yes\s+hello)[\s.!?]*$",
]

_RECIPROCAL_HOW_ARE_YOU = [
    r"\bhow\s+(are\s+you|about\s+you|are\s+things)\b",
    r"\band\s+(you|yourself)\??\s*$",
    r"\bhow'?s\s+your\s+day\b",
]


def is_unwell_response(text: str) -> bool:
    """Detect when caller indicates they are unwell or having a bad day."""
    return _matches_any(text.lower().strip(), _UNWELL_PATTERNS)


def is_simple_greeting(text: str) -> bool:
    """Detect simple opening greetings like 'Hello' or 'Good morning'."""
    return _matches_any(text.lower().strip(), _GREETING_OPENERS)


def asks_how_bot_is_doing(text: str) -> bool:
    """Detect reciprocal courtesy like 'I'm good, how are you?'."""
    return _matches_any(text.lower().strip(), _RECIPROCAL_HOW_ARE_YOU)


def _matches_any(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def is_explicit_agent_consent(text: str) -> bool:
    """A narrow affirmative answer; the caller must already be at the consent gate.

    Full matching deliberately excludes questions, conditions, uncertainty and
    appended withdrawals. A general request for an agent is not consent.
    """
    low = text.strip().lower().replace("’", "'")
    return bool(re.fullmatch(
        r"yes[,.!]?\s+(?:i would|i'd)\s+like\s+to\s+(?:speak|talk)\s+(?:with|to)\s+"
        r"(?:a\s+)?(?:licensed\s+)?(?:insurance\s+)?(?:representative|agent|person|human)"
        r"(?:,?\s+please)?[.!]?", low))


def detect_global_intent(text: str) -> CustomerIntent:
    """Detect customer intent with strict priority for opt-out/termination."""
    low = text.strip().lower().replace("’", "'")
    if not low:
        return CustomerIntent.UNKNOWN

    # Highest priority: DNC & explicit termination & refusal
    if _matches_any(low, _DNC_PATTERNS):
        return CustomerIntent.DO_NOT_CALL
    if _matches_any(low, _END_PATTERNS):
        return CustomerIntent.END_CONVERSATION
    if _matches_any(low, _NOT_INTERESTED_PATTERNS):
        return CustomerIntent.NOT_INTERESTED
    if _matches_any(low, _IDENTITY_PATTERNS):
        return CustomerIntent.IDENTITY_QUESTION
    if _matches_any(low, _HUMAN_AGENT_PATTERNS):
        return CustomerIntent.HUMAN_AGENT_REQUEST
    if _matches_any(low, _HOLD_PATTERNS):
        return CustomerIntent.HOLD_REQUEST
    if _matches_any(low, _PURPOSE_PATTERNS):
        return CustomerIntent.PURPOSE_QUESTION
    if _matches_any(low, _CANNOT_HEAR_PATTERNS):
        return CustomerIntent.CANNOT_HEAR
    if _matches_any(low, _AUDIO_TOO_QUIET_PATTERNS):
        return CustomerIntent.AUDIO_TOO_QUIET
    if _matches_any(low, _SPEAK_SLOWER_PATTERNS):
        return CustomerIntent.SPEAK_SLOWER
    if _matches_any(low, _SPEAK_CLEARER_PATTERNS):
        return CustomerIntent.SPEAK_CLEARER
    if _matches_any(low, _CONNECTION_CONFUSION_PATTERNS):
        return CustomerIntent.CONNECTION_CONFUSION
    if _matches_any(low, _REPEAT_PATTERNS):
        return CustomerIntent.REPEAT_REQUEST
    if re.fullmatch(r"(?:unclear(?: transcription| audio| noise)?|unrecognized audio|inaudible|\[inaudible\])[.!?]*", low):
        return CustomerIntent.UNRECOGNIZED_AUDIO
    if _matches_any(low, _CORRECTION_PATTERNS):
        return CustomerIntent.CORRECTION
    if _matches_any(low, _UNCERTAIN_PATTERNS):
        return CustomerIntent.UNCERTAIN_ANSWER

    # Check greeting positive responses (only when not negated/unwell)
    if not is_unwell_response(low) and _matches_any(low, _POSITIVE_GREETING_PATTERNS):
        return CustomerIntent.CONFIRMED_ANSWER

    # Token-level affirmative / negative
    tokens = set(re.findall(r"[a-z']+", low))
    cleaned = re.sub(r"[^\w\s']", " ", low).strip()
    if cleaned in _AFFIRMATIVE_WORDS or tokens & {"yes", "yeah", "yep", "yup", "sure", "correct", "absolutely"}:
        # Guard against "no, yeah" or "yeah no"
        if not (tokens & {"no", "nope", "nah", "neither"}):
            return CustomerIntent.CONFIRMED_ANSWER

    if cleaned in _NEGATIVE_WORDS or tokens & {"no", "nope", "nah", "neither", "never"}:
        return CustomerIntent.NEGATIVE_ANSWER

    return CustomerIntent.UNKNOWN


# ── Medicare Coverage Parser ─────────────────────────────────────────────────

@dataclass
class CoverageInterpretation:
    """Context-aware Medicare coverage interpretation preserving raw transcript."""

    raw_text: str
    confirmed_coverage: Optional[MedicareCoverage] = None
    candidate_coverage: Optional[MedicareCoverage] = None
    contextual_correction_applied: bool = False
    confirmation_required: bool = False
    reason: str = ""
    interpreted_label: str = ""


_PHONETIC_PART_A_PATTERNS = [
    r"\bpark\s*a\b",
    r"\bpark\s*eh\b",
    r"\bpar\s+(tay|day|t)\b",
    r"\bpart\s*eight\b",
    r"\bpart\s*hey\b",
    r"\bpart\s*eh\b",
    r"\bbar\s*a\b",
    r"\bcard\s*a\b",
    r"\bpot\s*a\b",
]

_PHONETIC_PART_B_PATTERNS = [
    r"\bbark\s*be\b",
    r"\bbark\s*b\b",
    r"\bpark\s*be\b",
    r"\bpark\s*b\b",
    r"\bpart\s*be\b",
    r"\bpart\s*bee\b",
    r"\bbar\s*b\b",
    r"\bpot\s*b\b",
]


def interpret_medicare_coverage(
    text: str,
    is_medicare_context: bool = False,
) -> CoverageInterpretation:
    """Interpret Medicare Part A / B with uncertainty, negation, and phonetic candidate support."""
    low = text.lower().strip()

    # Check explicit terminology question ("What is Part B?", "What are those?")
    if re.search(r"\b(what\s+(is|are)\s+(part\s*[ab]|those|that)|don'?t\s+know\s+what)\b", low):
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=None,
            reason="uncertain_terminology",
        )

    # Check explicit "A but not B" / "B but not A" / "only Part A" / "only Part B"
    if re.search(r"\ba\s+but\s+not\s+(part\s*)?b\b|\bonly\s+(have\s+)?(part\s*)?a\b|\bpart\s*a\s+only\b", low):
        if _matches_any(low, _UNCERTAIN_PATTERNS):
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=MedicareCoverage.PART_A,
                confirmation_required=True,
                reason="uncertain_with_part",
                interpreted_label="Medicare Part A",
            )
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=MedicareCoverage.PART_A,
            interpreted_label="Medicare Part A",
        )

    if re.search(r"\bb\s+but\s+not\s+(part\s*)?a\b|\bonly\s+(have\s+)?(part\s*)?b\b|\bpart\s*b\s+only\b", low):
        if _matches_any(low, _UNCERTAIN_PATTERNS):
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=MedicareCoverage.PART_B,
                confirmation_required=True,
                reason="uncertain_with_part",
                interpreted_label="Medicare Part B",
            )
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=MedicareCoverage.PART_B,
            interpreted_label="Medicare Part B",
        )

    has_neg = bool(
        re.search(
            r"\b(neither|none|no\s+medicare|don'?t\s+have\s+(it|either|medicare|part\s*[ab]|park\s*[ab]|bark\s*b)|do\s+not\s+have\s+(it|either|medicare|part\s*[ab])|not\s+on\s+medicare)\b",
            low,
        )
    )
    has_plain_not = bool(re.match(r"^\s*(no|not)\b", low))

    has_a = bool(
        re.search(r"\bpart\s*a\b|(?<!in\s)(?<!in\sthe\s)\bhospital(\s+coverage|\s+insurance|\s+part)?\b", low)
    )
    has_b = bool(
        re.search(r"\bpart\s*b\b|\bmedical(\s+coverage|\s+insurance|\s+part)?\b", low)
    )
    has_both_word = bool(
        re.search(
            r"\bboth(\s+parts)?\b|\ba\s*(and|&|\+)\s*b\b|\bpart\s*a\s*(and|&)\s*(part\s*)?b\b|\boriginal\s+medicare\b|\bmedicare\s+advantage\b",
            low,
        )
    )

    # Explicit "don't have Part A or Part B" is NONE, whereas "I have Part A and no Medicare" is contradictory
    if has_neg and re.search(r"\bi\s+have\b", low) and not re.search(r"\bdon'?t\s+have\b", low) and (has_a or has_b or has_both_word):
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=None,
            reason="contradictory",
        )

    if has_neg or (has_plain_not and is_medicare_context and not (has_a or has_b or has_both_word)):
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=MedicareCoverage.NONE,
            interpreted_label="No Medicare Part A/B",
        )

    detected_cov: Optional[MedicareCoverage] = None
    if has_both_word or (has_a and has_b):
        detected_cov = MedicareCoverage.BOTH
    elif has_a:
        detected_cov = MedicareCoverage.PART_A
    elif has_b:
        detected_cov = MedicareCoverage.PART_B

    if detected_cov is not None:
        if _matches_any(low, _UNCERTAIN_PATTERNS):
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=detected_cov,
                confirmation_required=True,
                reason="uncertain_with_part",
                interpreted_label=detected_cov.value,
            )
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=detected_cov,
            interpreted_label=detected_cov.value,
        )

    # Context-aware phonetic candidates (ONLY in Medicare question context, NEVER with negation)
    if is_medicare_context and not re.search(r"\b(no|not|never|don'?t|do\s+not|neither)\b", low):
        phon_a = _matches_any(low, _PHONETIC_PART_A_PATTERNS)
        phon_b = _matches_any(low, _PHONETIC_PART_B_PATTERNS)
        if phon_a and phon_b:
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=MedicareCoverage.BOTH,
                contextual_correction_applied=True,
                confirmation_required=True,
                reason="phonetic_candidate",
                interpreted_label="Medicare Part A and Part B",
            )
        if phon_a:
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=MedicareCoverage.PART_A,
                contextual_correction_applied=True,
                confirmation_required=True,
                reason="phonetic_candidate",
                interpreted_label="Medicare Part A",
            )
        if phon_b:
            return CoverageInterpretation(
                raw_text=text,
                candidate_coverage=MedicareCoverage.PART_B,
                contextual_correction_applied=True,
                confirmation_required=True,
                reason="phonetic_candidate",
                interpreted_label="Medicare Part B",
            )

    if _matches_any(low, _UNCERTAIN_PATTERNS):
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=None,
            reason="uncertain",
        )

    intent = detect_global_intent(text)
    if intent == CustomerIntent.NEGATIVE_ANSWER:
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=MedicareCoverage.NONE,
            interpreted_label="No Medicare Part A/B",
        )
    if intent == CustomerIntent.CONFIRMED_ANSWER and "card" not in low:
        return CoverageInterpretation(
            raw_text=text,
            confirmed_coverage=None,
            reason="bare_yes",
        )

    return CoverageInterpretation(raw_text=text, confirmed_coverage=None, reason="unrecognized")


def parse_medicare_coverage(text: str) -> MedicareCoverage:
    """Backward-compatible helper returning confirmed MedicareCoverage or UNKNOWN."""
    res = interpret_medicare_coverage(text, is_medicare_context=False)
    return res.confirmed_coverage if res.confirmed_coverage is not None else MedicareCoverage.UNKNOWN


def mentions_medicare_card(text: str) -> Optional[bool]:
    """Detect whether caller confirmed or denied having the red, white, and blue card."""
    low = text.lower()
    if re.search(r"\b(what\s+is\s+(the\s+|a\s+)?(red|medicare)\s+card|do\s+i\s+need\s+(a\s+)?card)\b", low):
        return None
    if "card" in low or "red" in low or "white" in low or "blue" in low:
        if re.search(
            r"\b(no|don'?t\s+have|do\s+not\s+have|haven'?t|lost|neither|not\s+with\s+me)\b",
            low,
        ):
            return False
        if re.search(
            r"\b(yes|yeah|yep|have\s+it|got\s+it|right\s+here|i\s+do|i\s+have\s+(the|a|my)|i'?ve\s+got\s+(the|a|my|it)|got\s+(the|a|my)|red[\s,]+white[\s,]+(and\s+)?blue(\s+medicare)?\s+card)\b",
            low,
        ):
            return True
    return None


# ── Age Parser (Spoken & Numerical) ──────────────────────────────────────────

_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19,
}

_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}

_DECADES_AMBIGUOUS = {
    "twenties": 25, "thirties": 35, "forties": 45, "fifties": 55,
    "sixties": 65, "seventies": 75, "eighties": 85, "nineties": 95,
}


@dataclass
class AgeParseResult:
    age: Optional[int] = None
    is_future: bool = False
    is_ambiguous: bool = False
    declined: bool = False
    raw_match: str = ""


def _parse_spoken_number(text: str) -> Optional[int]:
    """Convert spoken English age words like 'sixty-five' or 'seventy two' to int (takes last if corrected)."""
    norm = re.sub(r"[-]", " ", text.lower())
    tokens = re.findall(r"[a-z]+", norm)
    found: Optional[int] = None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in _TENS:
            base = _TENS[tok]
            if i + 1 < len(tokens) and tokens[i + 1] in _ONES and _ONES[tokens[i + 1]] < 10:
                found = base + _ONES[tokens[i + 1]]
                i += 2
                continue
            found = base
        elif tok in _ONES:
            found = _ONES[tok]
        i += 1
    return found


def parse_age(text: str) -> AgeParseResult:
    """Extract age from spoken or numeric text without confusing ZIP codes or birth years."""
    low = text.lower().strip()

    # Check explicit refusal to share age
    if re.search(
        r"\b(rather\s+not|prefer\s+not\s+to\s+(say|tell|share|answer)|none\s+of\s+your\s+business|won'?t\s+(tell|say|share)|don'?t\s+want\s+to\s+(say|tell|share)|private|decline)\b",
        low,
    ):
        return AgeParseResult(declined=True)

    # Check decade-level ambiguity ("in my seventies", "early sixties", "around 70")
    for decade_word in _DECADES_AMBIGUOUS:
        if re.search(rf"\b{decade_word}\b", low):
            return AgeParseResult(is_ambiguous=True, raw_match=decade_word)

    if re.search(r"\b(around|about|roughly|almost|nearly|late|early|mid)\s+(\d{2}|sixty|seventy|eighty|ninety)\b", low):
        # "almost 65" is also ambiguous / future
        pass

    # Handle "I'm sixty-four, almost sixty-five" by stripping trailing "almost <num/words>"
    almost_stripped = re.sub(
        r",?\s*\b(almost|nearly)\s+(\d{1,3}|[a-z]+(?:[-\s][a-z]+)?)\b",
        "",
        low,
    ).strip()
    if almost_stripped and almost_stripped != low:
        # Check if there is an explicit current age before "almost ..."
        pre_res = parse_age(almost_stripped)
        if pre_res.age is not None and not pre_res.is_ambiguous:
            return AgeParseResult(age=pre_res.age, is_future=False, is_ambiguous=False, raw_match=pre_res.raw_match)

    # Detect future-age phrasing ("I'll be 65 next month", "turning 65 in two weeks", "going to be 65")
    is_future = bool(
        re.search(
            r"\b(i'?ll\s+be|will\s+be|going\s+to\s+be|turning|be\s+\d+\s+(next|in\s+a)|almost)\b",
            low,
        )
    )

    # Remove 5-digit ZIP codes, 4-digit birth years (1900-2029), and phone/ID numbers
    # so we never mistake them for an age
    if re.search(r"\bzip\s*(code)?\b", low):
        cleaned = re.sub(r"\b\d{5}\b", "", low)
    else:
        cleaned = re.sub(r"\b\d{5,}\b", "", low)

    # Ignore explicit birth-year phrases like "born in 1955" or standalone 4-digit years
    cleaned = re.sub(r"\b(19\d{2}|20[0-2]\d)\b", "", cleaned)
    # Ignore negated comparison numbers like "not 65" in "I am 58 years old, not 65"
    cleaned = re.sub(r"\bnot\s+\d{1,3}\b", "", cleaned)

    # Look for 2-digit (or 3-digit <= 115) numbers; if inline correction, take last valid age
    num_matches = re.findall(r"\b(\d{1,3})\b", cleaned)
    valid_nums = []
    for m in num_matches:
        val = int(m)
        if 18 <= val <= 115:
            if re.search(rf"\b(in|next|for)\s+{m}\s+(month|months|week|weeks|day|days)\b", low):
                continue
            valid_nums.append((val, m))
    if valid_nums:
        val, m = valid_nums[-1]
        return AgeParseResult(age=val, is_future=is_future, is_ambiguous=False, raw_match=m)

    # Try spoken number words
    spoken = _parse_spoken_number(cleaned)
    if spoken is not None and 18 <= spoken <= 115:
        return AgeParseResult(age=spoken, is_future=is_future, is_ambiguous=False, raw_match=str(spoken))

    if is_future:
        return AgeParseResult(is_future=True, is_ambiguous=True)

    return AgeParseResult()


# ── Voluntary Disability & Low-Income Detection ──────────────────────────────

def detect_voluntary_disability_medicare(text: str) -> Optional[bool]:
    """Detect if caller voluntarily mentions disability-related Medicare."""
    low = text.lower()
    if re.search(r"\b(disability|disabled|ssdi|social\s+security\s+disability)\b", low):
        if re.search(
            r"\b(no|not|don'?t|do\s+not|never|without)\s+(?:a\s+|any\s+|on\s+|due\s+to\s+|from\s+|have\s+(?:a\s+|any\s+)?)?(disability|disabled|ssdi|social\s+security\s+disability)\b",
            low,
        ):
            return False
        return True
    return None


def detect_voluntary_low_income(text: str) -> Optional[bool]:
    """Detect if caller voluntarily mentions low-income / Medicaid / Extra Help."""
    low = text.lower()
    if re.search(r"\b(low\s+income|extra\s+help|medicaid|qmb|slmb|financial\s+assistance|limited\s+income)\b", low):
        if re.search(
            r"\b(no|not|don'?t|do\s+not|never|without)\s+(?:any\s+|on\s+|have\s+(?:any\s+)?)?(low\s+income|extra\s+help|medicaid|qmb|slmb|financial\s+assistance|limited\s+income)\b",
            low,
        ):
            return False
        return True
    return None
