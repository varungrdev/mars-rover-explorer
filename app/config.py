"""Static configuration: upstream API, rovers and their cameras."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
MODELS_DIR = PROJECT_DIR / "models"

UPSTREAM_API = "https://rovers.nebulum.one/api/v1"

# Only images from these hosts may be fetched by the enhancer (prevents SSRF).
ALLOWED_IMAGE_HOSTS = ("nasa.gov",)

CACHE_TTL_SECONDS = 15 * 60

ROVERS = {
    "perseverance": {
        "name": "Perseverance",
        "cameras": [
            {"abbr": "EDL_RUCAM", "type": "edl", "color": True},
            {"abbr": "EDL_RDCAM", "type": "edl", "color": True},
            {"abbr": "EDL_DDCAM", "type": "edl", "color": True},
            {"abbr": "EDL_PUCAM1", "type": "edl", "color": True},
            {"abbr": "EDL_PUCAM2", "type": "edl", "color": True},
            {"abbr": "NAVCAM_LEFT", "type": "navigation", "color": False},
            {"abbr": "NAVCAM_RIGHT", "type": "navigation", "color": False},
            {"abbr": "MCZ_RIGHT", "type": "science", "color": True},
            {"abbr": "MCZ_LEFT", "type": "science", "color": True},
            {"abbr": "FRONT_HAZCAM_LEFT_A", "type": "engineering", "color": False},
            {"abbr": "FRONT_HAZCAM_RIGHT_A", "type": "engineering", "color": False},
            {"abbr": "REAR_HAZCAM_LEFT", "type": "engineering", "color": False},
            {"abbr": "REAR_HAZCAM_RIGHT", "type": "engineering", "color": False},
            {"abbr": "SKYCAM", "type": "atmospheric", "color": True},
            {"abbr": "SHERLOC_WATSON", "type": "science", "color": True},
        ],
    },
    "curiosity": {
        "name": "Curiosity",
        "cameras": [
            # The upstream API files Curiosity photos under per-side / per-computer names
            # (A/B = rover compute element), so each listed camera groups its variants.
            {"abbr": "FHAZ", "type": "engineering", "color": False,
             "aliases": ["FHAZ", "FHAZ_LEFT_A", "FHAZ_RIGHT_A", "FHAZ_LEFT_B", "FHAZ_RIGHT_B"]},
            {"abbr": "RHAZ", "type": "engineering", "color": False,
             "aliases": ["RHAZ", "RHAZ_LEFT_A", "RHAZ_RIGHT_A", "RHAZ_LEFT_B", "RHAZ_RIGHT_B"]},
            {"abbr": "MAST", "type": "science", "color": True,
             "aliases": ["MAST", "MAST_LEFT", "MAST_RIGHT"]},
            {"abbr": "CHEMCAM", "type": "science", "color": False,
             "aliases": ["CHEMCAM", "CHEMCAM_RMI"]},
            {"abbr": "MAHLI", "type": "science", "color": True},
            {"abbr": "MARDI", "type": "edl", "color": True},
            {"abbr": "NAVCAM", "type": "navigation", "color": False,
             "aliases": ["NAVCAM", "NAV_LEFT_A", "NAV_RIGHT_A", "NAV_LEFT_B", "NAV_RIGHT_B"]},
        ],
    },
}


def camera_aliases(rover_key: str, abbr: str) -> set[str]:
    """Upstream camera names that belong to the camera `abbr` (just itself if not grouped)."""
    for c in ROVERS[rover_key]["cameras"]:
        if c["abbr"] == abbr:
            return set(c.get("aliases", [abbr]))
    return {abbr}
