# core/ollama_brain.py
import json
import time
import urllib.request
import urllib.error
from config import OLLAMA_HOST, OLLAMA_MODEL, OLLAMA_TIMEOUT

_history: list[dict[str, object]] = []
MAX_HISTORY = 10
_is_ollama_available: bool | None = None
_last_unavailable_ts = 0.0
_UNAVAILABLE_RECHECK_SECONDS = 8

def _unavailable_message() -> str:
    return (
        f"I can't reach Ollama at {OLLAMA_HOST}. "
        "Please start Ollama, then try again."
    )

def _mark_ollama_available() -> None:
    global _is_ollama_available
    _is_ollama_available = True

def _mark_ollama_unavailable() -> None:
    global _is_ollama_available, _last_unavailable_ts
    _is_ollama_available = False
    _last_unavailable_ts = time.time()

def ask_ollama(prompt: str, system_prompt: str, skip_history: bool = False) -> str:
    global _history
    if (
        _is_ollama_available is False
        and (time.time() - _last_unavailable_ts) < _UNAVAILABLE_RECHECK_SECONDS
    ):
        return _unavailable_message()
    
    messages = [{"role": "system", "content": system_prompt}]
    if not skip_history:
        for h in _history:
            messages.append(h)
    messages.append({"role": "user", "content": prompt})

    url = f"{OLLAMA_HOST.rstrip('/')}/api/chat"
    data = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=OLLAMA_TIMEOUT) as response:
            _mark_ollama_available()
            result = json.loads(response.read().decode("utf-8"))
            reply = result.get("message", {}).get("content", "").strip()
            if reply:
                if not skip_history:
                    _history.append({"role": "user", "content": prompt})
                    _history.append({"role": "assistant", "content": reply})
                    if len(_history) > MAX_HISTORY * 2:
                        _history = _history[-(MAX_HISTORY * 2):]
                return reply
            return "Ollama returned an empty response."
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        body_l = body.lower()
        if e.code == 404 and "model" in body_l and "not found" in body_l:
            _mark_ollama_available()
            return (
                f"Ollama model '{OLLAMA_MODEL}' was not found. "
                f"Run: ollama pull {OLLAMA_MODEL}"
            )
        if e.code == 404:
            _mark_ollama_unavailable()
            return (
                "Ollama API endpoint was not found. "
                "Check OLLAMA_HOST in .env (example: http://localhost:11434)."
            )
        print(f"Ollama HTTP error {e.code}: {body[:200]}")
        return f"Ollama request failed with HTTP {e.code}."
    except urllib.error.URLError as e:
        _mark_ollama_unavailable()
        print(f"Ollama connection error: {e}")
        return _unavailable_message()
    except Exception as e:
        if "timed out" in str(e).lower():
            return (
                f"Ollama took too long to respond (>{OLLAMA_TIMEOUT}s). "
                "The model may still be loading; try again in a few seconds."
            )
        print(f"Ollama error: {e}")
        return f"Sorry, I encountered an error with Ollama: {e}"

def check_ollama_connection() -> bool:
    try:
        url = f"{OLLAMA_HOST.rstrip('/')}/api/tags"
        with urllib.request.urlopen(url, timeout=5) as response:
            if response.status == 200:
                models = json.loads(
                    response.read().decode("utf-8")
                ).get("models", [])
                _mark_ollama_available()
                for m in models:
                    name = m.get("name") or ""
                    if name == OLLAMA_MODEL or name.startswith(f"{OLLAMA_MODEL}:"):
                        return True
        return False
    except Exception:
        _mark_ollama_unavailable()
        return False

def clear_history() -> None:
    global _history
    _history = []
