import datetime as dt
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, PlainSerializer, field_validator, model_validator


class Directions(BaseModel):
    google: str
    apple: str
    osm: str


class NextJamaat(BaseModel):
    prayer: str
    time: str  # "HH:MM", 24-hour, local time of the masjid


class PhotoCredit(BaseModel):
    """Author credit that Google requires next to its photos."""

    name: str | None = None
    uri: str | None = None


class MasjidNearby(BaseModel):
    id: int
    name: str
    address: str | None
    city: str | None
    distance_m: int
    lat: float
    lng: float
    photo_url: str | None
    photo_credit: PhotoCredit | None = None
    facilities: dict
    has_timings: bool
    next_jamaat: NextJamaat | None


class NearbyResponse(BaseModel):
    count: int
    radius_km: float
    masjids: list[MasjidNearby]


class MasjidDetail(BaseModel):
    id: int
    name: str
    address: str | None
    city: str | None
    phone: str | None
    facilities: dict
    source: str
    photo_url: str | None
    photo_credit: PhotoCredit | None = None
    google_attribution: bool = False
    lat: float
    lng: float
    directions: Directions
    created_at: dt.datetime
    updated_at: dt.datetime


class SearchResult(BaseModel):
    id: int
    name: str
    address: str | None
    city: str | None
    lat: float
    lng: float


class GeocodePlace(BaseModel):
    name: str
    lat: float
    lng: float


# ---------- timings ----------
HHMM = Annotated[dt.time, PlainSerializer(lambda t: t.strftime("%H:%M"), return_type=str)]


class DailyTiming(BaseModel):
    prayer: str
    azaan_time: HHMM | None
    jamaat_time: HHMM | None


class JumuahShift(BaseModel):
    shift: int
    khutbah_time: HHMM | None
    jamaat_time: HHMM | None
    notes: str | None


class EidEntry(BaseModel):
    eid_type: str
    year: int
    takbeer_time: HHMM | None
    jamaat_time: HHMM | None
    location_note: str | None
    notes: str | None


class TimingsResponse(BaseModel):
    masjid_id: int
    timezone: str
    has_timings: bool
    daily: list[DailyTiming]  # always the five prayers, in order; times are null when not entered
    daily_updated_at: dt.datetime | None
    jumuah: list[JumuahShift]
    jumuah_updated_at: dt.datetime | None
    eid: list[EidEntry]  # current and upcoming year only
    eid_updated_at: dt.datetime | None


# ---------- admin ----------
FACILITY_KEYS = ("wudu", "womens_section", "parking", "wheelchair", "ac", "janaza_facility")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+\-() .,/]{3,60}$")


def _clean_time(value: dt.time) -> dt.time:
    if value.tzinfo is not None:
        raise ValueError("Use a plain local time such as 16:30")
    return value.replace(second=0, microsecond=0)


def _clean_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 255 or not _EMAIL_RE.match(value):
        raise ValueError("Enter a valid email address")
    return value


TimeIn = Annotated[dt.time, AfterValidator(_clean_time)]
EmailIn = Annotated[str, AfterValidator(_clean_email)]
Prayer = Literal["fajr", "dhuhr", "asr", "maghrib", "isha"]
Text200 = Annotated[str, Field(max_length=200)]


class LoginIn(BaseModel):
    email: EmailIn
    password: Annotated[str, Field(min_length=1, max_length=200)]


class UserOut(BaseModel):
    id: int
    email: str
    role: str
    is_active: bool
    created_at: dt.datetime


class MasjidRef(BaseModel):
    id: int
    name: str
    city: str | None


class MeOut(UserOut):
    masjids: list[MasjidRef]


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class AdminMasjid(BaseModel):
    id: int
    name: str
    address: str | None
    city: str | None
    phone: str | None
    facilities: dict
    source: str
    photo_url: str | None
    lat: float
    lng: float
    has_timings: bool
    updated_at: dt.datetime


class AdminMasjidList(BaseModel):
    total: int
    items: list[AdminMasjid]


class DailyTimingIn(BaseModel):
    prayer: Prayer
    azaan_time: TimeIn | None = None
    jamaat_time: TimeIn | None = None

    @model_validator(mode="after")
    def _jamaat_after_azaan(self):
        if self.azaan_time and self.jamaat_time and self.jamaat_time < self.azaan_time:
            raise ValueError(f"{self.prayer}: jamaat cannot be earlier than azaan")
        return self


class DailyTimingsIn(BaseModel):
    """Prayers left out of the list keep their current values; a prayer sent with both times empty is cleared."""

    timings: Annotated[list[DailyTimingIn], Field(min_length=1, max_length=5)]

    @field_validator("timings")
    @classmethod
    def _unique(cls, items: list[DailyTimingIn]):
        if len({i.prayer for i in items}) != len(items):
            raise ValueError("Each prayer may appear only once")
        return items


class JumuahShiftIn(BaseModel):
    khutbah_time: TimeIn | None = None
    jamaat_time: TimeIn | None = None
    notes: Text200 | None = None

    @model_validator(mode="after")
    def _has_time(self):
        if self.khutbah_time is None and self.jamaat_time is None:
            raise ValueError("Each Jumu'ah shift needs a khutbah or jamaat time")
        if self.khutbah_time and self.jamaat_time and self.jamaat_time < self.khutbah_time:
            raise ValueError("Jamaat cannot be earlier than the khutbah")
        return self


class JumuahIn(BaseModel):
    """Replaces all shifts; their order becomes shift 1, 2, 3... An empty list clears them."""

    shifts: Annotated[list[JumuahShiftIn], Field(max_length=5)]


class EidEntryIn(BaseModel):
    eid_type: Literal["fitr", "adha"]
    year: Annotated[int, Field(ge=2000, le=2100)]
    takbeer_time: TimeIn | None = None
    jamaat_time: TimeIn | None = None
    location_note: Text200 | None = None
    notes: Annotated[str, Field(max_length=500)] | None = None

    @model_validator(mode="after")
    def _has_time(self):
        if self.takbeer_time is None and self.jamaat_time is None:
            raise ValueError("Each Eid entry needs a takbeer or jamaat time")
        return self


class EidIn(BaseModel):
    """Replaces the entries for the current and next year (the years the public page shows)."""

    entries: Annotated[list[EidEntryIn], Field(max_length=8)]

    @field_validator("entries")
    @classmethod
    def _unique(cls, items: list[EidEntryIn]):
        if len({(i.eid_type, i.year) for i in items}) != len(items):
            raise ValueError("Each Eid type and year may appear only once")
        return items


def _clean_facilities(value: dict) -> dict[str, bool]:
    unknown = set(value) - set(FACILITY_KEYS)
    if unknown:
        raise ValueError(f"Unknown facilities: {', '.join(sorted(unknown))}")
    if not all(isinstance(v, bool) for v in value.values()):
        raise ValueError("Facility values must be true or false")
    return {k: True for k in FACILITY_KEYS if value.get(k)}


Facilities = Annotated[dict, AfterValidator(_clean_facilities)]


def _clean_phone(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if not _PHONE_RE.match(value):
        raise ValueError("Phone numbers may contain digits, spaces and + - ( ) only")
    return value


Phone = Annotated[str | None, AfterValidator(_clean_phone)]
Name = Annotated[str, Field(min_length=2, max_length=255), AfterValidator(lambda v: v.strip())]
Address = Annotated[str, Field(max_length=500)] | None
City = Annotated[str, Field(max_length=120)] | None


class MasjidCreate(BaseModel):
    name: Name
    address: Address = None
    city: City = None
    phone: Phone = None
    facilities: Facilities = Field(default_factory=dict)
    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]


class MasjidPatch(BaseModel):
    """Only the fields that are sent change. The location is not editable here."""

    name: Name | None = None
    address: Address = None
    city: City = None
    phone: Phone = None
    facilities: Facilities | None = None

    @model_validator(mode="after")
    def _name_not_null(self):
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Name cannot be empty")
        return self


Password = Annotated[str, Field(min_length=10, max_length=128)]


class UserCreate(BaseModel):
    email: EmailIn
    password: Password
    role: Literal["organiser", "superadmin"] = "organiser"


class UserPatch(BaseModel):
    is_active: bool | None = None
    password: Password | None = None


class UserAdminOut(UserOut):
    masjids: list[MasjidRef]


class OrganiserAssign(BaseModel):
    user_id: int


class OrganiserOut(BaseModel):
    id: int
    email: str
    is_active: bool
