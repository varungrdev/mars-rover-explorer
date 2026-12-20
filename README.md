# Mars Rover Explorer

Browse real photos from NASA's **Perseverance** and **Curiosity** rovers, in **English or Kannada (ಕನ್ನಡ)**,
and sharpen them with **AI super-resolution**.

## Stack

| Layer      | Technology |
|------------|------------|
| Backend    | Python · FastAPI · httpx (async proxy + caching for `rovers.nebulum.one/api/v1`) |
| AI         | OpenCV `dnn_superres` running the **ESPCN ×2** neural network, plus denoising, CLAHE and unsharp mask |
| Frontend   | Jinja2 template · vanilla JS · CSS (no build step) |
| i18n       | JSON dictionaries in `app/static/locales/{en,kn}.json` |
| Tests      | pytest (upstream API mocked) |

## Run it

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python scripts/download_models.py   # optional – the model is downloaded on first use anyway
python run.py                       # http://127.0.0.1:8000
```

Run the tests with `pytest -q`.

Settings: `HOST` (default `127.0.0.1`, use `0.0.0.0` for LAN access), `PORT` (default `8000`), `RELOAD=1` for auto-reload.

Full step-by-step instructions for installing on another computer (Windows, macOS, Linux) are in
**`docs/Mars-Rover-Explorer-Installation-Guide.pdf`** (source: `docs/installation-guide.html`).

> OpenCV is pinned to `<5`: OpenCV 5 removed the TensorFlow importer that loads the super-resolution models.
> If the model can't be loaded, the app still enhances images using Lanczos upscaling and sharpening, and the response header `X-Enhance-Model` says which method ran.

## Features

- **Language chooser** on first visit (Kannada / English). The choice is saved in the browser and can be switched from the top bar.
- **Explore by date** in three steps: rover → camera (with type, colour or grayscale, and purpose) → Earth date.
  The date step reads the mission manifest, so it shows which dates actually have photos from that camera. If you pick a date with no photos, it suggests the nearest dates that do.
- **Latest photos** tab: the newest images from each rover, filterable by camera.
- **Enhance image using AI**: a toggle on any result grid enhances the whole page of photos, and a button in the lightbox enhances a single photo.
  Each enhanced image opens in a before/after comparison slider and can be downloaded.

## API (served by this app)

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/rovers` | Rovers and camera metadata |
| GET | `/api/rovers/{rover}/manifest?camera=` | Mission stats and the Earth dates with photos |
| GET | `/api/rovers/{rover}/photos?earth_date=&sol=&camera=` | Photos by date or sol, optionally filtered by camera |
| GET | `/api/rovers/{rover}/latest` | Latest photos |
| GET | `/api/photos/{id}` | Single photo |
| GET | `/api/enhance?url=` | AI-enhanced JPEG (accepts only `*.nasa.gov` image URLs) |

Interactive docs: http://127.0.0.1:8000/docs

## Login

The whole app (page, API, scripts) sits behind a login with exactly two accounts, `kavithalschool` and `admin`.
There is no sign-up. Credentials are **not** in this repository. The app reads salted PBKDF2 hashes from the
`AUTH_USERS` environment variable:

```powershell
python scripts/hash_password.py      # asks for both passwords, prints AUTH_USERS=...
```

- **Local:** put the printed line in a `.env` file in the project folder (git-ignored).
- **Vercel / Render:** set `AUTH_USERS` in the project's environment variables.
- If `AUTH_USERS` is missing, nobody can log in (the app fails closed).
- Sessions are signed HttpOnly cookies valid for 12 hours. After 5 wrong attempts, the username is locked for 5 minutes.
  Changing a password signs everyone out.

## Deployment

- **Vercel:** `vercel.json` (FastAPI service, entrypoint `api/index.py`) — deploy with `vercel deploy --prod`.
  Live: https://mars-rover-explorer-liart.vercel.app
- **Render:** `render.yaml` Blueprint (free web service). Dashboard → New → Blueprint → select this repo.
  Live: https://mars-rover-explorer-ot80.onrender.com. After pushing to GitHub, deploy with
  Render dashboard → Manual Deploy → Deploy latest commit. (For automatic deploys on push, install Render's GitHub app.)
  Set `AUTH_USERS` under Environment, and use `/healthz` as the health check path.

## Credits

- Rover images: NASA/JPL-Caltech (public domain), via the Mars rover photos API at rovers.nebulum.one.
- Super-resolution models: ESPCN ×2 from [fannymonori/TF-ESPCN](https://github.com/fannymonori/TF-ESPCN),
  FSRCNN ×2 from [Saafke/FSRCNN_Tensorflow](https://github.com/Saafke/FSRCNN_Tensorflow).

## Layout

```
app/
  main.py          FastAPI routes
  nasa_client.py   upstream client + TTL cache
  enhancer.py      AI enhancement pipeline
  config.py        rovers & cameras
  templates/index.html
  static/{css,js,locales}/
models/            super-resolution model files (.pb)
scripts/download_models.py
tests/test_app.py
```
