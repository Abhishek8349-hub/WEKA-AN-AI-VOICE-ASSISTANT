# core/device_intents.py
import json
import platform
import re
import subprocess

from core.brain import ask_ai

IS_WINDOWS = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"
IS_MAC = platform.system() == "Darwin"

DEVICE_INTENT_PROMPT = """You are a device-control intent parser. Given a voice command, respond ONLY in JSON:
{
  "intent": "<wifi|bluetooth|hotspot|airplane_mode|flashlight|location|unknown>",
  "action": "<on|off|toggle|status|none>",
  "confidence": <0.0-1.0>
}
No explanation. Only JSON."""


def _run_powershell(script: str, run_as_admin: bool = False) -> bool:
    if not IS_WINDOWS:
        return False
    try:
        if run_as_admin:
            safe_script = script.replace('"', '""')
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                f'Start-Process powershell -ArgumentList \'-NoProfile -Command "{safe_script}"\' -Verb RunAs -WindowStyle Hidden',
            ]
        else:
            cmd = ["powershell", "-NoProfile", "-Command", script]

        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=10)
        return result.returncode == 0
    except Exception:
        return False


def _handle_hotspot(action: str) -> str:
    if not IS_WINDOWS:
        return "Mobile hotspot control is only supported on Windows."

    if action == "on":
        script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$cp = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]::GetInternetConnectionProfile(); "
            "if (-not $cp) { exit 1 }; "
            "$tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime]::CreateFromConnectionProfile($cp); "
            "if (-not $tm) { exit 1 }; "
            "$tm.StartTetheringAsync(); exit 0;"
        )
        if _run_powershell(script):
            return "I have turned on the mobile hotspot."
        return "I could not turn on the mobile hotspot. Try manually via Settings."

    if action == "off":
        script = (
            "Add-Type -AssemblyName System.Runtime.WindowsRuntime; "
            "$cp = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]::GetInternetConnectionProfile(); "
            "if (-not $cp) { exit 1 }; "
            "$tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime]::CreateFromConnectionProfile($cp); "
            "if (-not $tm) { exit 1 }; "
            "$tm.StopTetheringAsync(); exit 0;"
        )
        if _run_powershell(script):
            return "I have turned off the mobile hotspot."
        return "I could not turn off the mobile hotspot."

    return "I can only turn the hotspot on or off."


def _handle_wifi(action: str) -> str:
    if IS_WINDOWS:
        if action == "on":
            _run_powershell("Enable-NetAdapter -Name 'Wi-Fi' -Confirm:$false", run_as_admin=True)
            return "Please confirm the admin prompt to turn on Wi-Fi."
        if action == "off":
            _run_powershell("Disable-NetAdapter -Name 'Wi-Fi' -Confirm:$false", run_as_admin=True)
            return "Please confirm the admin prompt to turn off Wi-Fi."
        return "I can only turn Wi-Fi on or off."

    if IS_LINUX:
        try:
            result = subprocess.run(["nmcli", "radio", "wifi", action], capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                return f"Wi-Fi turned {action}."
            return "Could not change Wi-Fi. Try: nmcli radio wifi on/off"
        except FileNotFoundError:
            return "NetworkManager (nmcli) is not available. Please toggle Wi-Fi manually."
        except Exception as exc:
            return f"Wi-Fi error: {exc}"

    if IS_MAC:
        try:
            subprocess.run(["networksetup", "-setairportpower", "en0", action], capture_output=True, timeout=5)
            return f"Wi-Fi turned {action}."
        except Exception as exc:
            return f"Wi-Fi error: {exc}"

    return "I can only turn Wi-Fi on or off."


def _handle_bluetooth(action: str) -> str:
    if IS_WINDOWS:
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", "ms-settings:bluetooth"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "I have opened Bluetooth settings for you."
        except Exception:
            return "Could not open Bluetooth settings."

    if IS_LINUX:
        try:
            subprocess.run(["rfkill", action, "bluetooth"], timeout=5)
            return f"Bluetooth turned {action}."
        except FileNotFoundError:
            return "rfkill is not available. Please toggle Bluetooth manually."

    if IS_MAC:
        return "On macOS, please toggle Bluetooth from System Settings > Bluetooth."

    return "Bluetooth control is not fully supported on this platform."


def _handle_airplane_mode(action: str) -> str:
    del action
    if IS_WINDOWS:
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", "ms-settings:network-airplanemode"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return "I have opened Airplane Mode settings for you."
        except Exception:
            return "Could not open Airplane Mode settings."
    return "Airplane mode control is only supported on Windows via Settings."


def parse_device_command(command: str) -> str:
    """Parse a natural language device command and execute the action."""
    text = command.lower()

    if any(w in text for w in ("turn on", "enable", "activate", "switch on")):
        action = "on"
    elif any(w in text for w in ("turn off", "disable", "deactivate", "switch off")):
        action = "off"
    elif "status" in text or "check" in text:
        action = "status"
    else:
        action = "toggle"

    if "hotspot" in text or "tethering" in text:
        return _handle_hotspot(action)
    if "wifi" in text or "wi-fi" in text or "wireless" in text:
        return _handle_wifi(action)
    if "bluetooth" in text:
        return _handle_bluetooth(action)
    if "airplane" in text or "flight mode" in text:
        return _handle_airplane_mode(action)
    if "flashlight" in text or "torch" in text:
        return "Flashlight control is not available on desktop. Use your phone."
    if "location" in text or "gps" in text:
        return "Location/GPS toggle is not available from desktop voice commands."

    prompt = f"{DEVICE_INTENT_PROMPT}\n\nCommand: '{command}'"
    try:
        response = ask_ai(prompt, skip_history=True)
        match = re.search(r"\{.*\}", response, re.DOTALL)
        json_str = match.group(0) if match else response.strip()
        data = json.loads(json_str)

        intent = str(data.get("intent", "")).lower()
        ai_action = str(data.get("action", "")).lower()
        confidence = float(data.get("confidence", 0))

        if confidence < 0.5:
            return "I'm not sure what device setting you want to change. Try saying 'turn on wifi' or 'turn off bluetooth'."

        if "hotspot" in intent:
            return _handle_hotspot(ai_action)
        if "wifi" in intent or "wi-fi" in intent:
            return _handle_wifi(ai_action)
        if "bluetooth" in intent:
            return _handle_bluetooth(ai_action)
        if "airplane" in intent:
            return _handle_airplane_mode(ai_action)
        return f"I understood '{intent}' but don't know how to control that yet."
    except Exception:
        return "I couldn't understand that device command. Try 'turn on wifi' or 'turn off bluetooth'."
