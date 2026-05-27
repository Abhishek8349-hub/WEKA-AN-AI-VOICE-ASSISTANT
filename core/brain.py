# core/brain.py
import re
import time
from config import GEMINI_API_KEY, GEMINI_MODEL, AI_BACKEND, OLLAMA_MODEL
from core.ollama_brain import ask_ollama as _ask_ollama

_history: list[dict[str, object]] = []
MAX_HISTORY = 10 # conversation pairs (user + model)
_retry_after_ts = 0.0
_gemini_client = None
_gemini_types = None

SYSTEM_PROMPT = (
    "You are Weka, a smart and friendly AI voice assistant. "
    "Give short, clear answers suitable for being read aloud. "
    "Avoid bullet points, markdown, or any special formatting. "
    "Keep replies under three sentences when possible."
)

def backend_info() -> str:
    """Return info about the active AI backend."""
    if AI_BACKEND == "ollama":
        return f"Ollama using {OLLAMA_MODEL}"
    return f"Gemini using {GEMINI_MODEL}"

def _get_gemini_client():
    """Lazily load Gemini SDK so Ollama mode works without google-genai installed."""
    global _gemini_client, _gemini_types
    if _gemini_client is not None and _gemini_types is not None:
        return _gemini_client, _gemini_types
    if not GEMINI_API_KEY:
        return None, None
    try:
        from google import genai
        from google.genai import types
    except Exception:
        return None, None
    _gemini_client = genai.Client(api_key=GEMINI_API_KEY)
    _gemini_types = types
    return _gemini_client, _gemini_types

def _parse_retry_seconds(message: str) -> int:
    patterns = [
        r"please retry in\s+(\d+(?:\.\d+)?)s",
        r"'retryDelay':\s*'(\d+(?:\.\d+)?)s'",
        r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"',
    ]
    for pattern in patterns:
        match = re.search(pattern, message, flags=re.IGNORECASE)
        if match:
            return max(1, int(float(match.group(1))))
    return 0

def _friendly_ai_error(exc: Exception) -> str:
    global _retry_after_ts
    message = str(exc)
    normalized = message.lower()
    if "resource_exhausted" in normalized or "quota exceeded" in normalized or "429" in normalized:
        retry_seconds = _parse_retry_seconds(message)
        if retry_seconds > 0:
            _retry_after_ts = time.time() + retry_seconds
            return (
                f"My AI quota is temporarily exhausted for {GEMINI_MODEL}. "
                f"Please try again in about {retry_seconds} seconds, or check Gemini billing."
            )
        return (
            "My AI quota is exhausted right now. "
            f"I am configured to use {GEMINI_MODEL}. Please try again shortly or check Gemini billing."
        )
    if "api key" in normalized and ("invalid" in normalized or "not valid" in normalized):
        return "The Gemini API key looks invalid. Please check your GEMINI_API_KEY in the .env file."
    if "model" in normalized and ("not found" in normalized or "unsupported" in normalized):
        return f"The configured Gemini model {GEMINI_MODEL} is not available. Please update config.py."
    return "Sorry, I'm having trouble connecting to AI right now."

def _trim_history() -> None:
    """Keep only the most recent MAX_HISTORY conversation pairs."""
    global _history
    max_items = MAX_HISTORY * 2
    if len(_history) > max_items:
        # Always drop in whole pairs (2 messages at a time) from the front
        excess = len(_history) - max_items
        drop = excess if excess % 2 == 0 else excess + 1
        _history = _history[drop:]

def ask_ai(prompt: str, skip_history: bool = False) -> str:
    global _history, _retry_after_ts
    if AI_BACKEND == "ollama":
        # Ollama internal call can be handled similarly if needed, but for now we just pass through.
        return _ask_ollama(prompt, SYSTEM_PROMPT, skip_history=skip_history)

    client, types = _get_gemini_client()
    if client is None or types is None:
        return (
            "Gemini is not configured. Add GEMINI_API_KEY and install google-genai, "
            "or set AI_BACKEND=ollama."
        )

    if _retry_after_ts > time.time():
        wait_seconds = max(1, int(_retry_after_ts - time.time()))
        return (
            f"My AI quota is temporarily exhausted for {GEMINI_MODEL}. "
            f"Please try again in about {wait_seconds} seconds."
        )
    
    if not skip_history:
        _history.append({"role": "user", "parts": [{"text": prompt}]})
    
    try:
        # For internal calls, we don't need a massive context if we are just extracting data
        contents = [{"role": "user", "parts": [{"text": prompt}]}] if skip_history else _history
        
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT if not skip_history else "You are a helpful data extraction assistant.",
                temperature=0.1 if skip_history else 0.7,
                max_output_tokens=200,
            ),
        )
        reply = (response.text or "").strip()
        if not reply:
            raise RuntimeError("Gemini returned an empty response.")
        
        if not skip_history:
            _retry_after_ts = 0.0
            _history.append({"role": "model", "parts": [{"text": reply}]})
            _trim_history()
        return reply
    except Exception as exc:
        if not skip_history:
            print(f"AI error: {exc}")
            # Remove the user turn we just appended so history stays consistent
            if _history and _history[-1].get("role") == "user":
                _history.pop()
            return _friendly_ai_error(exc)
        raise exc

def clear_history() -> None:
    """Clear all conversation history for both backends."""
    global _history
    _history = []
    try:
        from core.ollama_brain import clear_history as _clear_ollama_history
        _clear_ollama_history()
    except Exception:
        pass
    print("[Brain] Conversation history cleared.")


def switch_backend(new_backend: str) -> str:
    """Switch AI backend at runtime and clear history to avoid format mismatches."""
    global AI_BACKEND
    import config as _cfg

    allowed = {"ollama", "gemini"}
    new_backend = new_backend.strip().lower()
    if new_backend not in allowed:
        return f"Unknown backend '{new_backend}'. Choose from: {', '.join(allowed)}."

    _cfg.AI_BACKEND = new_backend
    AI_BACKEND = new_backend
    clear_history()
    return f"Switched AI backend to {new_backend}."


def reset_retry_timer() -> None:
    """Reset the Gemini quota retry timer (useful after key change)."""
    global _retry_after_ts
    _retry_after_ts = 0.0
