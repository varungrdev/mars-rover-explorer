"""Mars Rover Explorer - FastAPI application (API + server-rendered frontend)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from enum import Enum
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import ALLOWED_IMAGE_HOSTS, BASE_DIR, ROVERS
from .enhancer import ImageEnhancer
from .nasa_client import MarsRoverClient, UpstreamError, summarize_manifest

logging.basicConfig(level=logging.INFO)

MAX_IMAGE_BYTES = 20 * 1024 * 1024
DATE_RE = r"^\d{4}-\d{2}-\d{2}$"
CAMERA_RE = r"^[A-Za-z0-9_]{2,40}$"


class Rover(str, Enum):
    perseverance = "perseverance"
    curiosity = "curiosity"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.client = MarsRoverClient()
    app.state.enhancer = ImageEnhancer()
    app.state.http = httpx.AsyncClient(timeout=30.0, follow_redirects=False,
                                       headers={"User-Agent": "mars-rover-explorer/1.0"})
    yield
    await app.state.client.close()
    await app.state.http.aclose()


app = FastAPI(title="Mars Rover Explorer", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


def _client(request: Request) -> MarsRoverClient:
    return request.app.state.client


async def _call(coro):
    try:
        return await coro
    except UpstreamError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


# ---- pages -------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


# ---- JSON API ----------------------------------------------------------------

@app.get("/api/rovers")
async def rovers():
    """Rovers and their cameras (type / color metadata)."""
    return [{"key": k, **v} for k, v in ROVERS.items()]


@app.get("/api/rovers/{rover}/manifest")
async def manifest(request: Request, rover: Rover,
                   camera: str | None = Query(None, pattern=CAMERA_RE)):
    """Mission stats and the Earth dates on which `camera` took photos."""
    data = await _call(_client(request).manifest(rover.value))
    return summarize_manifest(data, rover.value, camera.upper() if camera else None)


@app.get("/api/rovers/{rover}/photos")
async def photos(request: Request, rover: Rover,
                 earth_date: str | None = Query(None, pattern=DATE_RE),
                 sol: int | None = Query(None, ge=0),
                 camera: str | None = Query(None, pattern=CAMERA_RE)):
    if earth_date is None and sol is None:
        raise HTTPException(422, "Provide earth_date or sol")
    items = await _call(_client(request).photos(
        rover.value, earth_date=earth_date, sol=sol, camera=camera.upper() if camera else None))
    return {"count": len(items), "photos": items}


@app.get("/api/rovers/{rover}/latest")
async def latest(request: Request, rover: Rover):
    items = await _call(_client(request).latest_photos(rover.value))
    return {"count": len(items), "photos": items}


@app.get("/api/photos/{photo_id}")
async def photo(request: Request, photo_id: int):
    return await _call(_client(request).photo(photo_id))


def _allowed_image_url(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme in ("http", "https") and any(
        host == h or host.endswith("." + h) for h in ALLOWED_IMAGE_HOSTS)


@app.get("/api/enhance", responses={200: {"content": {"image/jpeg": {}}}})
async def enhance(request: Request, url: str = Query(..., max_length=2048)):
    """Fetch a NASA rover image and return an AI-enhanced (2x super-resolved, sharpened) JPEG."""
    if not _allowed_image_url(url):
        raise HTTPException(400, "Only NASA image URLs can be enhanced")
    enhancer: ImageEnhancer = request.app.state.enhancer

    result = enhancer.cached(url)
    if result is None:
        raw = await _download_image(request.app.state.http, url)
        try:
            result = await run_in_threadpool(enhancer.enhance_bytes, raw, url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return Response(result.data, media_type="image/jpeg", headers={
        "Cache-Control": "public, max-age=86400",
        "X-Enhance-Model": result.model,
        "X-Original-Size": f"{result.original_width}x{result.original_height}",
        "X-Enhanced-Size": f"{result.width}x{result.height}",
        "Access-Control-Expose-Headers": "X-Enhance-Model, X-Original-Size, X-Enhanced-Size",
    })


async def _download_image(http: httpx.AsyncClient, url: str) -> bytes:
    # Follow redirects manually so every hop is re-checked against the allow-list.
    for _ in range(5):
        try:
            async with http.stream("GET", url) as resp:
                if resp.is_redirect:
                    url = str(resp.next_request.url) if resp.next_request else ""
                    if not _allowed_image_url(url):
                        raise HTTPException(400, "Image redirected to a non-NASA host")
                    continue
                if resp.status_code != 200:
                    raise HTTPException(502, f"Image host returned HTTP {resp.status_code}")
                chunks, size = [], 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_IMAGE_BYTES:
                        raise HTTPException(413, "Image is too large to enhance")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as exc:
            raise HTTPException(502, f"Could not download image: {exc}") from exc
    raise HTTPException(502, "Too many redirects")
