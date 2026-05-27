# core/tts.py
import queue
import platform
import subprocess
import threading
from typing import Optional
from config import TTS_BACKEND

try:
    import pyttsx3
except Exception:
    pyttsx3 = None

_tts_queue: queue.Queue = queue.Queue()
_speaking_lock = threading.Lock()
is_speaking = False
_stop_flag = threading.Event()
_is_windows = platform.system() == "Windows"

# _done_event fires when the TTS worker becomes idle (queue drained OR stopped)
_done_event = threading.Event()
_done_event.set()   # Initially "done" (nothing is speaking)


def _select_preferred_voice(voices):
    """Prefer female Indian-English voices."""
    if not voices:
        return None

    def _score(v):
        vid = (v.id or "").lower()
        vname = (v.name or "").lower()
        combined = f"{vid} {vname}"
        score = 0
        if "india" in combined or "indian" in combined or "en-in" in combined:
            score += 60
        if "female" in combined or "woman" in combined:
            score += 120
        if "zira" in combined or "hazel" in combined or "susan" in combined:
            score += 150
        if "english" in combined or "en-" in combined:
            score += 5
        return score

    return max(voices, key=_score)


def _ps_escape(text: str) -> str:
    return text.replace("'", "''")


def _speak_with_powershell(text: str) -> bool:
    escaped = _ps_escape(text)
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$v = $s.GetInstalledVoices() | ForEach-Object {$_.VoiceInfo} | "
        "Where-Object { $_.Gender -eq 'Female' -and ($_.Culture.Name -eq 'en-IN' -or $_.Culture.Name -eq 'en-US') } | "
        "Select-Object -First 1; "
        "if (-not $v) { "
        "$v = $s.GetInstalledVoices() | ForEach-Object {$_.VoiceInfo} | "
        "Where-Object { $_.Gender -eq 'Female' } | Select-Object -First 1 "
        "}; "
        "if ($v) { $s.SelectVoice($v.Name) }; "
        "$s.Rate = 0; $s.Volume = 100; "
        f"$s.Speak('{escaped}');"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _speak_with_sapi_com(text: str) -> bool:
    escaped = text.replace('"', '`"')
    script = f'$v = New-Object -ComObject SAPI.SpVoice; $null = $v.Speak("{escaped}")'
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode == 0


def _build_engine() -> Optional[object]:
    if pyttsx3 is None:
        return None
    try:
        engine = pyttsx3.init()
        engine.setProperty("rate", 170)
        engine.setProperty("volume", 1.0)
        voices = engine.getProperty("voices") or []
        preferred = _select_preferred_voice(voices)
        if preferred:
            engine.setProperty("voice", preferred.id)
        return engine
    except Exception as exc:
        print(f"[TTS] pyttsx3 init failed: {exc}")
        return None


def _speak_item(text: str, backend: str, engine: Optional[object]) -> None:
    if backend == "powershell":
        if _is_windows:
            if _speak_with_powershell(text) or _speak_with_sapi_com(text):
                return
            print("[TTS] Windows speech backends failed. Falling back to pyttsx3/text.")
        else:
            print("[TTS] powershell backend is only available on Windows. Falling back.")

    if engine is not None:
        try:
            engine.say(text)
            engine.runAndWait()
            return
        except Exception as exc:
            print(f"[TTS] pyttsx3 speak failed: {exc}")

    if _is_windows and (_speak_with_powershell(text) or _speak_with_sapi_com(text)):
        return
    print(f"[TTS] {text}")


def _tts_worker() -> None:
    """Single-threaded TTS worker — owns the speech engine exclusively."""
    global is_speaking
    backend = TTS_BACKEND
    # Avoid pyttsx3 COM init noise/errors when PowerShell is the selected backend.
    engine = _build_engine() if backend == "pyttsx3" else None
    print(f"[TTS] Backend: {backend}")

    while True:
        try:
            item = _tts_queue.get(timeout=0.2)
        except queue.Empty:
            continue

        if item is None:
            # Poison pill — clean shutdown
            _tts_queue.task_done()
            break

        if item == "__STOP__":
            # Stop any current engine utterance
            try:
                if engine is not None:
                    try:
                        engine.stop()
                    except Exception:
                        pass
                    # Rebuild after stop so pyttsx3 state is clean
                    new_engine = _build_engine()
                    if new_engine is not None:
                        engine = new_engine
            finally:
                with _speaking_lock:
                    is_speaking = False
                _stop_flag.clear()
                _done_event.set()
                _tts_queue.task_done()
            continue

        # Skip items queued before a stop request
        if _stop_flag.is_set():
            _tts_queue.task_done()
            continue

        with _speaking_lock:
            is_speaking = True
        _done_event.clear()

        try:
            if not _stop_flag.is_set():
                print(f"Speaking: {item}")
                _speak_item(item, backend=backend, engine=engine)
        except Exception as exc:
            print(f"TTS error: {exc}")
        finally:
            with _speaking_lock:
                is_speaking = False
            _tts_queue.task_done()
            # Mark done only after task_done() so join() semantics stay consistent
            if _tts_queue.empty() and not _stop_flag.is_set():
                _done_event.set()


_worker_thread = threading.Thread(target=_tts_worker, daemon=True)
_worker_thread.start()


def speak(text: str) -> None:
    """Queue text for speaking. No-op if text is empty or stop is pending."""
    if text and not _stop_flag.is_set():
        _done_event.clear()
        _tts_queue.put(text)


def stop_speaking() -> None:
    """
    Immediately stop TTS.
    1. Set stop flag so the worker skips any queued items.
    2. Stop the engine mid-utterance (powershell processes are killed by
       the __STOP__ sentinel; pyttsx3 gets engine.stop()).
    3. Drain the queue.
    4. Push __STOP__ sentinel so the worker clears the flag and rebuilds.
    """
    _stop_flag.set()
    _done_event.set()   # Unblock any wait_until_done() callers immediately

    # Drain queued items
    drained = True
    while drained:
        drained = False
        while True:
            try:
                _tts_queue.get_nowait()
                _tts_queue.task_done()
                drained = True
            except queue.Empty:
                break

    _tts_queue.put("__STOP__")


def wait_until_done(timeout: float = 30.0) -> None:
    """Block until the TTS queue is empty and speaking has stopped."""
    _done_event.wait(timeout=timeout)
