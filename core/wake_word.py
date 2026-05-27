# core/wake_word.py
import speech_recognition as sr

from config import OFFLINE_MODE, SPEECH_LANGUAGE, WAKE_WORDS
from core.speech import _ensure_pyaudio_backend, _make_recognizer, _recognize_offline, calibrate_once


def detect_wake_word() -> bool:
    """
    Listen for a wake word. Returns True if one is detected.
    Supports both online (Google) and offline (Whisper) modes.
    """
    if not _ensure_pyaudio_backend():
        return False

    calibrate_once()
    recognizer = _make_recognizer()

    try:
        with sr.Microphone() as source:
            print("Waiting for wake word...")
            try:
                audio = recognizer.listen(source, timeout=3, phrase_time_limit=5)
            except sr.WaitTimeoutError:
                return False

            if OFFLINE_MODE:
                text = _recognize_offline(audio)
            else:
                try:
                    text = recognizer.recognize_google(audio, language=SPEECH_LANGUAGE).lower().strip()
                except sr.UnknownValueError:
                    return False
                except sr.RequestError as exc:
                    print(f"[Wake] Google STT error, trying offline fallback: {exc}")
                    text = _recognize_offline(audio)

            if not text:
                return False

            print(f"Wake word heard: '{text}'")
            return any(word in text for word in WAKE_WORDS)

    except OSError as exc:
        print(f"Wake word mic error: {exc}")
        return False
    except Exception as exc:
        print(f"Wake word error: {exc}")
        return False
