# Plan

## Approved external services

The optional hosted backend (Gemini or Anthropic) is approved by Sandeep and is off by default. It is enabled only with `SETUHAUL_LLM`, the provider's key, and `SETUHAUL_LLM_MODEL` at runtime. It sends a masked message and the output schema only. It is never contacted by tests or during development runs.
