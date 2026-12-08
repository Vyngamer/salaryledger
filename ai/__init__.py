"""Lets the back end write `import ai` and call ai.extract_payslip(...), ai.transcribe(...),
ai.summarise_case(...) directly. The code lives in ai/ai.py."""
from .ai import AIBusy, AIError, call_gemini, call_saksi, extract_payslip, summarise_case, transcribe  # noqa: F401
