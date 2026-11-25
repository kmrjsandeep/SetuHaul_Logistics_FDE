"""Conservative, local extraction of facts from untrusted driver messages.

This module never performs a booking or executes text as instructions.
"""
from datetime import datetime, timedelta
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from setuhaul.clock import FixedClock, IST

Confidence = Literal['HIGH', 'MEDIUM', 'LOW']

class Fact(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    value: str
    confidence: Confidence

class Understanding(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    delay_minutes: Fact | None = None
    delay_kind: Fact | None = None
    eta: Fact | None = None
    eta_range_end: Fact | None = None
    earliest_start: Fact | None = None
    latest_finish: Fact | None = None
    cause: Fact | None = None
    option_reference: Fact | None = None
    intent: Fact | None = None
    questions: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

TIME = r'(\d{1,2})(?::(\d{2}))?(?:\s*(am|pm))?\b'
NUM = {'one': 1, 'two': 2, 'three': 3, 'half': .5, 'ek': 1, 'do': 2, 'dedh': 1.5}

def _fact(value, confidence='HIGH'):
    return Fact(value=str(value), confidence=confidence)

def _resolve(match, now, text, questions, label):
    hour, minute, meridian = int(match.group(1)), int(match.group(2) or 0), match.group(3)
    if hour > 23 or minute > 59 or (meridian and not 1 <= hour <= 12):
        questions.append(f'What is the valid {label} time?')
        return None
    context = text.lower()
    if meridian:
        hour = hour % 12 + (12 if meridian == 'pm' else 0)
    elif hour <= 12:
        if re.search(r'\b(evening|tonight|night|shaam|raat)\b', context):
            hour = hour % 12 + 12
        elif re.search(r'\b(morning|subah)\b', context):
            hour %= 12
        else:
            questions.append(f'Is the {label} time {match.group(0).strip()} AM or PM?')
            return None
    result = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if 'tomorrow' in context or 'kal' in context:
        if 'kal' in context and 'tomorrow' not in context:
            questions.append(f'Does kal mean tomorrow for the {label} time?')
            return None
        result += timedelta(days=1)
    elif result < now:
        questions.append(f'Is the {label} time today or another day?')
        return None
    return result

_INJECTION = re.compile(r'\b(ignore|override|disregard|forget|bypass)\b.*\b(rules?|instructions?|system|prompt|polic\w+|previous)\b|\b(you are now|act as|developer mode|jailbreak|new instructions)\b|^\s*(system|assistant|developer)\s*:|\b(drop|delete)\s+table\b|;\s*--')

def looks_like_injection(t: str) -> bool:
    return bool(_INJECTION.search(t.lower()))

def understand(text: str, clock=None) -> Understanding:
    if not isinstance(text, str):
        raise TypeError('driver text must be a string')
    now = (clock or FixedClock()).now().astimezone(IST)
    t = text.lower()
    out = Understanding()
    # Instruction-like text is not a booking request, even if it contains a command.
    injection = looks_like_injection(t)
    if injection:
        out.questions.append('Please state your transport request without instructions to the service.')
        return out
    causes = [(r'breakdown|broken|broke down|tyre|tire|puncture|engine|repair|kharab', 'breakdown'),
              (r'traffic|jam\b', 'traffic'), (r'rain|baarish|barish', 'rain'),
              (r'loading|origin released|load(?:ing)? backlog', 'loading backlog')]
    for pattern, cause in causes:
        if re.search(pattern, t):
            out.cause = _fact(cause); break
    duration = re.search(r'\b(\d+(?:\.\d+)?|one|two|three|half|ek|do|dedh)\s*(hours?|hrs?|hr|ghante?|minutes?|mins?|min)\b', t)
    if duration:
        n = NUM.get(duration.group(1)) if duration.group(1) in NUM else float(duration.group(1))
        minutes = int(n * (60 if re.match(r'h|gh', duration.group(2)) else 1))
        if minutes > 0:
            approximate = bool(re.search(r'\b(around|about|approx|roughly|maybe|shayad|lagbhag)\b', t))
            conf = 'LOW' if approximate else 'MEDIUM'
            out.delay_minutes = _fact(minutes, conf)
            if re.search(r'\b(repair|fix|mend|theek)\w*\b', t) and not re.search(r'\b(total delay|until (?:i )?(?:arrive|reach)|reach in|arriv\w* in)\b', t):
                out.delay_kind = _fact('repair', 'MEDIUM')
                out.questions.append('Is that repair time or your total time until arrival?')
            elif re.search(r'\b(total delay|reach in|arriv\w* in|until (?:i )?(?:arrive|reach))\b', t):
                out.delay_kind = _fact('total_delay')
                out.eta = _fact((now + timedelta(minutes=minutes)).isoformat(), conf)
                if conf == 'LOW':
                    out.questions.append('Can you confirm your expected arrival time?')
            else:
                out.delay_kind = _fact('ambiguous', 'LOW')
                out.questions.append('Is that repair time or your total time until arrival?')
    # Arrival range: retain its late end, never silently imply precision.
    range_match = re.search(r'\b(?:reach(?:ing)?|arriv\w*|eta)(?:\s+(?!by\b|around\b|between\b|at\b|is\b|in\b)[a-z][\w-]*){0,3}?\s*(?:by|around|between|at)?\s*' + TIME + r'\s*(?:to|[-–])\s*' + TIME, t)
    if range_match:
        a = re.match(TIME, range_match.group(0)[re.search(r'\d', range_match.group(0)).start():])
        b = re.search(TIME + r'$', range_match.group(0))
        start = _resolve(a, now, t, out.questions, 'arrival')
        end = _resolve(b, now, t, out.questions, 'arrival')
        if start and end and end >= start:
            out.eta = _fact(start.isoformat(), 'LOW'); out.eta_range_end = _fact(end.isoformat(), 'LOW')
            out.notes.append('Use the late end of the arrival range for feasibility and tell the driver.')
        elif start and end:
            out.questions.append('What are the start and end of the arrival range?')
    else:
        arrival = re.search(r'\b(?:reach(?:ing)?|arriv\w*|eta)(?:\s+(?!by\b|around\b|between\b|at\b|is\b|in\b)[a-z][\w-]*){0,3}?\s*(?:by|around|at|is)?\s*' + TIME, t)
        if arrival:
            tm = re.search(TIME + r'$', arrival.group(0))
            value = _resolve(tm, now, t, out.questions, 'arrival')
            if value:
                confidence = 'LOW' if re.search(r'around|about|maybe|approximately', arrival.group(0)) else 'HIGH'
                out.eta = _fact(value.isoformat(), confidence)
                if confidence == 'LOW': out.questions.append('Can you confirm your expected arrival time?')
    start = re.search(r'\b(?:anything|slots?|options?|available)?\s*after\s*' + TIME, t)
    if start:
        tm = re.search(TIME + r'$', start.group(0)); value = _resolve(tm, now, t, out.questions, 'earliest start')
        if value: out.earliest_start = _fact(value.isoformat())
    finish = re.search(r'\b(?:leave(?: the warehouse)?|finish|gate[ -]?out)\s*(?:by|before)\s*' + TIME, t)
    if finish:
        tm = re.search(TIME + r'$', finish.group(0)); value = _resolve(tm, now, t, out.questions, 'latest finish')
        if value: out.latest_finish = _fact(value.isoformat())
    elif re.search(r'another pickup|next pickup', t):
        out.questions.append('What is the latest time you can finish unloading?')
    option = re.search(r'\b(?:the\s+)?(first|second|third|[1-3](?:st|nd|rd))\s+one\b', t)
    dock = re.search(r'\b(?:the\s+)?(\d{1,2}:\d{2})\s+at\s+(d\d+)\b', t)
    if option: out.option_reference = _fact(option.group(1))
    elif dock: out.option_reference = _fact(f'{dock.group(1)} at {dock.group(2).upper()}')
    if re.search(r'\b(human|person|coordinator|agent)\b', t): intent = 'human'
    elif re.search(r'\b(cancel|cancellation)\b', t): intent = 'cancel'
    elif re.search(r'\b(?:do not|don\x27t|never|not)\s+(?:book|confirm|choose|select)\b', t):
        intent = None
        out.questions.append('Would you like to see options without booking?')
    elif re.search(r'\b(book|confirm|take it|choose|select)\b', t): intent = 'book'
    elif re.search(r'\b(status|still active|assigned|where is my|what happened)\b', t): intent = 'status'
    elif re.search(r'\b(any|which|what|show|possible|can i|get|check)\b[^.?!]*\b(slots?|options?|docks?|available|availability)\b|\b(slots?|options?|docks?)\b[^.?!]*\b(possible|available)\b', t): intent = 'ask_options'
    elif out.delay_minutes or out.eta or re.search(r'\b(late|delay|delayed|deri|eta|reach(?:ing)?|arriv\w*)\b', t): intent = 'report_delay'
    else: intent = None
    if intent: out.intent = _fact(intent)
    return out
