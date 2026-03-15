"""
Commute: Google Maps Directions API for pre-commute alert, leave-now, ETA home, route alternatives.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from googlemaps import Client

from config import GOOGLE_MAPS_API_KEY

logger = logging.getLogger(__name__)

# Thresholds (minutes): if travel time > this, send "leave earlier" alert
PRE_COMMUTE_THRESHOLD_MIN = 45
LEAVE_NOW_THRESHOLD_MIN = 60


def get_directions_client() -> Optional[Client]:
    if not GOOGLE_MAPS_API_KEY:
        return None
    return Client(key=GOOGLE_MAPS_API_KEY)


def get_route(
    origin: str,
    destination: str,
    alternatives: bool = False,
) -> list[dict[str, Any]]:
    """
    Get route(s) from origin to destination. Returns list of route dicts with
    'duration_min', 'duration_text', 'distance_text', 'summary' (if available).
    """
    client = get_directions_client()
    if not client:
        return []
    try:
        dep = datetime.now(timezone.utc)
        result = client.directions(
            origin,
            destination,
            mode="driving",
            departure_time=dep,
            alternatives=alternatives,
        )
        if not result:
            return []
        out = []
        for route in result:
            leg = route.get("legs", [{}])[0]
            duration = leg.get("duration_in_traffic") or leg.get("duration", {})
            duration_min = duration.get("value", 0) // 60
            out.append({
                "duration_min": duration_min,
                "duration_text": duration.get("text", ""),
                "distance_text": leg.get("distance", {}).get("text", ""),
                "summary": route.get("summary", ""),
            })
        return out
    except Exception as e:
        logger.exception("Directions: %s", e)
        return []


def pre_commute_alert(home_address: str, work_address: str) -> Optional[dict]:
    """
    Check current travel time home -> work. If above threshold, return alert dict
    with message and route info; else None.
    """
    routes = get_route(home_address, work_address, alternatives=True)
    if not routes:
        return None
    best = routes[0]
    if best["duration_min"] <= PRE_COMMUTE_THRESHOLD_MIN:
        return None
    msg = f"Traffic alert: {best['duration_text']} to work. Consider leaving now."
    if len(routes) > 1:
        msg += f" Alternative: {routes[1]['duration_text']} via {routes[1].get('summary', 'other route')}."
    return {"message": msg, "duration_min": best["duration_min"], "routes": routes}


def leave_now_alert(home_address: str, work_address: str) -> dict:
    """Current travel time and best route for 'leave now' message."""
    routes = get_route(home_address, work_address, alternatives=True)
    if not routes:
        return {"message": "Could not get traffic data. Leave as soon as you can.", "routes": []}
    best = routes[0]
    msg = f"Leave now. Fastest route: {best['duration_text']}."
    if len(routes) > 1:
        msg += f" Or {routes[1]['duration_text']} via alternative."
    return {"message": msg, "routes": routes}


def eta_home(work_address: str, home_address: str) -> tuple[str, int]:
    """ETA from work to home. Returns (message, duration_minutes)."""
    routes = get_route(work_address, home_address, alternatives=False)
    if not routes:
        return "Traffic data unavailable. Safe trip.", 0
    r = routes[0]
    return f"ETA home: {r['duration_text']}.", r["duration_min"]
