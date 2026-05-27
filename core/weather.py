# core/weather.py
import re
import urllib.parse
import urllib.error
import urllib.request
import json
from config import WEATHER_API_KEY, DEFAULT_CITY

_FILLER_RE = re.compile(
    r"\b(please|thanks|thank you|now|today|currently)\b", flags=re.IGNORECASE
)

def _clean_city(city: str) -> str:
    city = _FILLER_RE.sub(" ", city)
    city = re.sub(r"[^\w\s]", " ", city)
    return " ".join(city.split())

def _get_weather_from_api(city: str) -> tuple[str | None, str | None]:
    """Fetch current weather from OpenWeatherMap free API.
    
    Returns (result_string, error_string). One will always be None.
    """
    if not WEATHER_API_KEY or WEATHER_API_KEY in {"your_weather_key", ""}:
        return None, None  # No key configured — silent fallback is expected

    try:
        encoded_city = urllib.parse.quote(city)
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?q={encoded_city}&appid={WEATHER_API_KEY}&units=metric"
        )
        with urllib.request.urlopen(url, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            description = data["weather"][0]["description"].capitalize()
            temp_c = round(data["main"]["temp"])
            feels_like = round(data["main"]["feels_like"])
            humidity = data["main"]["humidity"]
            city_name = data.get("name", city)
            country = data.get("sys", {}).get("country", "")
            location = f"{city_name}, {country}" if country else city_name
            return (
                f"Current weather in {location}: {description}. "
                f"Temperature is {temp_c}°C, feels like {feels_like}°C, "
                f"humidity {humidity}%."
            ), None
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return None, "Weather API key is invalid. Check WEATHER_API_KEY in your .env file."
        if exc.code == 404:
            return None, f"City '{city}' was not found by the weather service."
        return None, f"Weather service returned HTTP {exc.code}."
    except urllib.error.URLError:
        return None, "Could not reach the weather service. Check your internet connection."
    except Exception as exc:
        return None, f"Weather lookup failed: {exc}"


def get_weather(city: str) -> str:
    city = _clean_city(city) or _clean_city(DEFAULT_CITY)
    if not city:
        return "Please tell me the city name."

    result, error = _get_weather_from_api(city)
    if result:
        return result
    if error:
        # API key is set but something went wrong — tell the user
        return error

    # No key configured — fall back to AI
    from core.brain import ask_ai
    prompt = (
        f"User asked for weather in {city}. "
        "You do not have live weather access. "
        "Clearly say you cannot give real-time data, then give a brief 1-sentence hint "
        "about typical weather for that city this time of year."
    )
    return ask_ai(prompt)
