"""Deterministic delivery estimates, not live traffic predictions."""

from datetime import datetime, time, timedelta, timezone
from math import asin, ceil, cos, isfinite, radians, sin, sqrt

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
DELIVERY_FEE_PAISE = 4000
TRAVEL_SPEED_KMH = 20


def restaurant_is_open(is_open: bool, hours: str, now: datetime | None = None) -> bool:
    if not is_open:
        return False
    try:
        start, end = (time.fromisoformat(part.strip()) for part in hours.split("-"))
    except (ValueError, AttributeError):
        return False
    current = (now or datetime.now(INDIA_TIME)).astimezone(INDIA_TIME).time().replace(tzinfo=None)
    if start == end:
        return True  # Equal boundaries represent 24-hour opening.
    if start < end:
        return start <= current < end
    return current >= start or current < end


def usable_coordinates(latitude: float | None, longitude: float | None) -> bool:
    return (latitude is not None and longitude is not None
            and isfinite(latitude) and isfinite(longitude)
            and -90 <= latitude <= 90 and -180 <= longitude <= 180)


def estimate_minutes(restaurant_lat: float, restaurant_lng: float,
                     user_lat: float, user_lng: float, prep_minutes: int) -> int:
    lat1, lat2 = radians(restaurant_lat), radians(user_lat)
    dlat, dlng = lat2 - lat1, radians(user_lng - restaurant_lng)
    haversine = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
    distance_km = 6371 * 2 * asin(sqrt(min(1, max(0, haversine))))
    return prep_minutes + ceil(distance_km / TRAVEL_SPEED_KMH * 60)
