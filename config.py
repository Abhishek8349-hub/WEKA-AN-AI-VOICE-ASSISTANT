# config.py
import os

def _load_env_file() -> None:
    """Load simple KEY=VALUE pairs from a project .env file."""
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as env_file:
            for raw_line in env_file:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip())
    except OSError as exc:
        print(f"Warning: could not read .env file: {exc}")

_load_env_file()

# Offline mode: use Whisper for STT instead of Google Speech API
OFFLINE_MODE = os.getenv("OFFLINE_MODE", "0").strip().lower() in {"1", "true", "yes", "on"}

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "") # NEW – OpenWeatherMap key
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

AI_BACKEND = os.getenv("AI_BACKEND", "ollama").lower()
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

TTS_BACKEND = os.getenv(
    "TTS_BACKEND",
    "powershell" if os.name == "nt" else "pyttsx3"
).lower()

# Speech recognition language (BCP-47 tag; e.g. en-IN, en-US, en-GB)
SPEECH_LANGUAGE = os.getenv("SPEECH_LANGUAGE", "en-IN")

# Default city for weather when user does not specify one
DEFAULT_CITY = os.getenv("DEFAULT_CITY", "Indore")

# ── Wake words ──────────────────────────────────────────────────────────────
# Must include both the assistant's real name AND the "MJ" nickname so either works.
WAKE_WORDS = [
    "hey weka",
    "hello weka",
    "hi weka",
    "okay weka",
    "ok weka",
    "wake up weka",
    "hey mj",
    "hello mj",
    "hi mj",
    "okay mj",
    "ok mj",
]

# ── Startup warnings ─────────────────────────────────────────────────────────
_missing = [
    key
    for key, value in {
        "GEMINI_API_KEY": GEMINI_API_KEY,
        "NEWS_API_KEY": NEWS_API_KEY,
        "WEATHER_API_KEY": WEATHER_API_KEY,
    }.items()
    if not value or value in {"your_gemini_key", "your_weather_key", "your_news_key"}
]

if _missing and AI_BACKEND != "ollama":
    print(f"Warning: missing API keys: {', '.join(_missing)}")
    print("Create a .env file in the project root with the missing keys.")

if AI_BACKEND == "ollama" and not OLLAMA_HOST:
    print("Warning: OLLAMA_HOST is not set. Defaulting to http://localhost:11434.")
    OLLAMA_HOST = "http://localhost:11434"

if AI_BACKEND == "ollama" and not OLLAMA_MODEL:
    print("Warning: OLLAMA_MODEL is not set. Defaulting to llama3.")
    OLLAMA_MODEL = "llama3"

# Validate SPEECH_LANGUAGE is a string (guard against empty env var)
if not SPEECH_LANGUAGE or not SPEECH_LANGUAGE.strip():
    SPEECH_LANGUAGE = "en-IN"
    print("Warning: SPEECH_LANGUAGE was empty; defaulting to en-IN.")
