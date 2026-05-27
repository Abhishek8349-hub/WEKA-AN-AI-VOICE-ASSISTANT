# main.py
import sys
try:
    import pyaudiowpatch as pyaudio
    sys.modules['pyaudio'] = pyaudio
except ImportError:
    try:
        import pyaudio
    except ImportError:
        pass

import signal
import threading
import time
from core.actions import handle
from core.speech import listen
from core.tts import speak, stop_speaking
from core.wake_word import detect_wake_word
import os

# ── Global shutdown event (must be first) ────────────────────────────────────
shutdown_event = threading.Event()

# ── Processing-cancellation event ────────────────────────────────────────────
# Set this to interrupt the current handle() / AI call loop.
processing_cancel = threading.Event()

try:
    from gui.wake_ui import WekaUI
    ui = WekaUI()
except Exception as e:
    print(f"Graphical UI failed to load ({e}). Falling back to Console UI.")
    class ConsoleUI:
        def __init__(self):
            self._timers: list[threading.Timer] = []

        def idle(self): print("[STATUS] Waiting for wake word...")
        def listening(self): print("[STATUS] Listening...")
        def processing(self): print("[STATUS] Processing...")
        def speaking(self): print("[STATUS] Speaking...")

        def run(self):
            print("Weka Console UI started. Press Ctrl+C to stop.")
            try:
                while not shutdown_event.is_set():
                    time.sleep(0.5)
            except KeyboardInterrupt:
                _handle_shutdown(None, None)

        @property
        def root(self): return self

        def after(self, ms, func):
            def _run_and_cleanup():
                func()
                self._timers = [x for x in self._timers if x.is_alive()]
            t = threading.Timer(ms / 1000, _run_and_cleanup)
            t.daemon = True
            self._timers.append(t)
            t.start()

        def quit(self):
            for t in self._timers:
                try:
                    t.cancel()
                except Exception:
                    pass
            self._timers.clear()
            print("Exiting...")
            # Handled by os._exit(0) in _handle_shutdown

    ui = ConsoleUI()

EXIT_PHRASES = {
    "stop listening",
    "go to sleep",
    "sleep mode",
    "goodbye weka",
    "bye weka",
    "weka sleep",
    "weka go to sleep",
    "good night weka",
    "goodbye mj",
    "bye mj",
    "mj sleep",
}

# Phrases that should cancel an in-progress AI processing call
STOP_PROCESSING_PHRASES = {
    "stop",
    "cancel",
    "stop it",
    "cancel it",
    "stop processing",
    "cancel that",
    "never mind",
    "forget it",
    "abort",
}


def _cancel_processing() -> None:
    """Signal any in-flight AI/handle call to abort ASAP."""
    processing_cancel.set()
    stop_speaking()


def assistant_loop() -> None:
    from config import AI_BACKEND, OLLAMA_HOST, OLLAMA_MODEL
    from core.ollama_brain import check_ollama_connection

    time.sleep(0.5)

    if AI_BACKEND == "ollama":
        print(f"Checking Ollama connection for model {OLLAMA_MODEL}...")
        if not check_ollama_connection():
            print(f"Warning: Could not connect to Ollama or model '{OLLAMA_MODEL}' not found.")
            print(f"Hint: Start Ollama and ensure model exists: ollama pull {OLLAMA_MODEL}")
            print(f"Configured host: {OLLAMA_HOST}")
            speak(
                f"Warning. I cannot reach Ollama at {OLLAMA_HOST}, "
                f"or the model {OLLAMA_MODEL} is missing."
            )
        else:
            print("Ollama connection verified.")

    speak("Weka is ready.")
    ui.idle()

    while not shutdown_event.is_set():
        try:
            if detect_wake_word():
                if shutdown_event.is_set():
                    break
                speak("Yes, I am listening.")
                ui.listening()

                consecutive_empty = 0
                while not shutdown_event.is_set():
                    command = listen()

                    # ── Check for shutdown while listening ───────────────
                    if shutdown_event.is_set():
                        break

                    if not command:
                        consecutive_empty += 1
                        if consecutive_empty >= 3:
                            print("No command detected, going idle.")
                            speak("I'm going back to sleep. Say hey Weka when you need help.")
                            ui.idle()
                            break
                        continue

                    consecutive_empty = 0
                    print(f"Command: {command}")

                    # ── Interrupt TTS immediately ─────────────────────────
                    if "stop talking" in command or "be quiet" in command:
                        stop_speaking()
                        ui.listening()
                        continue

                    # ── Cancel in-progress processing ─────────────────────
                    if any(phrase in command for phrase in STOP_PROCESSING_PHRASES):
                        _cancel_processing()
                        speak("Okay, stopping.")
                        ui.listening()
                        continue

                    # ── Close Weka ────────────────────────────────────────
                    if any(phrase in command for phrase in {"close weka", "quit weka", "exit weka", "shut down weka"}):
                        stop_speaking()
                        speak("Shutting down. Goodbye.")
                        from core.tts import wait_until_done
                        wait_until_done()
                        _handle_shutdown(None, None)
                        break

                    # ── Sleep ─────────────────────────────────────────────
                    if any(phrase in command for phrase in EXIT_PHRASES):
                        stop_speaking()
                        speak("Going to sleep. Say hey Weka when you need me.")
                        ui.idle()
                        break

                    # ── Process command in a sub-thread so the mic stays
                    #    alive for a "stop" command during processing ──────
                    ui.processing()
                    processing_cancel.clear()

                    response_holder: list[str] = []
                    error_holder: list[str] = []

                    def _run_handle(cmd: str = command) -> None:
                        try:
                            result = handle(cmd)
                            response_holder.append(result)
                        except Exception as exc:
                            print(f"Handle error: {exc}")
                            error_holder.append("Sorry, I ran into an error processing that.")

                    handle_thread = threading.Thread(target=_run_handle, daemon=True)
                    handle_thread.start()

                    # ── While handle() runs, keep listening for "stop" ───
                    while handle_thread.is_alive() and not shutdown_event.is_set():
                        interrupt_cmd = listen(timeout=2, phrase_time_limit=4)
                        if interrupt_cmd:
                            print(f"Interrupt heard during processing: {interrupt_cmd}")
                            if any(phrase in interrupt_cmd for phrase in STOP_PROCESSING_PHRASES):
                                _cancel_processing()
                                speak("Okay, stopping.")
                                # Give handle_thread a moment to notice cancellation
                                handle_thread.join(timeout=2.0)
                                ui.listening()
                                break
                        if processing_cancel.is_set():
                            break

                    else:
                        # handle_thread finished normally (or shutdown)
                        handle_thread.join(timeout=5.0)

                    if processing_cancel.is_set():
                        processing_cancel.clear()
                        consecutive_empty = 0
                        ui.listening()
                        continue  # Back to listening

                    response = (
                        response_holder[0]
                        if response_holder
                        else (error_holder[0] if error_holder else "Sorry, I did not get a response.")
                    )

                    ui.speaking()
                    speak(response)
                    from core.tts import wait_until_done
                    wait_until_done()
                    ui.listening()

            if not shutdown_event.is_set():
                time.sleep(0.3)
        except Exception as exc:
            print(f"Main loop error: {exc}")
            ui.idle()
            time.sleep(1)


def _handle_shutdown(signum, frame) -> None:
    del signum, frame
    if shutdown_event.is_set():
        return
    print("Shutting down Weka.")
    shutdown_event.set()
    processing_cancel.set()
    # Stop any currently-playing speech, then say goodbye
    stop_speaking()
    speak("Goodbye.")
    # Schedule UI quit on Tk thread (safe from signal handler)
    try:
        ui.root.after(500, _tk_quit)
    except Exception:
        pass
    # Wait for the goodbye to finish before killing the process
    from core.tts import wait_until_done
    wait_until_done(timeout=4.0)
    import os
    os._exit(0)


def _tk_quit() -> None:
    """Must run on the Tk main thread."""
    try:
        ui.root.quit()
    except Exception:
        pass


def _handle_ui_close() -> None:
    """Shutdown path triggered by the GUI close (X) button."""
    if shutdown_event.is_set():
        return
    print("Shutting down Weka.")
    shutdown_event.set()
    processing_cancel.set()
    stop_speaking()
    import os
    os._exit(0)


signal.signal(signal.SIGINT, _handle_shutdown)
if hasattr(signal, "SIGTERM"):
    signal.signal(signal.SIGTERM, _handle_shutdown)

if hasattr(ui, "set_shutdown_hook"):
    try:
        ui.set_shutdown_hook(_handle_ui_close)
    except Exception:
        pass


thread = threading.Thread(target=assistant_loop, daemon=True)
thread.start()

ui.run()
