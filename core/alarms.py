# core/alarms.py
import datetime as _dt
import itertools
import platform
import re
import threading
import time
from core.tts import speak

try:
    import winsound
except Exception:
    winsound = None

IS_WINDOWS = platform.system() == "Windows"
_alarms_lock = threading.Lock()
_alarms: list[dict] = []
_id_counter = itertools.count(1)
_service_started = False
_last_triggered_label: str = ""
_DEFAULT_SNOOZE_MINUTES = 5

def _format_dt(dt: _dt.datetime) -> str:
    return dt.strftime("%I:%M %p on %d %b").lstrip("0")

def _beep_alert() -> None:
    if IS_WINDOWS and winsound is not None:
        try:
            for _ in range(4):
                winsound.Beep(1600, 300)
                time.sleep(0.1)
            return
        except Exception:
            pass
    try:
        print("\a")
    except Exception:
        pass

def _alarm_monitor() -> None:
    while True:
        now = time.time()
        due: list[dict] = []
        with _alarms_lock:
            pending: list[dict] = []
            for alarm in _alarms:
                if alarm["trigger_ts"] <= now:
                    due.append(alarm)
                else:
                    pending.append(alarm)
            _alarms[:] = pending
        
        for alarm in due:
            global _last_triggered_label
            label = alarm.get("label") or "Wake up"
            _last_triggered_label = label
            print(f"[ALARM] Triggered: {label}")
            _beep_alert()
            # Avoid "Alarm. Wake up. Wake up." — only append label if it differs
            if label.lower() in {"wake up", "alarm"}:
                speak("Alarm! Time to wake up.")
            else:
                speak(f"Alarm! {label}.")
        
        time.sleep(0.5)

def ensure_alarm_service() -> None:
    global _service_started
    if _service_started:
        return
    thread = threading.Thread(target=_alarm_monitor, daemon=True)
    thread.start()
    _service_started = True

def add_alarm_at(trigger_at: _dt.datetime, label: str = "Wake up") -> str:
    ensure_alarm_service()
    bumped = False
    if trigger_at <= _dt.datetime.now():
        trigger_at = trigger_at + _dt.timedelta(days=1)
        bumped = True
    
    alarm_id = next(_id_counter)
    with _alarms_lock:
        _alarms.append(
            {
                "id": alarm_id,
                "trigger_ts": trigger_at.timestamp(),
                "label": label.strip() or "Wake up",
                "display": _format_dt(trigger_at),
            }
        )
    msg = f"Alarm set for {_format_dt(trigger_at)}."
    if bumped:
        msg += " That time has already passed today, so I set it for tomorrow."
    return msg

def add_alarm_in(minutes: int, label: str = "Wake up") -> str:
    ensure_alarm_service()
    minutes = max(1, minutes)
    trigger_at = _dt.datetime.now() + _dt.timedelta(minutes=minutes)
    alarm_id = next(_id_counter)
    with _alarms_lock:
        _alarms.append(
            {
                "id": alarm_id,
                "trigger_ts": trigger_at.timestamp(),
                "label": label.strip() or "Wake up",
                "display": _format_dt(trigger_at),
            }
        )
    mins_text = f"{minutes} minute{'s' if minutes != 1 else ''}"
    return f"Alarm set for {_format_dt(trigger_at)}, that's in {mins_text}."

def list_alarms() -> str:
    with _alarms_lock:
        if not _alarms:
            return "You have no active alarms."
        upcoming = sorted(_alarms, key=lambda a: a["trigger_ts"])
        parts = [f"{idx}. {a['display']} ({a['label']})" for idx, a in enumerate(upcoming, start=1)]
        return "Active alarms: " + " | ".join(parts)

def clear_alarms() -> str:
    with _alarms_lock:
        count = len(_alarms)
        _alarms.clear()
    return "All alarms cleared." if count else "There were no alarms to clear."

def snooze_alarm(minutes: int = _DEFAULT_SNOOZE_MINUTES) -> str:
    """Snooze the most-recently-triggered alarm, preserving its label."""
    label = _last_triggered_label or "Wake up"
    return add_alarm_in(minutes, label=label)

def handle_alarm_command(command: str) -> str | None:
    text = command.lower().strip()
    alarm_word = r"(?:alarm|alarms)"
    
    # List alarms
    if re.search(r"\b(show|list|what('s| are)( my)?|tell me( my)?)\s+" + alarm_word, text) or \
       text in {"show alarms", "list alarms", "what alarms are set", "my alarms", "alarms"}:
        return list_alarms()
    
    # Clear alarms
    if re.search(r"\b(clear|delete|remove|cancel)\s+(all\s+)?" + alarm_word, text) or \
       text in {"clear alarms", "delete alarms", "remove alarms", "cancel alarms"}:
        return clear_alarms()
    
    # Snooze
    snooze_match = re.search(r"\bsnooze(?:\s+for)?\s+(\d+)\s*(minute|minutes|min)?\b", text)
    if snooze_match:
        mins = int(snooze_match.group(1)) if snooze_match.group(1) else _DEFAULT_SNOOZE_MINUTES
        return snooze_alarm(mins)
    if re.search(r"\bsnooze\b", text):
        return snooze_alarm(_DEFAULT_SNOOZE_MINUTES)
    
    # Relative: set alarm in 20 minutes / 2 hours
    rel_match = re.search(
        rf"\b(?:set\s+{alarm_word}|wake me up)\s+in\s+(\d+)\s*(minute|minutes|hour|hours|min|hr|hrs)?\b",
        text,
    )
    if rel_match:
        value = int(rel_match.group(1))
        unit = rel_match.group(2) or "minute"
        minutes = value * 60 if unit.startswith("hour") or unit.startswith("hr") else value
        return add_alarm_in(minutes)
    
    # Absolute: set alarm for 6:30 am / wake me up at 7 am
    abs_match = re.search(
        rf"\b(?:set\s+{alarm_word}(?: for)?|wake me up at)\s+(\d{{1,2}})(?::(\d{{2}}))?(?:\s*(am|pm))?\b",
        text,
    )
    if abs_match:
        hour = int(abs_match.group(1))
        minute = int(abs_match.group(2) or "0")
        ampm = abs_match.group(3)
        
        if minute > 59:
            return "Minute must be between 0 and 59."
        
        now = _dt.datetime.now()
        if ampm:
            if hour < 1 or hour > 12:
                return "Hour must be between 1 and 12 for am/pm format."
            hour_24 = hour % 12 + (12 if ampm == "pm" else 0)
        else:
            if hour > 23:
                return "Hour must be between 0 and 23."
            hour_24 = hour
        
        target = now.replace(hour=hour_24, minute=minute, second=0, microsecond=0)
        return add_alarm_at(target)
    
    return None
