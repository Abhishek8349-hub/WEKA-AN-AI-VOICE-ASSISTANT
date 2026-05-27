import datetime
import ctypes
import os
import platform
import re
import subprocess
import time
import urllib.parse
import webbrowser

from config import DEFAULT_CITY
from core.app_control import close_desktop_app, handle_app_task, open_desktop_app
from core.alarms import handle_alarm_command
from core.brain import ask_ai
from core.memory import recall, remember
from core.news import get_news
from core.weather import get_weather

try:
    import wikipedia
except Exception:
    wikipedia = None

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"


def open_app(app_name: str) -> str:
    return open_desktop_app(app_name)


def close_app(app_name: str) -> str:
    return close_desktop_app(app_name)


_WIKI_PREFIX_RE = re.compile(
    r"^(who (is|was|are)|what (is|are)|where (is|was)|when is|tell me about)\s+",
    re.IGNORECASE,
)

# Siri-like open/close app phrase patterns
_OPEN_APP_RE = re.compile(
    r"^(?:open|launch|start|run)\s+(?:the\s+|app\s+|application\s+)?(.+)$", re.IGNORECASE
)
_CLOSE_APP_RE = re.compile(
    r"^(?:close|exit|quit|shut(?:\s+down)?|kill|stop|terminate)\s+(?:the\s+|app\s+|application\s+)?(.+)$",
    re.IGNORECASE,
)


def _wiki_search(raw_query: str) -> str:
    if wikipedia is None:
        return "Wikipedia module is not installed. Run: pip install wikipedia"

    query = _WIKI_PREFIX_RE.sub("", raw_query.strip()).strip()

    if not query:
        return "Please tell me what to search on Wikipedia."

    try:
        return wikipedia.summary(query, sentences=2, auto_suggest=False)
    except wikipedia.exceptions.PageError:
        try:
            results = wikipedia.search(query, results=1)
            if results:
                return wikipedia.summary(results[0], sentences=2, auto_suggest=True)
        except Exception:
            pass
        return f"Sorry, I could not find information about {query}."
    except wikipedia.exceptions.DisambiguationError as e:
        try:
            summary = wikipedia.summary(e.options[0], sentences=2, auto_suggest=False)
            return f"'{query}' could mean several things. Here's the most common one: {summary}"
        except Exception:
            top = ", ".join(e.options[:3])
            return f"'{query}' is ambiguous. Did you mean: {top}?"
    except Exception as exc:
        return f"Sorry, I couldn't find information about {query}: {exc}"


def _send_whatsapp(command: str) -> str:
    try:
        parsed = _extract_whatsapp_chat_and_message(command)
        if parsed is not None:
            chat_name, message = parsed
            return _send_whatsapp_to_chat_name(chat_name, message)

        initial_name = _extract_name_from_whatsapp_command(command)
        return _start_whatsapp_flow(initial_name)
    except Exception as exc:
        return f"Failed to send message: {exc}"


def _shutdown_system() -> str:
    """Cross-platform shutdown."""
    try:
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/s", "/t", "5"], check=False)
        elif IS_MAC:
            subprocess.run(["sudo", "shutdown", "-h", "+0"], check=False)
        elif IS_LINUX:
            subprocess.run(["shutdown", "-h", "now"], check=False)
        else:
            return "Shutdown is not supported on this operating system."
        return "Shutting down in a few seconds."
    except Exception as exc:
        return f"Could not initiate shutdown: {exc}"


def _restart_system() -> str:
    """Cross-platform restart."""
    try:
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/r", "/t", "5"], check=False)
        elif IS_MAC:
            subprocess.run(["sudo", "shutdown", "-r", "+0"], check=False)
        elif IS_LINUX:
            subprocess.run(["shutdown", "-r", "now"], check=False)
        else:
            return "Restart is not supported on this operating system."
        return "Restarting in a few seconds."
    except Exception as exc:
        return f"Could not initiate restart: {exc}"


def _lock_screen() -> str:
    """Cross-platform screen lock."""
    try:
        if IS_WINDOWS:
            subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
        elif IS_MAC:
            subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to keystroke "q" using {command down, control down}'],
                check=False,
            )
        elif IS_LINUX:
            locked = False
            for cmd in [["gnome-screensaver-command", "--lock"], ["xdg-screensaver", "lock"], ["loginctl", "lock-session"]]:
                result = subprocess.run(cmd, capture_output=True)
                if result.returncode == 0:
                    locked = True
                    break
            if not locked:
                return "Could not lock screen. No compatible screen locker found."
        else:
            return "Screen lock is not supported on this operating system."
        return "Locking the screen."
    except Exception as exc:
        return f"Could not lock screen: {exc}"


def _sleep_system() -> str:
    """Cross-platform sleep/suspend."""
    try:
        if IS_WINDOWS:
            for cmd in (
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Add-Type -AssemblyName System.Windows.Forms; "
                    "[System.Windows.Forms.Application]::SetSuspendState('Suspend',$false,$false)",
                ],
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            ):
                result = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if result.returncode == 0:
                    return "Putting your computer to sleep."
            return "Could not put the system to sleep. Please close apps and try again."
        if IS_MAC:
            subprocess.run(["pmset", "sleepnow"], check=False)
            return "Putting your computer to sleep."
        if IS_LINUX:
            for cmd in (["systemctl", "suspend"], ["loginctl", "suspend"]):
                result = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if result.returncode == 0:
                    return "Putting your computer to sleep."
            return "Could not put the system to sleep on this Linux setup."
        return "Sleep is not supported on this operating system."
    except Exception as exc:
        return f"Could not put system to sleep: {exc}"


def _hibernate_system() -> str:
    """Cross-platform hibernate."""
    try:
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/h"], check=False)
            return "Hibernating your computer."
        if IS_LINUX:
            for cmd in (["systemctl", "hibernate"], ["loginctl", "hibernate"]):
                result = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if result.returncode == 0:
                    return "Hibernating your computer."
            return "Could not hibernate the system on this Linux setup."
        if IS_MAC:
            return "Hibernate command is not directly supported on macOS from this assistant."
        return "Hibernate is not supported on this operating system."
    except Exception as exc:
        return f"Could not hibernate system: {exc}"


def _sign_out_system() -> str:
    """Cross-platform sign out/log off."""
    try:
        if IS_WINDOWS:
            subprocess.run(["shutdown", "/l"], check=False)
            return "Signing out now."
        if IS_MAC:
            subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to log out'],
                check=False,
            )
            return "Signing out now."
        if IS_LINUX:
            for cmd in (
                ["gnome-session-quit", "--logout", "--no-prompt"],
                ["loginctl", "terminate-user", os.getenv("USER", "")],
            ):
                result = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if result.returncode == 0:
                    return "Signing out now."
            return "Could not sign out from this Linux session."
        return "Sign out is not supported on this operating system."
    except Exception as exc:
        return f"Could not sign out: {exc}"


def _cancel_power_action() -> str:
    """Cancel pending shutdown/restart when supported."""
    try:
        if IS_WINDOWS:
            result = subprocess.run(["shutdown", "/a"], capture_output=True, text=True, check=False)
            if result.returncode == 0:
                return "Cancelled scheduled shutdown or restart."
            return "No pending shutdown or restart was scheduled."
        if IS_MAC:
            result = subprocess.run(["pkill", "-f", "shutdown"], capture_output=True, text=True, check=False)
            if result.returncode == 0:
                return "Cancelled scheduled shutdown."
            return "No scheduled shutdown was found."
        if IS_LINUX:
            result = subprocess.run(["shutdown", "-c"], capture_output=True, text=True, check=False)
            if result.returncode == 0:
                return "Cancelled scheduled shutdown."
            return "No scheduled shutdown was found."
        return "Cancel shutdown is not supported on this operating system."
    except Exception as exc:
        return f"Could not cancel pending power action: {exc}"


def _open_system_utility(command: str) -> str | None:
    text = command.strip().lower()
    if not (text.startswith("open ") or text.startswith("launch ")):
        return None

    utilities_windows: list[tuple[set[str], list[str], str]] = [
        ({"task manager"}, ["taskmgr"], "Opening Task Manager."),
        ({"settings", "windows settings"}, ["cmd", "/c", "start", "", "ms-settings:"], "Opening Settings."),
        ({"control panel"}, ["control"], "Opening Control Panel."),
        ({"device manager"}, ["devmgmt.msc"], "Opening Device Manager."),
        ({"services", "services manager"}, ["services.msc"], "Opening Services."),
        ({"system information", "system info"}, ["msinfo32"], "Opening System Information."),
        ({"command prompt", "cmd"}, ["cmd"], "Opening Command Prompt."),
        ({"powershell", "power shell"}, ["powershell"], "Opening PowerShell."),
        ({"file explorer", "explorer"}, ["explorer"], "Opening File Explorer."),
    ]
    utilities_mac: list[tuple[set[str], list[str], str]] = [
        ({"activity monitor"}, ["open", "-a", "Activity Monitor"], "Opening Activity Monitor."),
        ({"system settings", "settings"}, ["open", "-a", "System Settings"], "Opening System Settings."),
        ({"terminal"}, ["open", "-a", "Terminal"], "Opening Terminal."),
        ({"finder"}, ["open", "."], "Opening Finder."),
    ]
    utilities_linux: list[tuple[set[str], list[str], str]] = [
        ({"system monitor", "task manager"}, ["gnome-system-monitor"], "Opening System Monitor."),
        ({"terminal"}, ["x-terminal-emulator"], "Opening Terminal."),
        ({"files", "file manager"}, ["xdg-open", "."], "Opening file manager."),
        ({"settings"}, ["gnome-control-center"], "Opening Settings."),
    ]

    if IS_WINDOWS:
        table = utilities_windows
    elif IS_MAC:
        table = utilities_mac
    elif IS_LINUX:
        table = utilities_linux
    else:
        return None

    for aliases, cmd, reply in table:
        if any(text == f"open {alias}" or text == f"launch {alias}" for alias in aliases):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return reply
            except Exception as exc:
                return f"Could not open that system utility: {exc}"
    return None


def _contains_any(text: str, phrases: set[str]) -> bool:
    return any(phrase in text for phrase in phrases)


def _handle_os_command(command: str) -> str | None:
    text = command.strip().lower()

    if _contains_any(text, {"cancel shutdown", "abort shutdown", "stop shutdown", "cancel restart", "abort restart"}):
        return _cancel_power_action()

    if _contains_any(text, {"shutdown", "shut down"}) and _contains_any(text, {"system", "computer", "pc", "desktop", "laptop"}):
        return _shutdown_system()
    if text in {"shutdown", "shut down"}:
        return _shutdown_system()

    if _contains_any(text, {"restart", "reboot"}) and _contains_any(text, {"system", "computer", "pc", "desktop", "laptop"}):
        return _restart_system()
    if text in {"restart", "reboot"}:
        return _restart_system()

    if _contains_any(text, {"lock screen", "lock computer", "lock desktop", "lock the screen"}):
        return _lock_screen()

    if _contains_any(text, {"sleep system", "sleep computer", "sleep pc", "sleep desktop", "sleep laptop", "put computer to sleep", "suspend system"}):
        return _sleep_system()
    if text == "sleep":
        return _sleep_system()

    if _contains_any(text, {"hibernate system", "hibernate computer", "hibernate pc", "hibernate desktop", "hibernate laptop"}):
        return _hibernate_system()
    if text == "hibernate":
        return _hibernate_system()

    if _contains_any(text, {"sign out", "sign me out", "log off", "logout", "log out"}):
        return _sign_out_system()

    if text in {"system commands", "os commands", "what os commands can you do"}:
        return (
            "You can ask me to shutdown, restart, sleep, hibernate, lock screen, sign out, cancel shutdown, "
            "or open system utilities like task manager, settings, control panel, device manager, services, cmd, or powershell."
        )

    utility_response = _open_system_utility(text)
    if utility_response is not None:
        return utility_response
    return None


_TIME_RE = re.compile(r"\btime\b")
_DATE_RE = re.compile(r"\b(date|day is|today|what day)\b")
_WIKI_RE = re.compile(r"\b(who is|who was|what is|what are|where is|where was|when is|tell me about)\b")
_OPEN_FOLDER_RE = re.compile(r"\bopen folder\s+(.+)$", flags=re.IGNORECASE)
_SEARCH_RE = re.compile(
    r"\bsearch(?:\s+for)?\s+(?!(?:weather|news|wikipedia|alarm|volume)\b)(.+)$",
    flags=re.IGNORECASE,
)
_WEATHER_CITY_RE = re.compile(
    r"\bweather\b.*?\b(?:in|of|for)\b\s+(.+?)(?:\s+(?:today|now|currently|please|right now))?\s*$",
    flags=re.IGNORECASE,
)
_POLITE_PREFIX_RE = re.compile(
    r"^(?:hey\s+weka[, ]*|weka[, ]*|please\s+|can you\s+|could you\s+|would you\s+|will you\s+)+",
    flags=re.IGNORECASE,
)
_NEWS_NOISE_RE = re.compile(
    r"\b(news|headlines?|about|latest|give me|tell me|show me|the|top)\b",
    flags=re.IGNORECASE,
)
_NEWS_EXTRA_NOISE_RE = re.compile(
    r"\b(today|today's|todays|a|an|please)\b",
    flags=re.IGNORECASE,
)
_SPOTIFY_ON_RE = re.compile(r"^(.*?)\s+on\s+spotify$", flags=re.IGNORECASE)
_SPOTIFY_RANDOM_RE = re.compile(r"^(.+?)\s+randomly$", flags=re.IGNORECASE)
_SPOTIFY_STOPWORDS = {
    "news",
    "weather",
    "date",
    "time",
    "shutdown",
    "restart",
    "open",
    "close",
    "search",
}
_SPOTIFY_CONTROL_PATTERNS: list[tuple[set[str], str]] = [
    ({"pause music", "pause song", "pause spotify", "pause the song"}, "pause"),
    ({"resume music", "resume song", "resume spotify", "continue music", "play music"}, "resume"),
    ({"next song", "next track", "skip song", "skip track", "spotify next"}, "next"),
    ({"previous song", "previous track", "last song", "spotify previous", "back song"}, "previous"),
    ({"stop music", "stop song", "stop spotify", "spotify stop"}, "stop"),
    ({"shuffle on", "turn on shuffle", "enable shuffle", "spotify shuffle"}, "shuffle"),
]
_VOLUME_STEP_PERCENT = 2
_VOLUME_MAX_STEPS = 50
_volume_level_percent = 50
_volume_before_mute_percent = 40
_CONTACT_SAVE_RE = re.compile(
    r"\b(?:add|save|remember)\s+contact\s+([a-z0-9 ]+?)\s+(?:as|is|number is)\s+([+\d][\d\s\-]{6,})\b",
    flags=re.IGNORECASE,
)
_CONTACT_SEND_RE = re.compile(
    r"\b(?:send(?: a)?(?: whatsapp)? message)\s+to\s+([a-z0-9 ]+?)\s+(?:saying|that says|with text|:)\s+(.+)$",
    flags=re.IGNORECASE,
)
_CONTACT_SEND_ALT_RE = re.compile(
    r"\bsend\s+whatsapp\s+to\s+([a-z0-9 ]+?)\s+(?:saying|that says|with text|:)\s+(.+)$",
    flags=re.IGNORECASE,
)
_CONTACT_CHAT_ONLY_RE = re.compile(
    r"\b(?:send(?: a)?(?: whatsapp)? message)\s+to\s+(.+?)\s+on\s+whatsapp\s*$",
    flags=re.IGNORECASE,
)
_WHATSAPP_CHAT_DIRECT_PATTERNS = [
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+whatsapp)?\s+message\s+(?P<message>.+?)\s+to\s+(?P<chat>.+?)\s+on\s+whatsapp\s*$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+message)?\s+on\s+whatsapp\s+to\s+(?P<chat>.+?)\s*[:,]\s*(?P<message>.+)$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+whatsapp)?(?:\s+message)?\s+to\s+(?P<chat>.+?)\s+on\s+whatsapp\s*[:,]\s*(?P<message>.+)$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+whatsapp)?(?:\s+message)?\s+to\s+(?P<chat>.+?)\s+(?:saying|that says|with text|:)\s*(?P<message>.+)$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+message)?\s+on\s+whatsapp\s+to\s+(?P<chat>.+?)\s+(?P<message>(?:call|text|ping|tell|ask|say|inform|remind|please|i|we|you|can|could|will|come|meet|hi|hello|hey|ok|okay|thanks|thank)\b.+)$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?(?:\s+whatsapp)?(?:\s+message)?\s+to\s+(?P<chat>.+?)\s+on\s+whatsapp\s+(?P<message>(?:call|text|ping|tell|ask|say|inform|remind|please|i|we|you|can|could|will|come|meet|hi|hello|hey|ok|okay|thanks|thank)\b.+)$",
        flags=re.IGNORECASE,
    ),
    re.compile(
        r"\bsend(?:\s+a)?\s+whatsapp(?:\s+message)?\s+to\s+(?P<chat>.+?)\s+(?P<message>(?:call|text|ping|tell|ask|say|inform|remind|please|i|we|you|can|could|will|come|meet)\b.+)$",
        flags=re.IGNORECASE,
    ),
]
_PENDING_WHATSAPP_TIMEOUT_SECONDS = 180
_PENDING_CANCEL_PHRASES = {
    "cancel",
    "cancel it",
    "never mind",
    "nevermind",
    "stop",
    "stop it",
    "leave it",
}
_WHATSAPP_CONFIRM_YES = {
    "yes",
    "send",
    "confirm",
    "correct",
    "right",
    "ok",
    "okay",
    "ok send",
    "okay send",
    "yes send",
    "confirm send",
    "okey send",
}
_WHATSAPP_CONFIRM_NO = {"no", "don't send", "dont send", "do not", "cancel", "wrong", "change"}
_pending_whatsapp: dict[str, object] | None = None
_ACTION_INTENT_HINTS = {
    "open",
    "close",
    "launch",
    "start",
    "stop",
    "search",
    "play",
    "pause",
    "resume",
    "send",
    "set",
    "turn",
    "increase",
    "decrease",
    "mute",
    "unmute",
    "lock",
    "shutdown",
    "restart",
    "reboot",
    "sleep",
    "hibernate",
    "sign",
    "log",
    "list",
    "show",
    "call",
}


def _normalize_whatsapp_aliases(text: str) -> str:
    # Speech-to-text often returns these variants for "WhatsApp".
    normalized = re.sub(r"\bwhat'?s\s+app\b", "whatsapp", text, flags=re.IGNORECASE)
    normalized = re.sub(r"\bwhats\s+app\b", "whatsapp", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bwats\s*app\b", "whatsapp", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bwatsapp\b", "whatsapp", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\bwhatsup\b", "whatsapp", normalized, flags=re.IGNORECASE)
    return normalized


def _normalise_phone(number: str) -> str:
    number = number.strip()
    cleaned = re.sub(r"[^\d+]", "", number)
    if cleaned.startswith("+"):
        digits = re.sub(r"\D", "", cleaned[1:])
        if len(digits) < 8:
            return ""
        return f"+{digits}"
    digits_only = re.sub(r"\D", "", cleaned)
    if len(digits_only) == 10:
        return f"+91{digits_only}"
    if len(digits_only) >= 11:
        return f"+{digits_only}"
    return ""


def _normalise_contact_name(name: str) -> str:
    normalised = " ".join(name.lower().strip().split())
    # Strip common fillers/prefixes specifically for WhatsApp intent extraction
    prefixes = ("a ", "an ", "the ", "to ", "message to ", "send to ", "tell ")
    for prefix in prefixes:
        if normalised.startswith(prefix):
            normalised = normalised[len(prefix):].strip()
    # Also strip "on whatsapp" if it got leaked in
    normalised = re.sub(r"\s+on\s+whatsapp\s*$", "", normalised, flags=re.IGNORECASE).strip()
    return normalised


def _get_contacts() -> dict[str, str]:
    contacts = recall("contacts")
    if not isinstance(contacts, dict):
        return {}

    cleaned: dict[str, str] = {}
    dirty = False
    for raw_name, raw_number in contacts.items():
        name = _normalise_contact_name(str(raw_name))
        number = _normalise_phone(str(raw_number))
        if name and number:
            cleaned[name] = number
        else:
            dirty = True

    if dirty:
        remember("contacts", cleaned)
    return cleaned


def _save_contact(name: str, number: str) -> str:
    contact_name = _normalise_contact_name(name)
    if not contact_name:
        return "Please provide a contact name."
    normalised_number = _normalise_phone(number)
    if not normalised_number:
        return "That phone number looks invalid. Please include country code, like +919876543210."
    contacts = _get_contacts()
    contacts[contact_name] = normalised_number
    remember("contacts", contacts)
    return f"Saved contact {contact_name}."


def _list_contacts() -> str:
    contacts = _get_contacts()
    if not contacts:
        return "Your contact list is empty. Say: add contact Rahul as +919876543210."
    pairs = [f"{name}: {number}" for name, number in sorted(contacts.items())]
    return "Saved contacts are: " + " | ".join(pairs)


def _resolve_contact_number(name: str) -> str:
    contacts = _get_contacts()
    target = _normalise_contact_name(name)
    if not target:
        return ""

    exact = contacts.get(target, "")
    if exact:
        return exact

    # Fuzzy fallback so "tata ji" can still match saved names like "tata ji home".
    for saved_name, number in contacts.items():
        if target in saved_name or saved_name in target:
            return number

    return ""


def _start_whatsapp_flow(initial_name: str = "") -> str:
    global _pending_whatsapp
    suggested_name = _normalise_contact_name(initial_name.strip())
    if suggested_name:
        _pending_whatsapp = {
            "stage": "awaiting_message",
            "chat_name": suggested_name,
            "suggested_name": suggested_name,
            "created_at": time.time(),
        }
        return f"Okay, what message should I send to {suggested_name}?"

    _pending_whatsapp = {
        "stage": "awaiting_name",
        "suggested_name": suggested_name,
        "created_at": time.time(),
    }
    return "Whom should I send the WhatsApp message to?"


def _extract_whatsapp_with_ai(command: str) -> tuple[str, str] | None:
    """Use AI to extract name and message when regex fails."""
    try:
        from core.brain import ask_ai
        prompt = (
            f"Extract the contact name and the message from this WhatsApp command: '{command}'\n"
            "Return ONLY a JSON object with 'name' and 'message' keys. "
            "If a field is missing, use an empty string. "
            "Example: {'name': 'Tata Ji', 'message': 'Hello there'}"
        )
        response = ask_ai(prompt, skip_history=True)
        # Find JSON in the response
        import json
        match = re.search(r'\{.*\}', response, re.DOTALL)
        if match:
            data = json.loads(match.group(0))
            name = data.get("name", "").strip()
            message = data.get("message", "").strip()
            if name:
                return name, message
    except Exception:
        pass
    return None


def _extract_name_from_whatsapp_command(command: str) -> str:
    direct = _extract_whatsapp_chat_and_message(command)
    if direct is not None:
        return direct[0]

    # Handle shorthand: "whatsapp Rahul" or "whatsapp to Rahul"
    shorthand = re.search(
        r"^whatsapp\s+(?:to\s+)?(.+?)(?:\s+on\s+whatsapp)?$",
        command.strip(),
        flags=re.IGNORECASE,
    )
    if shorthand:
        return shorthand.group(1).strip()

    match = _CONTACT_CHAT_ONLY_RE.search(command)
    if match:
        return match.group(1).strip()
    match = _CONTACT_SEND_RE.search(command) or _CONTACT_SEND_ALT_RE.search(command)
    if match:
        return match.group(1).strip()
    loose_target = re.search(
        r"\bsend(?:\s+a)?(?:\s+whatsapp)?(?:\s+message)?\s+to\s+(.+?)(?:\s+on\s+whatsapp)?\s*$",
        command,
        flags=re.IGNORECASE,
    )
    if loose_target:
        return loose_target.group(1).strip()

    # Handle "on whatsapp to [name]"
    on_whatsapp_to = re.search(
        r"\bsend(?:\s+a)?(?:\s+message)?\s+on\s+whatsapp\s+to\s+(.+?)\s*$",
        command,
        flags=re.IGNORECASE,
    )
    if on_whatsapp_to:
        return on_whatsapp_to.group(1).strip()

    # Fallback to AI extraction if it looks like a WhatsApp intent but regexes failed
    if "whatsapp" in command.lower() and "send" in command.lower():
        ai_res = _extract_whatsapp_with_ai(command)
        if ai_res:
            return ai_res[0]

    return ""


def _is_whatsapp_send_intent(command: str) -> bool:
    text = command.strip().lower()
    if "whatsapp" not in text:
        return False
    if "send" in text:
        return True
    if text.startswith("whatsapp"):
        return True
    return False


def _extract_whatsapp_chat_and_message(command: str) -> tuple[str, str] | None:
    def _extract_heuristic_tail() -> tuple[str, str] | None:
        # Handle natural phrasing like:
        # "send a message on whatsapp to abhishek pawar hello"
        # where there's no explicit ":" or "saying".
        tail_match = re.search(
            r"\bsend(?:\s+a)?(?:\s+message)?\s+on\s+whatsapp\s+to\s+(.+)$",
            command,
            flags=re.IGNORECASE,
        )
        if not tail_match:
            return None

        tail = tail_match.group(1).strip()
        if not tail:
            return None

        # First, respect explicit separators if present.
        explicit = re.match(
            r"(.+?)\s*(?:[:,]|\s+(?:saying|that says|with text)\s+)\s*(.+)$",
            tail,
            flags=re.IGNORECASE,
        )
        if explicit:
            chat_guess = explicit.group(1).strip()
            message_guess = explicit.group(2).strip()
            if chat_guess and message_guess:
                return chat_guess, message_guess

        words = tail.split()
        if len(words) < 3:
            return None

        # If the last token looks like a short greeting/message, treat it as message.
        short_messages = {"hi", "hello", "hey", "ok", "okay", "thanks", "thank", "yo", "hii"}
        if words[-1].lower() in short_messages:
            chat_guess = " ".join(words[:-1]).strip()
            message_guess = words[-1].strip()
            if chat_guess and message_guess:
                return chat_guess, message_guess
        return None

    # First try regex patterns
    for pattern in _WHATSAPP_CHAT_DIRECT_PATTERNS:
        match = pattern.search(command)
        if not match:
            continue
        chat_name = match.group("chat").strip()
        message = match.group("message").strip()
        chat_name = re.sub(r"\s+on\s+whatsapp\s*$", "", chat_name, flags=re.IGNORECASE).strip()
        chat_name = chat_name.strip("\"'")
        message = message.strip("\"'")
        if chat_name and message:
            return chat_name, message

    heuristic = _extract_heuristic_tail()
    if heuristic is not None:
        return heuristic

    # Fallback to AI
    return _extract_whatsapp_with_ai(command)


def _send_whatsapp_chat_direct(command: str) -> str | None:
    parsed = _extract_whatsapp_chat_and_message(command)
    if parsed is None:
        return None
    chat_name, message = parsed
    return _send_whatsapp_to_chat_name(chat_name, message)


def _escape_sendkeys_text(text: str) -> str:
    escaped = text.replace("'", "''")
    replacements = {
        "+": "{+}",
        "^": "{^}",
        "%": "{%}",
        "~": "{~}",
        "(": "{(}",
        ")": "{)}",
        "[": "{[}",
        "]": "{]}",
        "{": "{{}",
        "}": "{}}",
    }
    return "".join(replacements.get(ch, ch) for ch in escaped)


def _escape_ps_single_quote(text: str) -> str:
    return text.replace("'", "''")


def _log_wa_debug(message: str) -> None:
    try:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open("debug.log", "a", encoding="utf-8") as log_file:
            log_file.write(f"[{ts}] [WA] {message}\n")
    except Exception:
        pass


def _tap_whatsapp_send_shortcut_windows() -> bool:
    """Try common send shortcuts once chat and message box are already focused."""
    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$proc = Get-Process WhatsApp -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1; "
        "$active = $false; "
        "if ($proc) { $active = $ws.AppActivate($proc.Id); } "
        "if (-not $active) { $active = $ws.AppActivate('WhatsApp'); } "
        "if (-not $active) { exit 3; } "
        "Start-Sleep -Milliseconds 300; "
        "$ws.SendKeys('{ENTER}'); "
        "Start-Sleep -Milliseconds 300; "
        "$ws.SendKeys('^~'); "
        "exit 0;"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            _log_wa_debug(
                f"send_shortcut_failed returncode={result.returncode} stderr='{(result.stderr or '').strip()[:300]}'"
            )
            return False
        _log_wa_debug("send_shortcut_ok returncode=0")
        return True
    except Exception as exc:
        _log_wa_debug(f"send_shortcut_exception err='{exc}'")
        return False


def _send_whatsapp_to_number_windows(number: str, message: str) -> str:
    normalised_number = _normalise_phone(number)
    if not normalised_number:
        return "That phone number looks invalid. Please include country code, like +919876543210."

    digits = re.sub(r"\D", "", normalised_number)
    encoded_message = urllib.parse.quote(message.strip())
    deep_link = f"whatsapp://send?phone={digits}&text={encoded_message}"

    try:
        os.startfile(deep_link)  # type: ignore[attr-defined]
    except Exception:
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", deep_link],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            return (
                "I could not open the WhatsApp desktop app. Please install WhatsApp Desktop and sign in, "
                "then try again."
            )

    _log_wa_debug(f"deep_link_opened number='{normalised_number}' msg_len={len(message.strip())}")
    time.sleep(2.2)
    if _tap_whatsapp_send_shortcut_windows():
        return "Message sent on WhatsApp."
    return "I prepared the message in WhatsApp, but could not auto-send. Please press Enter once."


def _send_whatsapp_to_chat_name(chat_name: str, message: str) -> str:
    if not chat_name.strip():
        return "Please tell me the chat name."
    if not message.strip():
        return "Please tell me the message content."

    if not IS_WINDOWS:
        return "Chat-name automation is currently available on Windows."

    # Note: Contact number fallback is disabled per user request to prioritize chat name/search automation.
    # resolved_number = _resolve_contact_number(chat_name)
    # if resolved_number:
    #     _log_wa_debug(f"chat_to_number_fallback chat='{chat_name.strip()}' number='{resolved_number}'")
    #     return _send_whatsapp_to_number_windows(resolved_number, message)

    launch_result = open_app("whatsapp")
    if "could not" in launch_result.lower() or "failed" in launch_result.lower():
        _log_wa_debug(f"launch_failed chat='{chat_name.strip()}' details='{launch_result}'")
        return launch_result

    _log_wa_debug(f"launch_ok chat='{chat_name.strip()}' msg_len={len(message.strip())}")
    safe_chat = _escape_sendkeys_text(_normalise_contact_name(chat_name.strip()))
    safe_message = _escape_sendkeys_text(message.strip())
    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "Start-Sleep -Milliseconds 2500; " # Increased delay for WhatsApp to come to front
        "$proc = Get-Process WhatsApp -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1; "
        "$active = $false; "
        "if ($proc) { $active = $ws.AppActivate($proc.Id); } "
        "if (-not $active) { $active = $ws.AppActivate('WhatsApp'); } "
        "if (-not $active) { Start-Sleep -Milliseconds 1500; $active = $ws.AppActivate('WhatsApp'); } "
        "if (-not $active) { exit 3; } "
        "Start-Sleep -Milliseconds 800; "
        # Search flow
        "$ws.SendKeys('^f'); "
        "Start-Sleep -Milliseconds 500; "
        "$ws.SendKeys('^a'); "
        "Start-Sleep -Milliseconds 100; "
        "$ws.SendKeys('{BACKSPACE}'); "
        "Start-Sleep -Milliseconds 100; "
        f"$ws.SendKeys('{safe_chat}'); "
        "Start-Sleep -Milliseconds 1200; " # Wait for search results
        "$ws.SendKeys('{ENTER}'); "
        "Start-Sleep -Milliseconds 1000; " # Wait for chat to load
        # Ensure we are in the message box
        "$ws.SendKeys('{ESC}'); "
        "Start-Sleep -Milliseconds 300; "
        f"$msg = '{safe_message}'; "
        "Set-Clipboard -Value $msg; "
        "Start-Sleep -Milliseconds 200; "
        "$ws.SendKeys('^v'); "
        "Start-Sleep -Milliseconds 400; "
        "$ws.SendKeys('{ENTER}'); "
        "exit 0;"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            if result.returncode == 3:
                _log_wa_debug("focus_failed returncode=3")
                return "I could not focus WhatsApp window. Please keep WhatsApp visible and try again."
            _log_wa_debug(
                f"automation_failed returncode={result.returncode} stderr='{(result.stderr or '').strip()[:300]}'"
            )
            return "I could not send on WhatsApp due to an automation error. Please try once more."
        _log_wa_debug("automation_ok returncode=0")
        return f"Message sent to {chat_name.strip()} on WhatsApp."
    except Exception as exc:
        _log_wa_debug(f"automation_exception err='{exc}'")
        return f"Could not automate WhatsApp chat send: {exc}"


def _consume_pending_whatsapp_message(command: str) -> str | None:
    global _pending_whatsapp
    if _pending_whatsapp is None:
        return None

    created_at = float(_pending_whatsapp.get("created_at", 0.0))
    if time.time() - created_at > _PENDING_WHATSAPP_TIMEOUT_SECONDS:
        _pending_whatsapp = None
        return None

    cleaned = command.strip()
    # Check for "ok send [instruction text]" and strip it
    if cleaned.lower().startswith("ok send"):
        cleaned = "ok send"

    if cleaned in _PENDING_CANCEL_PHRASES:
        target = str(_pending_whatsapp.get("chat_name") or _pending_whatsapp.get("suggested_name") or "that contact")
        _pending_whatsapp = None
        return f"Okay, cancelled sending message to {target}."

    stage = str(_pending_whatsapp.get("stage", ""))
    if stage == "awaiting_name":
        suggested = str(_pending_whatsapp.get("suggested_name", "")).strip()
        text_norm = cleaned.lower()
        if suggested and text_norm in _WHATSAPP_CONFIRM_YES:
            recipient = suggested
        else:
            recipient = cleaned
        if not recipient.strip():
            return "Please tell me the chat name."
        _pending_whatsapp["chat_name"] = recipient.strip()
        _pending_whatsapp["stage"] = "awaiting_message"
        _pending_whatsapp["created_at"] = time.time()
        return f"What message should I send to {recipient.strip()} on WhatsApp?"

    if stage == "awaiting_message":
        message = cleaned.strip()
        if not message:
            return "Please tell me the message content."
        chat_name = str(_pending_whatsapp.get("chat_name", "")).strip()
        _pending_whatsapp["message"] = message
        _pending_whatsapp["stage"] = "awaiting_confirm"
        _pending_whatsapp["created_at"] = time.time()
        return f"Ready to send '{message}' to {chat_name}? Say yes or no."

    if stage == "awaiting_confirm":
        answer = cleaned.lower()
        if answer in _WHATSAPP_CONFIRM_YES:
            chat_name = str(_pending_whatsapp.get("chat_name", "")).strip()
            message = str(_pending_whatsapp.get("message", "")).strip()
            _pending_whatsapp = None
            # Siri-like behavior: send by chat name directly without forcing number entry.
            return _send_whatsapp_to_chat_name(chat_name, message)
        if answer in _WHATSAPP_CONFIRM_NO:
            chat_name = str(_pending_whatsapp.get("chat_name", "")).strip()
            _pending_whatsapp["stage"] = "awaiting_message"
            _pending_whatsapp["created_at"] = time.time()
            return f"Okay. What message should I send to {chat_name}?"
        return "Please say yes to send, or no to edit."

    _pending_whatsapp = None
    return None




def _send_whatsapp_via_app(number: str, message: str) -> str:
    normalised_number = _normalise_phone(number)
    if not normalised_number:
        return "That phone number looks invalid. Please include country code, like +919876543210."

    digits = re.sub(r"\D", "", normalised_number)
    cleaned_message = message.strip()
    if cleaned_message:
        encoded_message = urllib.parse.quote(cleaned_message)
        deep_link = f"whatsapp://send?phone={digits}&text={encoded_message}"
    else:
        deep_link = f"whatsapp://send?phone={digits}"

    try:
        if IS_WINDOWS:
            try:
                os.startfile(deep_link)
            except OSError:
                subprocess.Popen(
                    ["cmd", "/c", "start", "", deep_link],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        elif IS_MAC:
            subprocess.Popen(["open", deep_link], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif IS_LINUX:
            subprocess.Popen(["xdg-open", deep_link], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return "WhatsApp app control is not supported on this operating system."
        return "Opening WhatsApp app and preparing your message."
    except Exception:
        return (
            "I could not open the WhatsApp desktop app. Please install WhatsApp Desktop and sign in, "
            "then try again."
        )


def _is_news_intent(command: str) -> bool:
    return "news" in command or "headline" in command or "headlines" in command


def _extract_news_topic(command: str) -> str:
    # Remove filler words and common speech-to-text noise from news queries.
    topic_raw = _NEWS_NOISE_RE.sub(" ", command)
    topic_raw = _NEWS_EXTRA_NOISE_RE.sub(" ", topic_raw)
    topic_raw = topic_raw.replace("'s", " ")
    topic = " ".join(topic_raw.split())
    if topic.startswith("in "):
        topic = topic[3:].strip()
    return topic


def _extract_spotify_query(command: str) -> str | None:
    text = command.strip().lower()
    if not text:
        return None

    if text.startswith(("play ", "start ", "put on ")):
        query = text
        for prefix in ("play ", "start ", "put on "):
            if query.startswith(prefix):
                query = query[len(prefix):].strip()
                break

        if query.endswith(" on spotify"):
            query = query[: -len(" on spotify")].strip()

        if query.startswith("any "):
            query = query[4:].strip()
        if query.startswith("a "):
            query = query[2:].strip()

        for noun in ("song ", "music ", "track "):
            if query.startswith(noun):
                query = query[len(noun):].strip()

        if query in {"", "song", "music", "track", "songs", "tracks", "spotify"}:
            return "top hits"
        return query

    match = _SPOTIFY_ON_RE.match(text)
    if match:
        query = " ".join(match.group(1).split()).strip()
        if query:
            return query

    # Voice often drops "play" and keeps "randomly", for example: "electra randomly".
    match = _SPOTIFY_RANDOM_RE.match(text)
    if match:
        candidate = " ".join(match.group(1).split()).strip()
        if (
            candidate
            and len(candidate.split()) <= 8
            and all(stopword not in candidate for stopword in _SPOTIFY_STOPWORDS)
        ):
            return candidate

    return None


def _normalize_command_input(command: str) -> str:
    cleaned = " ".join(command.strip().split())
    if not cleaned:
        return ""
    return _POLITE_PREFIX_RE.sub("", cleaned).strip()


def _looks_like_action_command(command: str) -> bool:
    text = command.strip().lower()
    if not text:
        return False

    if text.startswith(("how ", "why ", "what ", "who ", "where ", "when ", "which ", "tell me about ")):
        return False

    words = text.split()
    if not words:
        return False

    return words[0] in _ACTION_INTENT_HINTS


def _press_media_key_windows(virtual_key: int) -> bool:
    try:
        user32 = ctypes.windll.user32
        key_event = user32.keybd_event
        key_event(virtual_key, 0, 0, 0)
        key_event(virtual_key, 0, 2, 0)
        return True
    except Exception:
        return False


def _focus_spotify_and_sendkeys_windows(keys: str) -> bool:
    ps_script = (
        "$ErrorActionPreference = 'Stop'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$proc = Get-Process Spotify -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1; "
        "$active = $false; "
        "if ($proc) { $active = $ws.AppActivate($proc.Id); } "
        "if (-not $active) { $active = $ws.AppActivate('Spotify'); } "
        "if (-not $active) { exit 3; } "
        "Start-Sleep -Milliseconds 250; "
        f"$ws.SendKeys('{keys}'); "
        "exit 0;"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0
    except Exception:
        return False


def _extract_spotify_control(command: str) -> str | None:
    text = command.strip().lower()
    for phrases, action in _SPOTIFY_CONTROL_PATTERNS:
        if any(phrase in text for phrase in phrases):
            return action
    return None


def _send_volume_key_windows(virtual_key: int, repeats: int = 1, delay_seconds: float = 0.01) -> bool:
    ok = True
    for _ in range(max(1, repeats)):
        if not _press_media_key_windows(virtual_key):
            ok = False
        time.sleep(delay_seconds)
    return ok


def _set_volume_percent_windows(target_percent: int) -> bool:
    bounded = max(0, min(100, int(target_percent)))
    # Reset near minimum first, then step up to desired level.
    _send_volume_key_windows(0xAE, repeats=_VOLUME_MAX_STEPS + 5, delay_seconds=0.004)
    target_steps = round((bounded / 100) * _VOLUME_MAX_STEPS)
    if target_steps > 0:
        _send_volume_key_windows(0xAF, repeats=target_steps, delay_seconds=0.004)
    return True


def _extract_volume_intent(command: str) -> tuple[str, int | None] | None:
    text = command.strip().lower()
    if not text:
        return None

    set_match = re.search(r"\b(?:set|make|keep)?\s*volume(?:\s*(?:to|at))?\s*(\d{1,3})\s*%?\b", text)
    if set_match:
        return ("set", int(set_match.group(1)))

    standalone_percent = re.fullmatch(r"(\d{1,3})\s*%?", text)
    if standalone_percent:
        value = int(standalone_percent.group(1))
        if 0 <= value <= 100:
            return ("set", value)

    if text in {"max volume", "maximum volume", "full volume", "volume max", "volume maximum"}:
        return ("set", 100)
    if text in {"min volume", "minimum volume", "volume zero", "volume 0", "mute volume"}:
        return ("set", 0)

    up_phrases = {"volume up", "increase volume", "turn up volume", "turn volume up", "louder", "sound up"}
    down_phrases = {"volume down", "decrease volume", "turn down volume", "turn volume down", "lower volume", "quieter"}
    if any(phrase in text for phrase in up_phrases):
        return ("up", None)
    if any(phrase in text for phrase in down_phrases):
        return ("down", None)
    if "unmute" in text or "volume on" in text:
        return ("unmute", None)
    if "mute" in text:
        return ("mute", None)

    return None


def _handle_volume_command(action: str, value: int | None = None) -> str:
    global _volume_level_percent, _volume_before_mute_percent

    if not IS_WINDOWS:
        return "Volume controls are currently optimized for Windows."

    if action == "set":
        if value is None:
            return "Please tell me the volume level as a percentage."
        bounded = max(0, min(100, int(value)))
        _set_volume_percent_windows(bounded)
        if bounded > 0:
            _volume_before_mute_percent = bounded
        _volume_level_percent = bounded
        return f"Set volume to {bounded}%."

    if action == "up":
        steps = 6
        _send_volume_key_windows(0xAF, repeats=steps)
        _volume_level_percent = min(100, _volume_level_percent + (steps * _VOLUME_STEP_PERCENT))
        if _volume_level_percent > 0:
            _volume_before_mute_percent = _volume_level_percent
        return "Increased volume."

    if action == "down":
        steps = 6
        _send_volume_key_windows(0xAE, repeats=steps)
        _volume_level_percent = max(0, _volume_level_percent - (steps * _VOLUME_STEP_PERCENT))
        if _volume_level_percent > 0:
            _volume_before_mute_percent = _volume_level_percent
        return "Decreased volume."

    if action == "mute":
        if _volume_level_percent > 0:
            _volume_before_mute_percent = _volume_level_percent
        _set_volume_percent_windows(0)
        _volume_level_percent = 0
        return "Muted volume."

    if action == "unmute":
        target = _volume_before_mute_percent if _volume_before_mute_percent > 0 else 40
        _set_volume_percent_windows(target)
        _volume_level_percent = target
        return f"Restored volume to {target}%."

    return "I could not adjust volume right now."


def _handle_spotify_control(action: str) -> str:
    if IS_WINDOWS:
        media_vk = {
            "pause": 0xB3,
            "resume": 0xB3,
            "next": 0xB0,
            "previous": 0xB1,
            "stop": 0xB2,
        }
        if action in media_vk and _press_media_key_windows(media_vk[action]):
            replies = {
                "pause": "Paused music on Spotify.",
                "resume": "Resumed Spotify playback.",
                "next": "Playing next song on Spotify.",
                "previous": "Playing previous song on Spotify.",
                "stop": "Stopped Spotify playback.",
            }
            return replies[action]

        if action == "shuffle" and _focus_spotify_and_sendkeys_windows("^s"):
            return "Toggled shuffle on Spotify."

        if action == "shuffle":
            return "I could not toggle shuffle. Please keep Spotify open and try again."
        return "I could not control Spotify right now. Please keep Spotify open and try again."

    return "Spotify media controls are currently optimized for Windows."


def _play_on_spotify(query: str) -> str:
    cleaned_query = " ".join(query.split()).strip() or "top hits"
    encoded_query = urllib.parse.quote(cleaned_query)
    spotify_uri = f"spotify:search:{encoded_query}"
    web_url = f"https://open.spotify.com/search/{encoded_query}"

    if IS_WINDOWS:
        safe_query = _escape_sendkeys_text(cleaned_query)

        def _autoplay_spotify_windows() -> bool:
            ps_script = (
                "$ErrorActionPreference = 'Stop'; "
                "$ws = New-Object -ComObject WScript.Shell; "
                "$proc = Get-Process Spotify -ErrorAction SilentlyContinue | Sort-Object StartTime -Descending | Select-Object -First 1; "
                "$active = $false; "
                "if ($proc) { $active = $ws.AppActivate($proc.Id); } "
                "if (-not $active) { $active = $ws.AppActivate('Spotify'); } "
                "if (-not $active) { exit 3; } "
                "Start-Sleep -Milliseconds 600; "
                "$ws.SendKeys('^k'); "
                "Start-Sleep -Milliseconds 220; "
                "$ws.SendKeys('^a'); "
                "Start-Sleep -Milliseconds 120; "
                "$ws.SendKeys('{BACKSPACE}'); "
                "Start-Sleep -Milliseconds 120; "
                f"$ws.SendKeys('{safe_query}'); "
                "Start-Sleep -Milliseconds 280; "
                "$ws.SendKeys('{ENTER}'); "
                "Start-Sleep -Milliseconds 1000; "
                "$ws.SendKeys('{TAB}'); "
                "Start-Sleep -Milliseconds 120; "
                "$ws.SendKeys('{TAB}'); "
                "Start-Sleep -Milliseconds 120; "
                "$ws.SendKeys('{TAB}'); "
                "Start-Sleep -Milliseconds 120; "
                "$ws.SendKeys('{ENTER}'); "
                "exit 0;"
            )
            try:
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", ps_script],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                return result.returncode == 0
            except Exception:
                return False

        try:
            os.startfile(spotify_uri)  # type: ignore[attr-defined]
            time.sleep(1.5)
            if _autoplay_spotify_windows():
                return f"Playing {cleaned_query} on Spotify."
            return f"Opened Spotify search for {cleaned_query}. If it did not auto-play, press Enter once."
        except Exception:
            pass

        open_result = open_app("spotify")
        try:
            webbrowser.open(web_url)
            if _autoplay_spotify_windows():
                return f"Playing {cleaned_query} on Spotify."
            return f"{open_result} Opened Spotify search for {cleaned_query}."
        except Exception:
            return f"Could not open Spotify right now. Try opening this link manually: {web_url}"

    try:
        webbrowser.open(web_url)
        return f"Opening Spotify search for {cleaned_query}."
    except Exception as exc:
        return f"Could not open Spotify: {exc}"


def handle(command: str) -> str:
    # Step 1: normalise WhatsApp aliases FIRST (before polite prefix strip)
    raw_command = _normalize_whatsapp_aliases(command.strip())
    # Step 2: strip polite prefixes
    raw_command = _normalize_command_input(raw_command)
    command = raw_command.lower()

    if not command:
        return "I did not catch that."

    # ── Pending WhatsApp confirmation flow ──────────────────────────────────
    pending_reply = _consume_pending_whatsapp_message(command)
    if pending_reply is not None:
        return pending_reply

    # ── Alarm commands ───────────────────────────────────────────────────────
    alarm_response = handle_alarm_command(command)
    if alarm_response is not None:
        return alarm_response

    # ── Memory: name ─────────────────────────────────────────────────────────
    if "my name is" in command:
        name = re.sub(r"^.*?my name is", "", raw_command, count=1, flags=re.IGNORECASE).strip()
        if not name:
            return "Please tell me your name."
        remember("name", name)
        return f"Nice to meet you, {name}."

    if "what is my name" in command or "what's my name" in command:
        name = recall("name")
        return f"Your name is {name}." if name else "I don't know your name yet."

    # ── AI model info ─────────────────────────────────────────────────────────
    if any(k in command for k in ("which model", "what model", "current model",
                                  "model currently used", "model is currently used")):
        from core.brain import backend_info
        return f"I am currently configured to use {backend_info()}."

    # ── Volume ───────────────────────────────────────────────────────────────
    volume_intent = _extract_volume_intent(command)
    if volume_intent is not None:
        action, value = volume_intent
        return _handle_volume_command(action, value)

    # ── Spotify control ──────────────────────────────────────────────────────
    spotify_control = _extract_spotify_control(command)
    if spotify_control is not None:
        return _handle_spotify_control(spotify_control)

    # ── Spotify play ─────────────────────────────────────────────────────────
    spotify_query = _extract_spotify_query(command)
    if spotify_query is not None:
        return _play_on_spotify(spotify_query)

    # ── News ─────────────────────────────────────────────────────────────────
    if _is_news_intent(command):
        topic = _extract_news_topic(command)
        return get_news(topic if topic else "world")

    # ── Time (check BEFORE date so "what time is it today" hits time) ────────
    if _TIME_RE.search(command) and "date" not in command and "day" not in command:
        return datetime.datetime.now().strftime("It is %I:%M %p.")

    # ── Date ─────────────────────────────────────────────────────────────────
    if "date" in command or "day is it" in command or "today" in command or "what day" in command:
        return datetime.datetime.now().strftime("Today is %A, %d %B %Y.")

    # ── App task (open X and search / open X and go to URL) ─────────────────
    app_task_response = handle_app_task(raw_command)
    if app_task_response is not None:
        return app_task_response

    # ── OS commands ──────────────────────────────────────────────────────────
    os_command_response = _handle_os_command(command)
    if os_command_response is not None:
        return os_command_response

    # ── Weather ──────────────────────────────────────────────────────────────
    if "weather" in command:
        city = DEFAULT_CITY
        city_match = _WEATHER_CITY_RE.search(command)
        if city_match:
            extracted = city_match.group(1).strip()
            if extracted:
                city = extracted
        return get_weather(city)

    # ── Device Intents ───────────────────────────────────────────────────────
    if any(kw in command for kw in {"wifi", "bluetooth", "hotspot", "airplane mode", "flashlight", "location", "gps"}):
        from core.device_intents import parse_device_command
        return parse_device_command(raw_command)

    # ── Quick web opens ──────────────────────────────────────────────────────
    if "open youtube" in command:
        webbrowser.open("https://youtube.com")
        return "Opening YouTube."

    if "open google maps" in command:
        webbrowser.open("https://maps.google.com")
        return "Opening Google Maps."

    if "open gmail" in command:
        webbrowser.open("https://mail.google.com")
        return "Opening Gmail."

    if "open whatsapp" in command:
        return open_app("whatsapp")

    if "open google" in command:
        webbrowser.open("https://google.com")
        return "Opening Google."

    # ── Contact management ───────────────────────────────────────────────────
    contact_match = _CONTACT_SAVE_RE.search(command)
    if contact_match:
        return _save_contact(contact_match.group(1), contact_match.group(2))

    if command in {"list contacts", "show contacts", "my contacts"}:
        return _list_contacts()

    # ── WhatsApp send ────────────────────────────────────────────────────────
    # Updated flow: if both chat name and message are present, send directly without confirmation.
    if _is_whatsapp_send_intent(command):
        # Try extracting BOTH name and message from the command
        direct = _extract_whatsapp_chat_and_message(raw_command)
        if direct is not None:
            chat_name, message = direct
            chat_name = _normalise_contact_name(chat_name)
            if chat_name and message:
                # Directly send without confirmation
                return _send_whatsapp_to_chat_name(chat_name, message)
        # Only name extracted (no message) — start interactive flow
        initial_name = _extract_name_from_whatsapp_command(raw_command)
        return _start_whatsapp_flow(initial_name)

    # ── Web search ───────────────────────────────────────────────────────────
    search_match = _SEARCH_RE.search(raw_command)
    if search_match:
        query = search_match.group(1).strip()
        if not query:
            return "Please tell me what to search for."
        encoded_query = urllib.parse.quote_plus(query)
        webbrowser.open(f"https://www.google.com/search?q={encoded_query}")
        return f"Searching for {query}."

    # ── Open folder ──────────────────────────────────────────────────────────
    folder_match = _OPEN_FOLDER_RE.search(raw_command)
    if folder_match:
        path = folder_match.group(1).strip()
        if not path:
            return "Please specify a folder path."
        if not os.path.isdir(path):
            return f"Folder not found: {path}"
        try:
            if IS_WINDOWS:
                os.startfile(path)
            elif IS_MAC:
                subprocess.Popen(["open", path])
            elif IS_LINUX:
                subprocess.Popen(["xdg-open", path])
            return f"Opening folder: {path}"
        except Exception as exc:
            return f"Could not open folder: {exc}"

    # ── Wikipedia ────────────────────────────────────────────────────────────
    if _WIKI_RE.search(command) and not _TIME_RE.search(command) and not _DATE_RE.search(command):
        wiki_reply = _wiki_search(raw_command)
        if wiki_reply.startswith("Wikipedia module is not installed"):
            return ask_ai(raw_command)
        if wiki_reply.startswith(("Sorry, I could not find", "Sorry, I couldn't find")):
            return ask_ai(raw_command)
        return wiki_reply

    # ── Open / close app (Siri-like broad phrase matching) ───────────────────
    open_m = _OPEN_APP_RE.match(raw_command)
    if open_m:
        app_name = open_m.group(1).strip()
        # Skip if it looks like a web URL or search query
        if not re.search(r"\s+for\s+|\s+and\s+|https?://", app_name, re.IGNORECASE):
            return open_app(app_name)

    close_m = _CLOSE_APP_RE.match(raw_command)
    if close_m:
        app_name = close_m.group(1).strip()
        return close_app(app_name)

    # ── Safety guard ─────────────────────────────────────────────────────────
    if "run command" in command or "run shell" in command:
        return "Running shell commands by voice is disabled for safety."

    # ── Action-intent fallback ───────────────────────────────────────────────
    if _looks_like_action_command(command):
        return (
            "I could not map that command to a safe action yet. "
            "Try commands like open app, close app, search web, set alarm, "
            "weather, news, volume, send whatsapp, or Spotify control."
        )

    # ── AI fallback ──────────────────────────────────────────────────────────
    return ask_ai(raw_command)
