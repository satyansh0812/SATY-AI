"""Live Weather integration via Open-Meteo (no API key required) or OpenWeatherMap."""

from __future__ import annotations

from typing import Any, Dict, Optional

import httpx

from backend.config import get_settings

WMO_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Foggy",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Rain showers",
    95: "Thunderstorm",
}


async def get_weather(city: Optional[str] = None) -> Dict[str, Any]:
    """Fetch real weather data without fabricating results if offline or unavailable."""
    settings = get_settings()
    target_city = (city or settings.weather_city).strip()

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if settings.openweather_api_key:
                resp = await client.get(
                    "https://api.openweathermap.org/data/2.5/weather",
                    params={"q": target_city, "appid": settings.openweather_api_key, "units": "metric"},
                )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "ok": True,
                    "provider": "openweathermap",
                    "city": data.get("name", target_city),
                    "temperature_c": round(data["main"]["temp"], 1),
                    "feels_like_c": round(data["main"]["feels_like"], 1),
                    "humidity": data["main"].get("humidity"),
                    "condition": data["weather"][0]["description"].title(),
                    "wind_kmh": round(data.get("wind", {}).get("speed", 0) * 3.6, 1),
                }

            # Geocode city if user asked for a specific city different from defaults
            lat, lon, resolved_name = settings.weather_lat, settings.weather_lon, target_city
            if city and city.strip().lower() != settings.weather_city.lower():
                geo = await client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": target_city, "count": 1, "language": "en", "format": "json"},
                )
                geo.raise_for_status()
                results = geo.json().get("results") or []
                if not results:
                    return {
                        "ok": False,
                        "provider": "open-meteo",
                        "error": f"Could not find weather coordinates for '{target_city}'.",
                    }
                lat = results[0]["latitude"]
                lon = results[0]["longitude"]
                resolved_name = f"{results[0]['name']}, {results[0].get('country', '')}".strip(", ")

            wresp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                },
            )
            wresp.raise_for_status()
            cur = wresp.json().get("current", {})
            code = cur.get("weather_code", 0)
            return {
                "ok": True,
                "provider": "open-meteo",
                "city": resolved_name,
                "temperature_c": cur.get("temperature_2m"),
                "feels_like_c": cur.get("apparent_temperature"),
                "humidity": cur.get("relative_humidity_2m"),
                "condition": WMO_CODES.get(code, f"Weather code {code}"),
                "wind_kmh": cur.get("wind_speed_10m"),
            }
    except Exception as exc:
        return {
            "ok": False,
            "provider": "open-meteo",
            "city": target_city,
            "error": f"Weather service is currently unreachable: {exc}",
        }
