# core/speech.py
import sys
import threading
import time

import speech_recognition as sr

from config import OFFLINE_MODE, SPEECH_LANGUAGE

_calibration_lock = threading.Lock()
_calibrated = False
_last_calibration_attempt = 0.0
_CALIBRATION_RETRY_INTERVAL = 15.0
_RECALIBRATE_INTERVAL = 300.0
_energy_threshold: float = 300.0
_last_successful_calibration = 0.0

_whisper_model = None
_whisper_lock = threading.Lock()
_pyaudio_checked = False
_pyaudio_ready = False
_pyaudio_warned = False


def _ensure_pyaudio_backend() -> bool:
    """
    Ensure `pyaudio` import is available for SpeechRecognition.Microphone.
    On Windows, auto-alias `pyaudiowpatch` as `pyaudio` when needed.
    """
    global _pyaudio_checked, _pyaudio_ready, _pyaudio_warned
    if _pyaudio_checked:
        return _pyaudio_ready

    _pyaudio_checked = True
    try:
        import pyaudio  # noqa: F401

        _pyaudio_ready = True
        return True
    except Exception:
        try:
            import pyaudiowpatch as pyaudio  # type: ignore

            sys.modules.setdefault("pyaudio", pyaudio)
            _pyaudio_ready = True
            print("[Audio] Using PyAudioWPatch backend.")
            return True
        except Exception as exc:
            _pyaudio_ready = False
            if not _pyaudio_warned:
                print(
                    "[Audio] Microphone backend missing: install PyAudioWPatch.\n"
                    "        Run: pip install PyAudioWPatch\n"
                    "        If install fails on Windows, run: pip install pipwin && pipwin install pyaudio\n"
                    f"        Details: {exc}"
                )
                _pyaudio_warned = True
            return False


def _get_whisper_model():
    """Lazy-load Whisper model. Only used when OFFLINE_MODE=True."""
    global _whisper_model
    if _whisper_model is not None:
        return _whisper_model

    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        try:
            import whisper

            print("[STT] Loading Whisper model 'base' (first run downloads about 150 MB)...")
            _whisper_model = whisper.load_model("base")
            print("[STT] Whisper model loaded. Offline speech recognition ready.")
        except ImportError:
            print(
                "[STT] ERROR: openai-whisper is not installed.\n"
                "      Run: pip install openai-whisper\n"
                "      Or set OFFLINE_MODE=0 in .env to use Google STT."
            )
            _whisper_model = None
        except Exception as exc:
            print(f"[STT] Whisper load error: {exc}")
            _whisper_model = None

    return _whisper_model


def _make_recognizer(dynamic: bool = False) -> sr.Recognizer:
    """Create a fresh recognizer with the current calibrated threshold."""
    recognizer = sr.Recognizer()
    recognizer.energy_threshold = _energy_threshold
    recognizer.dynamic_energy_threshold = dynamic
    recognizer.pause_threshold = 0.8
    recognizer.non_speaking_duration = 0.5
    return recognizer


def calibrate_once(force: bool = False) -> None:
    """
    Calibrate mic for ambient noise.
    Thread-safe. Runs once, then re-runs every _RECALIBRATE_INTERVAL seconds.
    """
    global _calibrated, _last_calibration_attempt, _energy_threshold, _last_successful_calibration

    if not _ensure_pyaudio_backend():
        return

    now = time.time()
    with _calibration_lock:
        if _calibrated and not force and (now - _last_successful_calibration) < _RECALIBRATE_INTERVAL:
            return
        if not force and (now - _last_calibration_attempt) < _CALIBRATION_RETRY_INTERVAL:
            return

        _last_calibration_attempt = now
        print("Calibrating microphone for ambient noise...")
        try:
            tmp = sr.Recognizer()
            tmp.energy_threshold = 300
            tmp.dynamic_energy_threshold = True
            with sr.Microphone() as source:
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(tmp.adjust_for_ambient_noise, source, duration=1.5)
                    try:
                        future.result(timeout=3.0)
                    except concurrent.futures.TimeoutError:
                        print("Calibration timed out. Using default threshold.")
            _energy_threshold = tmp.energy_threshold
            _calibrated = True
            _last_successful_calibration = now
            print(f"Mic calibrated. Energy threshold: {_energy_threshold:.0f}")
        except Exception as exc:
            print(f"Calibration warning (will retry in {_CALIBRATION_RETRY_INTERVAL:.0f}s): {exc}")


def _recognize_offline(audio: sr.AudioData) -> str:
    """Transcribe audio using Whisper (fully offline)."""
    model = _get_whisper_model()
    if model is None:
        return ""

    try:
        import io

        import soundfile as sf

        wav_bytes = audio.get_wav_data()
        audio_np, _ = sf.read(io.BytesIO(wav_bytes), dtype="float32")
        if getattr(audio_np, "ndim", 1) > 1:
            audio_np = audio_np.mean(axis=1)

        result = model.transcribe(audio_np, language="en", fp16=False)
        return result.get("text", "").strip().lower()
    except Exception as exc:
        print(f"[Whisper] Transcription error: {exc}")
        return ""


def listen(timeout: int = 5, phrase_time_limit: int = 12) -> str:
    """
    Listen once and return lowercased recognised text, or '' on failure.
    Uses Whisper (offline) or Google STT (online) based on OFFLINE_MODE.
    """
    if not _ensure_pyaudio_backend():
        return ""

    calibrate_once()
    recognizer = _make_recognizer()

    try:
        with sr.Microphone() as source:
            print("Listening...")
            try:
                audio = recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
            except sr.WaitTimeoutError:
                return ""

            if OFFLINE_MODE:
                text = _recognize_offline(audio)
                if text:
                    print(f"Heard (offline): {text}")
                return text

            try:
                text = recognizer.recognize_google(audio, language=SPEECH_LANGUAGE).lower()
                print(f"Heard: {text}")
                return text
            except sr.UnknownValueError:
                return ""
            except sr.RequestError as exc:
                print(f"[STT] Google Speech API error (no internet?): {exc}")
                print("[STT] Attempting offline Whisper fallback...")
                text = _recognize_offline(audio)
                if text:
                    print(f"Heard (offline fallback): {text}")
                return text

    except OSError as exc:
        print(f"Microphone device error: {exc}")
        global _calibrated
        _calibrated = False
        return ""
    except Exception as exc:
        print(f"Microphone error: {exc}")
        return ""
