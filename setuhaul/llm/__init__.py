"""Extraction backends. The optional remote backend receives redacted text only."""
import json
import os
import re
from typing import Protocol

import httpx

from setuhaul.conversation.understanding import Understanding, looks_like_injection, understand


class Backend(Protocol):
    def extract(self, text: str, clock=None) -> Understanding: ...


class RulesBackend:
    def extract(self, text: str, clock=None) -> Understanding:
        return understand(text, clock)


# Only operational vocabulary is allowed through. Unknown words, including names,
# are removed rather than relying on a name detector to recognize every name.
_SAFE_WORDS = set('i am my me the a an is was will be by at in on to from for of and or it can get need have please plz after before around about approximately roughly maybe reach reaching arrive arriving arrival eta late delay delayed total minutes minute mins min hours hour hrs hr one two three half ek do dedh ghante ghanta repair repaired fix fixed traffic jam rain baarish barish breakdown broken tyre tire puncture engine loading backlog origin released slot slots option options dock docks available possible show what which any anything second first third book confirm cancel status human person coordinator tonight evening night morning subah shaam raat pickup another next leave finish warehouse unload unloading  am pm d1 d2 d3 d4 d5 d6 d7 d8 d9'.split())


def _mask(text: str) -> str:
    text = re.sub(r'(?i)\b[A-Z]{2}[ -]?\d{1,2}[ -]?[A-Z]{1,3}[ -]?\d{3,4}\b', '[redacted]', text)
    text = re.sub(r'(?<!\d)(?:\+?\d[\d ()-]{7,}\d)(?!\d)', '[redacted]', text)
    return re.sub(r"[A-Za-z]+|\d+", lambda m: m.group() if (m.group().lower() in _SAFE_WORDS or (m.group().isdigit() and len(m.group()) <= 2)) else '[redacted]', text)


class AnthropicBackend:
    def extract(self, text: str, clock=None) -> Understanding:
        local = understand(text, clock)
        key = os.environ.get('ANTHROPIC_API_KEY')
        model = os.environ.get('SETUHAUL_LLM_MODEL')
        if os.environ.get('SETUHAUL_LLM') != 'anthropic' or not key or not model:
            return local
        # Reject instruction-like inputs before any remote processing.
        if looks_like_injection(text):
            return local
        try:
            response = httpx.post(
                'https://api.anthropic.com/v1/messages',
                headers={'x-api-key': key, 'anthropic-version': '2023-06-01'},
                json={'model': model, 'max_tokens': 1024, 'messages': [{'role': 'user', 'content': json.dumps({'text': _mask(text), 'schema': Understanding.model_json_schema()})}]},
                timeout=10.0,
            )
            response.raise_for_status()
            parsed = Understanding.model_validate_json(response.json()['content'][0]['text'])
            # The local parser remains authoritative: model output cannot create
            # actions or times that deterministic parsing did not establish.
            if any(f and f.confidence == 'LOW' for f in (parsed.delay_minutes, parsed.delay_kind, parsed.eta, parsed.eta_range_end, parsed.earliest_start, parsed.latest_finish, parsed.cause, parsed.option_reference, parsed.intent)):
                return local
            return local
        except Exception:
            return local


def get_backend(name: str | None = None) -> Backend:
    name = name or os.environ.get('SETUHAUL_LLM', 'rules')
    if name == 'rules': return RulesBackend()
    if name == 'anthropic': return AnthropicBackend()
    raise ValueError(f'unknown LLM backend: {name}')
