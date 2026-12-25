"""
title: Weather & Exchange Rate
description: Structured weather (Open-Meteo) and currency exchange rates (Frankfurter/ECB), no API key.
version: 1.0.0
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

import httpx

# Major Korean cities: geocoding can return same-named small places
# first, so pin coordinates for the common ones.
_CITY_ALIASES = {
    "서울": ("서울특별시", 37.5665, 126.9780),
    "서울특별시": ("서울특별시", 37.5665, 126.9780),
    "부산": ("부산광역시", 35.1796, 129.0756),
    "부산광역시": ("부산광역시", 35.1796, 129.0756),
    "인천": ("인천광역시", 37.4563, 126.7052),
    "대구": ("대구광역시", 35.8714, 128.6014),
    "대전": ("대전광역시", 36.3504, 127.3845),
    "광주": ("광주광역시", 35.1595, 126.8526),
    "울산": ("울산광역시", 35.5384, 129.3114),
    "수원": ("수원시", 37.2636, 127.0286),
    "제주": ("제주시", 33.4996, 126.5312),
    "제주도": ("제주시", 33.4996, 126.5312),
}

_WEATHER_CODES = {
    0: "맑음", 1: "대체로 맑음", 2: "부분적으로 흐림", 3: "흐림",
    45: "안개", 48: "짙은 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "짙은 이슬비",
    56: "어는 이슬비", 57: "짙은 어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비",
    66: "어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈",
    80: "약한 소나기", 81: "소나기", 82: "강한 소나기",
    85: "약한 눈 소나기", 86: "강한 눈 소나기",
    95: "천둥번개", 96: "우박 동반 천둥번개", 99: "강한 우박 동반 천둥번개",
}


def _describe(code) -> str:
    try:
        return _WEATHER_CODES.get(int(code), f"날씨 코드 {code}")
    except Exception:
        return "알 수 없음"


class Tools:
    async def get_weather(
        self,
        city: str,
        days: int = 3,
        __event_emitter__: Optional[Callable[[dict[str, Any]], Any]] = None,
    ) -> str:
        """
        Current weather and daily forecast for a city, from Open-Meteo (no API key).
        Use this for weather questions instead of web search; it returns structured numbers.
        """
        name = (city or "").strip()
        if not name:
            return "도시 이름을 입력해 주세요."
        n_days = max(1, min(int(days or 3), 7))
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"날씨 조회 중: {name}", "done": False}})

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                if name in _CITY_ALIASES:
                    label, lat, lon = _CITY_ALIASES[name]
                    country = "대한민국"
                else:
                    geo = await client.get(
                        "https://geocoding-api.open-meteo.com/v1/search",
                        params={"name": name, "count": 1, "language": "ko"},
                    )
                    geo.raise_for_status()
                    results = geo.json().get("results") or []
                    if not results:
                        return f"'{name}' 도시를 찾지 못했습니다. 영문 이름으로 다시 시도해 보세요."
                    top = results[0]
                    label = top.get("name") or name
                    country = top.get("country") or ""
                    lat, lon = top["latitude"], top["longitude"]
                resp = await client.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
                        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum",
                        "timezone": "auto",
                        "forecast_days": n_days,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "날씨 조회 실패", "done": True}})
            return f"날씨를 불러오지 못했습니다: {type(e).__name__}: {str(e)[:200]}"

        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        tz = data.get("timezone") or ""
        lines = [
            f"{label}{f' ({country})' if country else ''} 날씨 (출처: Open-Meteo, 기준 시각 {cur.get('time', '')} {tz})",
            f"현재: {_describe(cur.get('weather_code'))}, 기온 {cur.get('temperature_2m')}°C "
            f"(체감 {cur.get('apparent_temperature')}°C), 습도 {cur.get('relative_humidity_2m')}%, "
            f"바람 {cur.get('wind_speed_10m')}km/h, 강수 {cur.get('precipitation')}mm",
        ]
        dates = daily.get("time") or []
        for i, date in enumerate(dates):
            lines.append(
                f"{date}: {_describe((daily.get('weather_code') or [None] * len(dates))[i])}, "
                f"최저 {(daily.get('temperature_2m_min') or [None] * len(dates))[i]}°C / "
                f"최고 {(daily.get('temperature_2m_max') or [None] * len(dates))[i]}°C, "
                f"강수확률 {(daily.get('precipitation_probability_max') or [None] * len(dates))[i]}%, "
                f"강수량 {(daily.get('precipitation_sum') or [None] * len(dates))[i]}mm"
            )
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "날씨 조회 완료", "done": True}})
        return "\n".join(lines)

    async def get_exchange_rate(
        self,
        base: str = "USD",
        symbols: str = "KRW",
        amount: float = 1.0,
        __event_emitter__: Optional[Callable[[dict[str, Any]], Any]] = None,
    ) -> str:
        """
        Currency exchange rates from Frankfurter (ECB reference rates, no API key).
        base/symbols are ISO currency codes like USD, KRW, JPY, EUR. symbols may be comma-separated.
        Note: ECB reference rates update once per business day; this is not a real-time trading rate.
        """
        base_code = (base or "USD").strip().upper()
        symbol_list = [s.strip().upper() for s in (symbols or "KRW").split(",") if s.strip()]
        if not symbol_list:
            symbol_list = ["KRW"]
        try:
            amt = float(amount or 1.0)
        except Exception:
            amt = 1.0
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": f"환율 조회 중: {base_code}", "done": False}})

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.frankfurter.dev/v1/latest",
                    params={"base": base_code, "symbols": ",".join(symbol_list)},
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            if __event_emitter__:
                await __event_emitter__({"type": "status", "data": {"description": "환율 조회 실패", "done": True}})
            return f"환율을 불러오지 못했습니다: {type(e).__name__}: {str(e)[:200]}"

        rates = data.get("rates") or {}
        if not rates:
            return f"{base_code} 기준 환율을 찾지 못했습니다. 통화 코드를 확인하세요 (예: USD, KRW, JPY, EUR)."
        lines = [
            f"환율 (출처: Frankfurter/ECB 기준환율, 기준일 {data.get('date', '')}, 영업일 1회 갱신이라 실시간 거래 환율은 아님)"
        ]
        for code in symbol_list:
            if code in rates:
                rate = rates[code]
                if amt == 1.0:
                    lines.append(f"1 {base_code} = {rate:,.4f} {code}")
                else:
                    lines.append(f"{amt:,.2f} {base_code} = {rate * amt:,.2f} {code} (1 {base_code} = {rate:,.4f} {code})")
            else:
                lines.append(f"{code}: 지원하지 않는 통화 코드입니다.")
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "환율 조회 완료", "done": True}})
        return "\n".join(lines)
