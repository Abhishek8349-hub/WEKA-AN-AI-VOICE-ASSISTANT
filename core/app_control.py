import os
import platform
import re
import subprocess
import time
import urllib.parse
import webbrowser
from pathlib import Path

IS_WINDOWS = platform.system() == "Windows"
IS_MAC = platform.system() == "Darwin"
IS_LINUX = platform.system() == "Linux"

_APP_CACHE_TTL_SECONDS = 120
_app_index_cache: dict[str, str] = {}
_app_cache_built_at = 0.0
_running_apps: dict[str, int] = {}

# Friendly aliases mapped to executable command and known process names.
_APP_ALIASES: dict[str, dict[str, object]] = {
    # ── Windows ──
    "chrome": {"command": "chrome", "processes": ["chrome.exe"]},
    "google chrome": {"command": "chrome", "processes": ["chrome.exe"]},
    "edge": {"command": "msedge", "processes": ["msedge.exe"]},
    "microsoft edge": {"command": "msedge", "processes": ["msedge.exe"]},
    "firefox": {"command": "firefox", "processes": ["firefox.exe"]},
    "brave": {"command": "brave", "processes": ["brave.exe"]},
    "opera": {"command": "opera", "processes": ["opera.exe"]},
    "vscode": {"command": "code", "processes": ["Code.exe"]},
    "vs code": {"command": "code", "processes": ["Code.exe"]},
    "visual studio code": {"command": "code", "processes": ["Code.exe"]},
    "notepad": {"command": "notepad", "processes": ["notepad.exe"]},
    "paint": {"command": "mspaint", "processes": ["mspaint.exe"]},
    "calculator": {"command": "calc", "processes": ["CalculatorApp.exe", "calc.exe"]},
    "task manager": {"command": "taskmgr", "processes": ["Taskmgr.exe"]},
    "word": {"command": "winword", "processes": ["WINWORD.EXE"]},
    "excel": {"command": "excel", "processes": ["EXCEL.EXE"]},
    "powerpoint": {"command": "powerpnt", "processes": ["POWERPNT.EXE"]},
    "whatsapp": {"command": "whatsapp:", "processes": ["WhatsApp.exe"]},
    "whatsapp app": {"command": "whatsapp:", "processes": ["WhatsApp.exe"]},
    "whats app": {"command": "whatsapp:", "processes": ["WhatsApp.exe"]},
    "spotify": {"command": "spotify:", "processes": ["Spotify.exe"]},
    "spotify app": {"command": "spotify:", "processes": ["Spotify.exe"]},
    "vlc": {"command": "vlc", "processes": ["vlc.exe"]},
    "telegram": {"command": "telegram", "processes": ["Telegram.exe"]},
    "discord": {"command": "discord", "processes": ["Discord.exe"]},
    "zoom": {"command": "zoom", "processes": ["Zoom.exe"]},
    "teams": {"command": "teams", "processes": ["Teams.exe"]},
    "microsoft teams": {"command": "teams", "processes": ["Teams.exe"]},
    "slack": {"command": "slack", "processes": ["slack.exe"]},
    # ── Mac (command is the -a argument to `open`) ──
    "safari": {"command": "Safari", "processes": ["Safari"]},
    "finder": {"command": "Finder", "processes": ["Finder"]},
    "terminal": {"command": "Terminal", "processes": ["Terminal"]},
    "activity monitor": {"command": "Activity Monitor", "processes": ["Activity Monitor"]},
    "system preferences": {"command": "System Preferences", "processes": []},
    "system settings": {"command": "System Settings", "processes": []},
    "notes": {"command": "Notes", "processes": ["Notes"]},
    "calendar": {"command": "Calendar", "processes": ["Calendar"]},
    # ── Linux (command is the executable) ──
    "gedit": {"command": "gedit", "processes": ["gedit"]},
    "nautilus": {"command": "nautilus", "processes": ["nautilus"]},
    "files": {"command": "nautilus", "processes": ["nautilus"]},
}

_BROWSER_ALIASES = {
    "chrome",
    "google chrome",
    "edge",
    "microsoft edge",
    "firefox",
    "brave",
    "opera",
    "browser",
}

_OPEN_AND_SEARCH_RE = re.compile(r"^open\s+(.+?)\s+and\s+search(?:\s+for)?\s+(.+)$", re.IGNORECASE)
_OPEN_AND_URL_RE = re.compile(r"^open\s+(.+?)\s+and\s+(?:open|go to)\s+(.+)$", re.IGNORECASE)
_OPEN_IN_PATH_RE = re.compile(r"^open\s+(.+?)\s+in\s+(.+)$", re.IGNORECASE)
_WHATSAPP_APPIDS = [
    "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
    "WhatsApp.WhatsAppDesktop_cv1g1gvanyjgm!App",
]


def _norm(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    return " ".join(cleaned.split())


def _desktop_and_start_menu_dirs() -> list[Path]:
    home = Path(os.path.expanduser("~"))
    appdata = Path(os.getenv("APPDATA", home / "AppData" / "Roaming"))
    program_data = Path(os.getenv("PROGRAMDATA", "C:/ProgramData"))
    dirs = [
        home / "Desktop",
        Path("C:/Users/Public/Desktop"),
        appdata / "Microsoft/Windows/Start Menu/Programs",
        program_data / "Microsoft/Windows/Start Menu/Programs",
    ]
    return [d for d in dirs if d.exists()]


def _resolve_lnk_target(lnk_path: str) -> str:
    """Resolve the target executable from a Windows .lnk shortcut via PowerShell."""
    safe = lnk_path.replace("'", "''")
    ps_script = (
        f"$sh = New-Object -ComObject WScript.Shell; "
        f"$s = $sh.CreateShortcut('{safe}'); "
        "$s.TargetPath"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, check=False,
        )
        target = (result.stdout or "").strip()
        return target if target else ""
    except Exception:
        return ""


def _get_exe_from_shortcut(shortcut_path: str) -> str:
    """Return the .exe name from a shortcut path, or '' if not resolvable."""
    if shortcut_path.lower().endswith(".lnk"):
        target = _resolve_lnk_target(shortcut_path)
        if target and target.lower().endswith(".exe"):
            return os.path.basename(target)
    return ""


def _build_app_index(force: bool = False) -> dict[str, str]:
    global _app_index_cache, _app_cache_built_at

    if not IS_WINDOWS:
        return {}

    now = time.time()
    if not force and _app_index_cache and (now - _app_cache_built_at) < _APP_CACHE_TTL_SECONDS:
        return _app_index_cache

    index: dict[str, str] = {}
    shortcut_suffixes = (".lnk", ".url", ".appref-ms")
    for base_dir in _desktop_and_start_menu_dirs():
        for path in base_dir.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in shortcut_suffixes:
                continue
            stem_norm = _norm(path.stem)
            if not stem_norm:
                continue
            # Keep first-seen shortcut; Start Menu is often enough.
            index.setdefault(stem_norm, str(path))

    _app_index_cache = index
    _app_cache_built_at = now
    return index


def list_discovered_apps(limit: int = 25) -> list[str]:
    if not IS_WINDOWS:
        return []
    index = _build_app_index()
    return sorted(index.keys())[:limit]


def _launch_windows_target(target: str, key: str = "", args: list[str] | None = None) -> subprocess.Popen | None:
    args = args or []
    try:
        # Defensive fallback: never run plain "WhatsApp" as executable name.
        if key == "whatsapp" or key == "whats app" or key == "whatsapp app":
            if _launch_whatsapp_windows():
                return None
            raise FileNotFoundError(target)

        # Protocol targets like whatsapp: should be opened via shell association.
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            try:
                os.startfile(target)  # type: ignore[attr-defined]
                return None
            except OSError:
                # Fall back to `start` shell resolution below.
                pass
        if target.lower().endswith((".lnk", ".url", ".appref-ms")) and os.path.exists(target):
            # os.startfile opens shortcuts cleanly on Windows.
            os.startfile(target)  # type: ignore[attr-defined]
            return None
        return subprocess.Popen(
            [target, *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        # Fallback to Windows shell resolution.
        return subprocess.Popen(
            ["cmd", "/c", "start", "", target, *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _find_whatsapp_appid_from_startapps() -> str:
    ps_script = (
        "$app = Get-StartApps | "
        "Where-Object { $_.Name -match 'WhatsApp' -or $_.AppID -match 'WhatsApp' } | "
        "Select-Object -First 1 -ExpandProperty AppID; "
        "if ($app) { $app }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        appid = (result.stdout or "").strip()
        return appid
    except Exception:
        return ""


def _launch_whatsapp_windows() -> bool:
    try:
        os.startfile("whatsapp:")  # type: ignore[attr-defined]
        return True
    except Exception:
        pass

    try:
        subprocess.Popen(
            ["cmd", "/c", "start", "", "whatsapp:"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception:
        pass

    candidates = []
    dynamic_appid = _find_whatsapp_appid_from_startapps()
    if dynamic_appid:
        candidates.append(dynamic_appid)
    candidates.extend(_WHATSAPP_APPIDS)

    for appid in dict.fromkeys(candidates):
        try:
            subprocess.Popen(
                ["explorer.exe", f"shell:AppsFolder\\{appid}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            continue

    return False


def _resolve_app_target(app_name: str) -> tuple[str, str]:
    key = _norm(app_name)
    if not key:
        return "", ""

    # Force WhatsApp variants to dedicated launcher path.
    if "whatsapp" in key or key == "whats app":
        return "whatsapp", "whatsapp:"

    alias = _APP_ALIASES.get(key)
    if alias:
        return key, str(alias["command"])

    index = _build_app_index()
    if key in index:
        return key, index[key]

    # Fuzzy contains match.
    for app_key, target in index.items():
        if key in app_key or app_key in key:
            return app_key, target

    return key, app_name.strip()


def open_desktop_app(app_name: str, args: list[str] | None = None) -> str:
    app_name = app_name.strip()
    if not app_name:
        return "Please specify an app name."

    key, target = _resolve_app_target(app_name)
    if not target:
        return "Please specify an app name."

    if IS_WINDOWS and key == "whatsapp":
        if _launch_whatsapp_windows():
            return "Opening whatsapp."
        return "Could not launch WhatsApp. Please install WhatsApp Desktop and pin it once in Start Menu."

    # Check if tracked process is still alive.
    if key in _running_apps:
        pid = _running_apps[key]
        try:
            import psutil
            if psutil.pid_exists(pid):
                return f"{app_name} is already running."
        except Exception:
            pass
        _running_apps.pop(key, None)

    try:
        if IS_WINDOWS:
            process = _launch_windows_target(target, key=key, args=args)
        elif IS_MAC:
            process = subprocess.Popen(["open", "-a", target, *(args or [])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif IS_LINUX:
            process = subprocess.Popen([target, *(args or [])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return "Opening apps is not supported on this operating system."

        if process is not None:
            _running_apps[key] = process.pid
        return f"Opening {app_name}."
    except FileNotFoundError:
        return f"Could not find '{app_name}'. Make sure it is installed."
    except Exception as exc:
        return f"Failed to open {app_name}: {exc}"


def _fuzzy_kill_windows(search_keyword: str) -> bool:
    """Use PowerShell Get-Process with wildcard matching to find and kill processes.

    This handles UWP / Microsoft Store apps and apps whose process names
    don't match the common alias (e.g. WhatsApp from the Store).
    """
    safe_kw = search_keyword.replace("'", "''")
    ps_script = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        f"$procs = Get-Process -Name '*{safe_kw}*' -ErrorAction SilentlyContinue; "
        "if ($procs) { "
        "  $procs | Stop-Process -Force -ErrorAction SilentlyContinue; "
        "  exit 0 "
        "} else { exit 1 }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True, text=True, check=False,
        )
        return result.returncode == 0
    except Exception:
        return False


def close_desktop_app(app_name: str) -> str:
    app_name = app_name.strip()
    if not app_name:
        return "Please specify an app name."

    key = _norm(app_name)
    process_names: list[str] = []
    alias = _APP_ALIASES.get(key)
    if alias:
        process_names.extend([str(p) for p in alias.get("processes", [])])

    # Try to resolve exe from the shortcut in the app index
    index = _build_app_index()
    shortcut_path = index.get(key, "")
    if not shortcut_path:
        # fuzzy match
        for app_key, spath in index.items():
            if key in app_key or app_key in key:
                shortcut_path = spath
                break
    if shortcut_path:
        exe_from_shortcut = _get_exe_from_shortcut(shortcut_path)
        if exe_from_shortcut and exe_from_shortcut not in process_names:
            process_names.insert(0, exe_from_shortcut)

    # Fallback: guess exe name from the app name words
    guessed = re.sub(r"[^a-zA-Z0-9]", "", app_name)
    if guessed:
        process_names.append(f"{guessed}.exe")

    tried_any = False
    closed_any = False
    try:
        if IS_WINDOWS:
            # ── Phase 0: Safe close for File Explorer ──
            if key in {"file explorer", "explorer", "windows explorer", "folder"}:
                ps_script = "(New-Object -comObject Shell.Application).Windows() | ForEach-Object { $_.Quit() }; exit 0"
                result = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, check=False)
                if result.returncode == 0:
                    return f"Closed {app_name}."
            
            # ── Phase 1: exact taskkill by known process image names ──
            for proc_name in dict.fromkeys(process_names):
                tried_any = True
                result = subprocess.run(
                    ["taskkill", "/f", "/im", proc_name],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if result.returncode == 0:
                    closed_any = True
                elif "access is denied" in (result.stderr.lower() + result.stdout.lower()):
                    ps_script = f"Start-Process taskkill -ArgumentList '/f /im {proc_name}' -Verb RunAs -WindowStyle Hidden"
                    elevated = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, check=False)
                    if elevated.returncode == 0:
                        closed_any = True

            # ── Phase 2: PowerShell fuzzy fallback (catches Store/UWP apps) ──
            if not closed_any:
                # Build a list of fuzzy keywords to try
                fuzzy_keywords = []
                # Use the normalised key (e.g. "whatsapp", "chrome")
                stripped = re.sub(r"[^a-z0-9]", "", key)
                if stripped:
                    fuzzy_keywords.append(stripped)
                # Also try the raw app_name for multi-word names
                raw_stripped = re.sub(r"[^a-zA-Z0-9]", "", app_name)
                if raw_stripped and raw_stripped.lower() != stripped:
                    fuzzy_keywords.append(raw_stripped)

                for kw in dict.fromkeys(fuzzy_keywords):
                    tried_any = True
                    if _fuzzy_kill_windows(kw):
                        closed_any = True
                        break

        elif IS_MAC:
            # Try graceful quit via AppleScript first
            mac_alias = _APP_ALIASES.get(_norm(app_name), {})
            mac_app = mac_alias.get("command", app_name)
            graceful = subprocess.run(
                ["osascript", "-e", f'tell application "{mac_app}" to quit'],
                capture_output=True, text=True, check=False,
            )
            tried_any = True
            if graceful.returncode == 0:
                closed_any = True
            else:
                result = subprocess.run(
                    ["pkill", "-f", app_name],
                    capture_output=True, text=True, check=False,
                )
                if result.returncode == 0:
                    closed_any = True
        elif IS_LINUX:
            result = subprocess.run(
                ["pkill", "-f", app_name],
                capture_output=True, text=True, check=False,
            )
            tried_any = True
            if result.returncode == 0:
                closed_any = True
        else:
            return "Closing apps is not supported on this operating system."

        _running_apps.pop(key, None)
        if closed_any:
            return f"Closed {app_name}."
        if tried_any:
            return f"{app_name} does not appear to be running."
        return f"Could not determine how to close {app_name}, but I can still open it."
    except Exception as exc:
        return f"Failed to close {app_name}: {exc}"


def _open_browser_url(preferred_browser: str, url: str) -> None:
    browser_key = _norm(preferred_browser)
    if browser_key in {"chrome", "google chrome"}:
        try:
            webbrowser.get("chrome").open(url)
            return
        except Exception:
            pass
    if browser_key in {"edge", "microsoft edge"}:
        try:
            webbrowser.get("windows-default").open(url)
            return
        except Exception:
            pass
    webbrowser.open(url)


def handle_app_task(command: str) -> str | None:
    command = command.strip()
    if not command:
        return None

    if command in {"list desktop apps", "list apps", "show installed apps"}:
        apps = list_discovered_apps(limit=30)
        if not apps:
            return "I could not find desktop or start menu app shortcuts yet."
        return "I found these apps: " + ", ".join(apps)

    search_match = _OPEN_AND_SEARCH_RE.match(command)
    if search_match:
        app_name = search_match.group(1).strip()
        query = search_match.group(2).strip()
        if not query:
            return "Please tell me what to search for."
        if _norm(app_name) in _BROWSER_ALIASES:
            encoded = urllib.parse.quote_plus(query)
            _open_browser_url(app_name, f"https://www.google.com/search?q={encoded}")
            return f"Opening {app_name} and searching for {query}."
        open_desktop_app(app_name)
        encoded = urllib.parse.quote_plus(query)
        webbrowser.open(f"https://www.google.com/search?q={encoded}")
        return f"Opening {app_name} and searching for {query}."

    url_match = _OPEN_AND_URL_RE.match(command)
    if url_match:
        app_name = url_match.group(1).strip()
        target = url_match.group(2).strip()
        if not target:
            return "Please provide a website address."
        if not re.match(r"^https?://", target, flags=re.IGNORECASE):
            target = f"https://{target}"
        if _norm(app_name) in _BROWSER_ALIASES:
            _open_browser_url(app_name, target)
            return f"Opening {target} in {app_name}."
        open_desktop_app(app_name)
        webbrowser.open(target)
        return f"Opening {app_name} and then {target}."

    path_match = _OPEN_IN_PATH_RE.match(command)
    if path_match:
        app_name = path_match.group(1).strip()
        raw_path = path_match.group(2).strip().strip('"')
        expanded_path = os.path.expanduser(raw_path)
        abs_path = os.path.abspath(expanded_path)
        if _norm(app_name) in {"vscode", "vs code", "visual studio code", "code"}:
            if not os.path.exists(abs_path):
                return f"Path not found: {abs_path}"
            return open_desktop_app("vscode", [abs_path])
        return None

    return None
