from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All configuration comes from environment variables (see .env.example)."""

    model_config = SettingsConfigDict(extra="ignore")

    database_url: str = "postgresql+asyncpg://namaz:namaz@localhost:5432/namaz"

    contact_email: str = "unset@example.org"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    nominatim_country_codes: str = ""

    overpass_refresh_days: int = Field(30, ge=1)
    overpass_min_interval: float = Field(2.0, ge=0)  # seconds between outgoing Overpass calls
    overpass_timeout: float = Field(35.0, gt=0)
    overpass_min_fetch_radius_m: int = 5000
    overpass_max_fetch_radius_m: int = 25000

    nominatim_min_interval: float = Field(1.0, ge=0)  # Nominatim policy: max 1 req/sec
    nominatim_timeout: float = Field(10.0, gt=0)
    nominatim_max_waiters: int = Field(5, ge=1)
    geocode_cache_ttl: int = Field(86400, ge=0)
    geocode_cache_size: int = Field(1000, ge=1)

    default_radius_km: float = 3.0
    max_radius_km: float = 25.0
    max_results: int = 100

    app_timezone: str = "Asia/Kolkata"

    # --- admin panel ---
    jwt_secret: str = ""  # empty = random per process (logins end on restart); set it in production
    access_token_minutes: int = Field(15, ge=1)
    refresh_token_days: int = Field(7, ge=1)
    cookie_secure: bool = False  # set true when served over https
    superadmin_email: str = ""
    superadmin_password: str = ""
    login_max_failures: int = Field(5, ge=1)  # per (client, email) inside the window
    login_max_failures_per_ip: int = Field(30, ge=1)
    login_window_seconds: int = Field(900, ge=1)

    upload_dir: str = "/uploads"
    max_photo_bytes: int = 3 * 1024 * 1024
    photo_max_dimension: int = Field(1280, ge=200)

    # --- optional Google Places enrichment (feature flag: an empty key disables everything) ---
    google_places_api_key: str = ""
    google_places_url: str = "https://places.googleapis.com/v1"
    google_places_timeout: float = Field(10.0, gt=0)
    google_places_min_interval: float = Field(0.2, ge=0)  # seconds between outgoing Google calls
    google_places_refresh_days: int = Field(30, ge=1)
    google_places_fetch_radius_m: int = Field(5000, ge=500, le=50000)  # search circle around a grid cell's centre
    google_places_cell_degrees: float = Field(0.02, gt=0)  # grid cell size (about 2.2 km); one paid search per cell per refresh
    google_places_max_searches_per_day: int = Field(200, ge=0)  # cost guard, per API process
    google_places_max_photos_per_day: int = Field(1000, ge=0)
    google_places_match_distance_m: int = Field(50, ge=1)
    google_places_fill_contact: bool = True  # copy a missing phone/address from Google onto a masjid
    google_photo_cache_dir: str = "/cache/google-photos"
    google_photo_width: int = Field(1000, ge=100, le=4800)

    @property
    def google_places_enabled(self) -> bool:
        return bool(self.google_places_api_key.strip())

    @property
    def user_agent(self) -> str:
        return f"NamazFinder/2.0 (SIO Telangana masjid finder; contact: {self.contact_email})"


@lru_cache
def get_settings() -> Settings:
    return Settings()
