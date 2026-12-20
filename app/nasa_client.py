"""Async client for the Mars rover photos API, with a small in-memory TTL cache."""

from __future__ import annotations

import time
from typing import Any

import httpx

from .config import CACHE_TTL_SECONDS, ROVERS, UPSTREAM_API, camera_aliases


class UpstreamError(Exception):
    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class MarsRoverClient:
    def __init__(self, base_url: str = UPSTREAM_API, ttl: int = CACHE_TTL_SECONDS,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.ttl = ttl
        self._cache: dict[str, tuple[float, Any]] = {}
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": "mars-rover-explorer/1.0"},
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.ttl:
            return hit[1]
        try:
            resp = await self._client.get(f"{self.base_url}{path}", params=params)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Could not reach the rover API: {exc}") from exc
        if resp.status_code == 404:
            raise UpstreamError("Not found", 404)
        if resp.status_code >= 400:
            raise UpstreamError(f"Rover API returned HTTP {resp.status_code}")
        data = resp.json()
        self._cache[key] = (time.monotonic(), data)
        if len(self._cache) > 500:  # crude bound on memory
            oldest = sorted(self._cache.items(), key=lambda kv: kv[1][0])[:100]
            for k, _ in oldest:
                self._cache.pop(k, None)
        return data

    # ---- public API -------------------------------------------------------

    async def photos(self, rover: str, *, earth_date: str | None = None, sol: int | None = None,
                     camera: str | None = None) -> list[dict]:
        name = ROVERS[rover]["name"]
        aliases = camera_aliases(rover, camera) if camera else None
        # A grouped camera spans several upstream names: fetch the day once and filter locally.
        upstream_cam = camera if aliases == {camera} else None
        data = await self._get(f"/rovers/{name}/photos",
                               {"earth_date": earth_date, "sol": sol, "camera": upstream_cam})
        photos = [slim_photo(p) for p in data.get("photos", [])]
        if aliases and upstream_cam is None:
            photos = [p for p in photos if p["camera"] in aliases]
        return photos

    async def latest_photos(self, rover: str) -> list[dict]:
        name = ROVERS[rover]["name"]
        data = await self._get(f"/rovers/{name}/latest_photos")
        return [slim_photo(p) for p in data.get("latest_photos", [])]

    async def photo(self, photo_id: int) -> dict:
        data = await self._get(f"/photos/{photo_id}")
        return slim_photo(data["photo"])

    async def manifest(self, rover: str) -> dict:
        data = await self._get(f"/manifests/{rover}")
        return data["photo_manifest"]


def slim_photo(p: dict) -> dict:
    cam = p.get("camera") or {}
    rover = p.get("rover") or {}
    return {
        "id": p.get("id"),
        "sol": p.get("sol"),
        "earth_date": p.get("earth_date"),
        "img_src": p.get("img_src"),
        "camera": cam.get("name"),
        "camera_full_name": cam.get("full_name"),
        "rover": rover.get("name"),
    }


def summarize_manifest(manifest: dict, rover: str, camera: str | None = None) -> dict:
    """Mission stats plus the Earth dates that have photos (optionally for one camera).

    `camera_days` counts, for each camera in our config, the days on which any of
    its upstream names took photos.
    """
    days = manifest.get("photos", [])
    groups = {c["abbr"]: camera_aliases(rover, c["abbr"]) for c in ROVERS[rover]["cameras"]}
    camera_days = {abbr: 0 for abbr in groups}
    for d in days:
        cams = set(d.get("cameras") or [])
        for abbr, aliases in groups.items():
            if cams & aliases:
                camera_days[abbr] += 1
    if camera:
        wanted = camera_aliases(rover, camera)
        days = [d for d in days if wanted & set(d.get("cameras") or [])]
    dates = sorted((d["earth_date"] for d in days if d.get("earth_date")), reverse=True)
    return {
        "name": manifest.get("name"),
        "landing_date": manifest.get("landing_date"),
        "max_sol": manifest.get("max_sol"),
        "max_date": manifest.get("max_date"),
        "total_photos": manifest.get("total_photos"),
        "camera": camera,
        "camera_days": camera_days,
        "available_dates": dates,
    }
