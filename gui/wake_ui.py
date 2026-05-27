# gui/wake_ui.py
import tkinter as tk
import customtkinter as ctk


class WekaUI:
    """Thread-safe UI wrapper. All widget changes are scheduled on the main Tk loop."""

    def __init__(self):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.root = ctk.CTk()
        self.root.title("WEKA AI")
        self.root.resizable(False, False)

        _w, _h = 500, 520
        _x = (self.root.winfo_screenwidth() // 2) - (_w // 2)
        _y = (self.root.winfo_screenheight() // 2) - (_h // 2)
        self.root.geometry(f"{_w}x{_h}+{_x}+{_y}")

        # ── Title labels ──────────────────────────────────────────────────
        self.label = ctk.CTkLabel(self.root, text="WEKA AI", font=("Arial", 32, "bold"))
        self.label.pack(pady=(24, 0))

        self.subtitle = ctk.CTkLabel(self.root, text="AI Voice Assistant", font=("Arial", 14))
        self.subtitle.pack(pady=(0, 4))

        # ── Canvas (mic animation) ────────────────────────────────────────
        self.canvas = tk.Canvas(
            self.root,
            width=220,
            height=220,
            bg="#1a1a2e",
            highlightthickness=0,
        )
        self.canvas.pack(pady=16)

        icon_loaded = False
        try:
            from PIL import Image, ImageTk
            import os
            icon_path = os.path.join(os.path.dirname(__file__), "..", "assets", "mic.png")
            if os.path.exists(icon_path) and os.path.getsize(icon_path) > 0:
                img = Image.open(icon_path).resize((100, 100))
                self.mic_img = ImageTk.PhotoImage(img, master=self.root)
                self.canvas.create_image(110, 110, image=self.mic_img)
                self.canvas.image = self.mic_img
                icon_loaded = True
        except Exception as e:
            print(f"Could not load mic icon: {e}")

        if not icon_loaded:
            self._draw_fallback_mic()

        self.circle = self.canvas.create_oval(35, 35, 185, 185, outline="#3B8BEB", width=5)

        # ── Status labels ─────────────────────────────────────────────────
        self.status = ctk.CTkLabel(self.root, text="Initialising...", font=("Arial", 17))
        self.status.pack(pady=6)

        self.status_hint = ctk.CTkLabel(
            self.root, text="", font=("Arial", 12), text_color="#B8C0CC"
        )
        self.status_hint.pack(pady=(0, 6))



        # ── Animation state ───────────────────────────────────────────────
        self._anim_job = None
        self._anim_step = 0
        self._anim_color = "#3B8BEB"
        self._anim_running = False
        self._closed = False
        self._shutdown_hook = None

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── Hook setters ──────────────────────────────────────────────────────

    def set_shutdown_hook(self, hook) -> None:
        self._shutdown_hook = hook

    # ── Internal helpers ──────────────────────────────────────────────────

    def _draw_fallback_mic(self) -> None:
        color = "#3B8BEB"
        self.canvas.create_oval(86, 66, 134, 126, outline=color, width=4)
        self.canvas.create_rectangle(90, 96, 130, 144, outline=color, width=4)
        self.canvas.create_arc(74, 92, 146, 164, style=tk.ARC, outline=color, width=4, start=200, extent=140)
        self.canvas.create_line(110, 146, 110, 170, fill=color, width=4)
        self.canvas.create_line(90, 170, 130, 170, fill=color, width=4)

    def _is_alive(self) -> bool:
        if self._closed:
            return False
        try:
            return bool(self.root.winfo_exists())
        except Exception:
            return False

    def _safe_call(self, callback) -> None:
        if not self._is_alive():
            return
        try:
            callback()
        except tk.TclError:
            pass
        except Exception:
            pass

    def _schedule(self, callback) -> None:
        """Schedule callback on the Tk thread via after(0) — preserves ordering."""
        if not self._is_alive():
            return
        try:
            self.root.after(0, lambda: self._safe_call(callback))
        except tk.TclError:
            pass

    # ── Public state setters (thread-safe) ───────────────────────────────

    def idle(self) -> None:
        self._schedule(self._set_idle)

    def listening(self) -> None:
        self._schedule(self._set_listening)

    def processing(self) -> None:
        self._schedule(self._set_processing)

    def speaking(self) -> None:
        self._schedule(self._set_speaking)

    # ── State implementations (run on Tk thread) ─────────────────────────

    def _set_idle(self) -> None:
        if not self._is_alive():
            return
        self._stop_anim()
        self.status.configure(text="Waiting for wake word...")
        self.status_hint.configure(text="Say: hey Weka, hello Weka, or hey MJ")
        self.canvas.itemconfig(self.circle, outline="#3B8BEB")
        self.canvas.coords(self.circle, 35, 35, 185, 185)


    def _set_listening(self) -> None:
        if not self._is_alive():
            return
        self.status.configure(text="Listening...")
        self.status_hint.configure(text="Speak now — e.g. 'weather in Mumbai'")
        self._start_anim("#00C853")


    def _set_processing(self) -> None:
        if not self._is_alive():
            return
        self._stop_anim()
        self.status.configure(text="Processing...")
        self.status_hint.configure(text="Say 'stop' to cancel")
        self.canvas.itemconfig(self.circle, outline="#FF9800")
        self.canvas.coords(self.circle, 35, 35, 185, 185)


    def _set_speaking(self) -> None:
        if not self._is_alive():
            return
        self._stop_anim()
        self.status.configure(text="Speaking...")
        self.status_hint.configure(text="Say 'stop talking' to interrupt")
        self.canvas.itemconfig(self.circle, outline="#F44336")
        self.canvas.coords(self.circle, 35, 35, 185, 185)


    # ── Animation ─────────────────────────────────────────────────────────

    def _start_anim(self, color: str) -> None:
        self._stop_anim()
        self._anim_color = color
        self._anim_step = 0
        self._anim_running = True
        self._anim_tick()

    def _stop_anim(self) -> None:
        self._anim_running = False
        if self._anim_job is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except tk.TclError:
                pass
            self._anim_job = None

    def _anim_tick(self) -> None:
        if not self._anim_running or not self._is_alive():
            return
        half_period = 15
        tick = self._anim_step % (half_period * 2)
        delta = tick if tick < half_period else (half_period * 2 - tick)
        inset = 35 + delta
        outset = 185 - delta
        self.canvas.coords(self.circle, inset, inset, outset, outset)
        self.canvas.itemconfig(self.circle, outline=self._anim_color)
        self._anim_step += 1
        try:
            self._anim_job = self.root.after(30, self._anim_tick)
        except tk.TclError:
            self._anim_job = None

    # ── Event handlers ────────────────────────────────────────────────────



    def _on_close(self) -> None:
        """Handle the window X-button: clean shutdown, no double-destroy."""
        if self._closed:
            return
        self._closed = True
        self._stop_anim()
        try:
            if callable(self._shutdown_hook):
                self._shutdown_hook()
        except Exception:
            pass
        # Only quit the mainloop — do NOT call destroy() here.
        # destroy() after quit() raises TclError in several Tk versions.
        try:
            self.root.quit()
        except Exception:
            pass

    def run(self) -> None:
        self.root.mainloop()
        # After mainloop returns, destroy safely
        try:
            self.root.destroy()
        except Exception:
            pass

