"""Mars Rover Explorer - FastAPI application (API + server-rendered frontend)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from enum import Enum
from urllib.parse import parse_qs, quote, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .auth import COOKIE_NAME, SESSION_SECONDS, Authenticator, load_dotenv
from .config import ALLOWED_IMAGE_HOSTS, BASE_DIR, PROJECT_DIR, ROVERS
from .enhancer import ImageEnhancer
from .nasa_client import MarsRoverClient, UpstreamError, summarize_manifest

logging.basicConfig(level=logging.INFO)
load_dotenv(PROJECT_DIR / ".env")  # local runs; on Vercel/Render AUTH_USERS is a real env var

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


app = FastAPI(title="Mars Rover Explorer", version="1.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")
app.state.auth = Authenticator()

# ---- authentication ------------------------------------------------------------
# Everything requires a login except the login page itself, the files it needs and
# a health check for the hosting platform. There is no sign-up route.

PUBLIC_PATHS = {"/login", "/healthz", "/static/css/styles.css", "/static/js/i18n.js",
                "/static/js/login.js", "/static/locales/en.json", "/static/locales/kn.json"}


def _current_user(request: Request) -> str | None:
    return request.app.state.auth.user_from_cookie(request.cookies.get(COOKIE_NAME))


def _safe_next(target: str | None) -> str:
    """Only allow redirects back into this site (no open redirects)."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS:
        return await call_next(request)
    user = _current_user(request)
    if user is None:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Login required"}, status_code=401)
        target = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(target, safe='')}", status_code=303)
    request.state.user = user
    return await call_next(request)


@app.get("/healthz", include_in_schema=False)
async def healthz():
    return {"ok": True}


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
async def login_page(request: Request, next: str = "/"):
    if _current_user(request):
        return RedirectResponse(_safe_next(next), status_code=303)
    return _login_response(request, next)


def _login_response(request: Request, next: str, error: str = "", username: str = "", status: int = 200):
    auth: Authenticator = request.app.state.auth
    if not auth.configured and not error:
        error = "notConfigured"
    return templates.TemplateResponse(request, "login.html", {
        "next": _safe_next(next), "error": error, "username": username}, status_code=status)


@app.post("/login", include_in_schema=False)
async def login_submit(request: Request):
    body = (await request.body())[:4096].decode("utf-8", "replace")
    form = {k: v[0] for k, v in parse_qs(body, keep_blank_values=True).items()}
    username = form.get("username", "").strip()[:64]
    password = form.get("password", "")[:256]
    nxt = form.get("next", "/")
    auth: Authenticator = request.app.state.auth
    client = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "")

    if not auth.configured:
        return _login_response(request, nxt, "notConfigured", username, 503)
    if auth.locked_out(f"{username}|{client}"):
        return _login_response(request, nxt, "locked", username, 429)
    if not await run_in_threadpool(auth.check, username, password, client):
        return _login_response(request, nxt, "invalid", username, 401)

    resp = RedirectResponse(_safe_next(nxt), status_code=303)
    secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
    resp.set_cookie(COOKIE_NAME, auth.issue(username), max_age=SESSION_SECONDS,
                    httponly=True, samesite="lax", secure=secure, path="/")
    return resp


@app.post("/logout", include_in_schema=False)
async def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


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
    return templates.TemplateResponse(request, "index.html", {"user": request.state.user})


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
