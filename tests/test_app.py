"""Offline tests: upstream API is mocked with httpx.MockTransport."""

import cv2
import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main
from app.auth import Authenticator, hash_password, verify_password
from app.enhancer import ImageEnhancer
from app.nasa_client import MarsRoverClient, summarize_manifest

PHOTO = {
    "id": 1, "sol": 10, "earth_date": "2025-11-06",
    "camera": {"name": "NAVCAM_LEFT", "full_name": "Navigation Camera - Left"},
    "img_src": "https://mars.nasa.gov/x.jpg", "rover": {"name": "Perseverance"},
}
MANIFEST = {"photo_manifest": {
    "name": "Perseverance", "landing_date": "2021-02-18", "max_sol": 11, "max_date": "2025-11-07",
    "total_photos": 30, "photos": [
        {"sol": 10, "earth_date": "2025-11-06", "total_photos": 20, "cameras": ["NAVCAM_LEFT", "MCZ_LEFT"]},
        {"sol": 11, "earth_date": "2025-11-07", "total_photos": 10, "cameras": ["MCZ_LEFT"]},
    ]}}


def handler(request: httpx.Request) -> httpx.Response:
    p = request.url.path
    if p.endswith("/latest_photos"):
        return httpx.Response(200, json={"latest_photos": [PHOTO]})
    if p.endswith("/photos") and "/rovers/" in p:
        if request.url.params.get("camera") == "MCZ_LEFT":
            return httpx.Response(200, json={"photos": []})
        return httpx.Response(200, json={"photos": [PHOTO]})
    if "/manifests/" in p:
        return httpx.Response(200, json=MANIFEST)
    if p.endswith("/photos/1"):
        return httpx.Response(200, json={"photo": PHOTO})
    return httpx.Response(404, json={})


# Test-only credentials (low iteration count for speed); the real ones live in AUTH_USERS.
TEST_PW = {"kavithalschool": "test-pass-kavi-1", "admin": "test-pass-admin-1"}
TEST_AUTH = ",".join(f"{u}:{hash_password(p, iterations=1000)}" for u, p in TEST_PW.items())


@pytest.fixture
def anon():
    """Client that is not logged in."""
    main.app.state.auth = Authenticator(TEST_AUTH)
    with TestClient(main.app, follow_redirects=False) as c:
        c.app.state.client = MarsRoverClient(transport=httpx.MockTransport(handler))
        yield c


@pytest.fixture
def client(anon):
    """Client logged in as admin."""
    r = anon.post("/login", data={"username": "admin", "password": TEST_PW["admin"], "next": "/"})
    assert r.status_code == 303
    yield anon


def test_index_renders(client):
    r = client.get("/")
    assert r.status_code == 200 and "lang-splash" in r.text and "admin" in r.text


# ---- login ---------------------------------------------------------------------

def test_everything_requires_login(anon):
    r = anon.get("/")
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")
    for path in ["/api/rovers", "/api/rovers/curiosity/latest", "/api/photos/1",
                 "/api/enhance?url=https://mars.nasa.gov/x.jpg"]:
        assert anon.get(path).status_code == 401, path
    assert anon.get("/docs").status_code == 303
    assert anon.get("/static/js/app.js").status_code == 303  # app code is private too


def test_login_page_and_public_assets(anon):
    r = anon.get("/login")
    assert r.status_code == 200 and 'name="password"' in r.text
    for path in ["/static/css/styles.css", "/static/js/i18n.js", "/static/js/login.js",
                 "/static/locales/kn.json", "/healthz"]:
        assert anon.get(path).status_code == 200, path


@pytest.mark.parametrize("user", ["kavithalschool", "admin"])
def test_both_users_can_log_in_and_out(anon, user):
    r = anon.post("/login", data={"username": user, "password": TEST_PW[user], "next": "/#latest"})
    assert r.status_code == 303 and r.headers["location"] == "/#latest"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert anon.get("/api/rovers").status_code == 200
    assert user in anon.get("/").text
    assert anon.post("/logout").status_code == 303
    assert anon.get("/api/rovers").status_code == 401


@pytest.mark.parametrize("username,password", [
    ("admin", "wrong"), ("admin", TEST_PW["kavithalschool"]), ("nobody", "anything"), ("", ""),
    ("ADMIN", TEST_PW["admin"]),
])
def test_bad_credentials_rejected(anon, username, password):
    r = anon.post("/login", data={"username": username, "password": password})
    assert r.status_code == 401 and "login.error.invalid" in r.text
    assert anon.get("/api/rovers").status_code == 401


def test_no_signup_routes(anon):
    for path in ["/signup", "/register", "/api/users", "/api/register"]:
        assert anon.post(path, data={"username": "x", "password": "y"}).status_code in (401, 303, 404, 405)
    # even when logged in there is nothing to create accounts with
    anon.post("/login", data={"username": "admin", "password": TEST_PW["admin"]})
    for path in ["/signup", "/register", "/api/users"]:
        assert anon.post(path).status_code in (404, 405)


def test_only_the_two_allowed_users_exist():
    extra = TEST_AUTH + f",mallory:{hash_password('mallory-pass', iterations=1000)}"
    auth = Authenticator(extra)
    assert set(auth.users) == {"kavithalschool", "admin"}
    assert not auth.check("mallory", "mallory-pass")


def test_lockout_after_repeated_failures(anon):
    for _ in range(5):
        anon.post("/login", data={"username": "admin", "password": "nope"})
    r = anon.post("/login", data={"username": "admin", "password": TEST_PW["admin"]})
    assert r.status_code == 429 and "login.error.locked" in r.text


def test_tampered_or_expired_cookie_rejected():
    auth = Authenticator(TEST_AUTH)
    good = auth.issue("admin")
    assert auth.user_from_cookie(good) == "admin"
    body, sig = good.split(".")
    import base64
    forged = base64.urlsafe_b64encode(b"kavithalschool|9999999999").rstrip(b"=").decode() + "." + sig
    assert auth.user_from_cookie(forged) is None
    assert auth.user_from_cookie(good, now=10**11) is None  # expired
    # a cookie from a server with different passwords is not accepted
    other = Authenticator(f"admin:{hash_password('a-different-pass', iterations=1000)}")
    assert other.user_from_cookie(good) is None


def test_open_redirect_blocked(anon):
    for evil in ["https://evil.com", "//evil.com", "/\\evil.com"]:
        r = anon.post("/login", data={"username": "admin", "password": TEST_PW["admin"], "next": evil})
        assert r.headers["location"] == "/"
        anon.post("/logout")


def test_fails_closed_without_configuration(anon):
    main.app.state.auth = Authenticator("")
    r = anon.get("/login")
    assert "login.error.notConfigured" in r.text
    assert anon.post("/login", data={"username": "admin", "password": "x"}).status_code == 503


def test_password_hashing():
    h = hash_password("s3cret-pass", iterations=1000)
    assert h.startswith("pbkdf2_sha256$1000$") and "s3cret" not in h
    assert verify_password("s3cret-pass", h) and not verify_password("s3cret-pasS", h)
    assert hash_password("same", iterations=1000) != hash_password("same", iterations=1000)  # salted


def test_locales_have_same_keys():
    import json
    from app.config import BASE_DIR
    en = json.loads((BASE_DIR / "static/locales/en.json").read_text("utf-8"))
    kn = json.loads((BASE_DIR / "static/locales/kn.json").read_text("utf-8"))
    assert en.keys() == kn.keys()


def test_rovers(client):
    data = client.get("/api/rovers").json()
    assert {r["key"] for r in data} == {"perseverance", "curiosity"}
    assert len(next(r for r in data if r["key"] == "curiosity")["cameras"]) == 7


def test_photos_by_date_and_camera(client):
    r = client.get("/api/rovers/perseverance/photos", params={"earth_date": "2025-11-06", "camera": "navcam_left"})
    assert r.status_code == 200
    assert r.json()["photos"][0]["camera"] == "NAVCAM_LEFT"


def test_photos_validation(client):
    assert client.get("/api/rovers/perseverance/photos").status_code == 422
    assert client.get("/api/rovers/perseverance/photos?earth_date=06-11-2025").status_code == 422
    assert client.get("/api/rovers/opportunity/photos?sol=1").status_code == 422


def test_latest_and_photo(client):
    assert client.get("/api/rovers/curiosity/latest").json()["count"] == 1
    assert client.get("/api/photos/1").json()["id"] == 1
    assert client.get("/api/photos/999").status_code == 404


def test_manifest_dates_per_camera(client):
    m = client.get("/api/rovers/perseverance/manifest", params={"camera": "NAVCAM_LEFT"}).json()
    assert m["available_dates"] == ["2025-11-06"]
    assert m["camera_days"]["NAVCAM_LEFT"] == 1
    assert m["camera_days"]["MCZ_LEFT"] == 2
    assert m["camera_days"]["SKYCAM"] == 0


def test_summarize_sorted_desc():
    s = summarize_manifest(MANIFEST["photo_manifest"], "perseverance", "MCZ_LEFT")
    assert s["available_dates"] == ["2025-11-07", "2025-11-06"]


def test_curiosity_camera_groups_upstream_variants():
    manifest = {"name": "Curiosity", "photos": [
        {"sol": 1, "earth_date": "2026-01-01", "cameras": ["FHAZ_LEFT_B", "CHEMCAM_RMI"]},
        {"sol": 2, "earth_date": "2026-01-02", "cameras": ["NAV_RIGHT_A"]},
    ]}
    s = summarize_manifest(manifest, "curiosity", "FHAZ")
    assert s["available_dates"] == ["2026-01-01"]
    assert s["camera_days"]["FHAZ"] == 1 and s["camera_days"]["NAVCAM"] == 1
    assert s["camera_days"]["CHEMCAM"] == 1 and s["camera_days"]["MAST"] == 0


def test_curiosity_photos_filtered_by_group():
    def h(request):
        assert "camera" not in request.url.params  # grouped camera -> fetch whole day
        mk = lambda i, cam: {**PHOTO, "id": i, "camera": {"name": cam}}
        return httpx.Response(200, json={"photos": [mk(1, "FHAZ_LEFT_B"), mk(2, "MAHLI"), mk(3, "FHAZ_RIGHT_A")]})

    import asyncio
    c = MarsRoverClient(transport=httpx.MockTransport(h))
    got = asyncio.run(c.photos("curiosity", earth_date="2026-01-01", camera="FHAZ"))
    assert [p["id"] for p in got] == [1, 3]


def test_enhance_rejects_non_nasa(client):
    for url in ["https://evil.com/a.jpg", "http://127.0.0.1/x", "https://nasa.gov.evil.com/a.jpg", "file:///etc/passwd"]:
        assert client.get("/api/enhance", params={"url": url}).status_code == 400


def test_enhancer_upscales_and_sharpens():
    rng = np.random.default_rng(0)
    img = cv2.GaussianBlur((rng.random((64, 80, 3)) * 255).astype(np.uint8), (5, 5), 2)
    ok, buf = cv2.imencode(".jpg", img)
    res = ImageEnhancer().enhance_bytes(buf.tobytes())
    assert (res.width, res.height) == (160, 128)
    out = cv2.imdecode(np.frombuffer(res.data, np.uint8), cv2.IMREAD_GRAYSCALE)
    up = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (160, 128), interpolation=cv2.INTER_CUBIC)
    sharp = lambda a: cv2.Laplacian(a, cv2.CV_64F).var()
    assert sharp(out) > sharp(up)


def test_tiled_upsample_matches_whole_image():
    from app.enhancer import ImageEnhancer, upsample_tiled
    sr = ImageEnhancer()._sr()
    if sr is None:
        pytest.skip("super-resolution model not available")
    rng = np.random.default_rng(1)
    img = cv2.GaussianBlur((rng.random((300, 520, 3)) * 255).astype(np.uint8), (5, 5), 1.5)
    whole = sr.upsample(img).astype(int)
    tiled = upsample_tiled(sr, img, tile=128).astype(int)
    assert tiled.shape == whole.shape
    assert np.abs(tiled - whole).max() <= 2  # seams invisible


def test_enhancer_rejects_garbage():
    with pytest.raises(ValueError):
        ImageEnhancer().enhance_bytes(b"not an image")
