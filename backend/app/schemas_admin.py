"""Request/response models for the admin API. All free text is stripped and length-limited."""
import datetime as dt
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from app.schemas import HHMM, DailyTiming, EidEntry, JumuahShift

PRAYER = Literal["fajr", "dhuhr", "asr", "maghrib", "isha"]
FACILITY_KEYS = {"wudu", "womens_section", "parking", "wheelchair", "ac", "janaza_facility"}
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
PHONE_RE = re.compile(r"^[0-9+()\-\s.]{5,40}$")


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _minute_precision(value: dt.time | None) -> dt.time | None:
    return value.replace(second=0, microsecond=0) if value else None


def Text(max_length: int):  # noqa: N802
    """Optional free text: length-checked first, then stripped (blank becomes None)."""
    return Annotated[str | None, Field(max_length=max_length), AfterValidator(_clean)]


Time = Annotated[dt.time | None, AfterValidator(_minute_precision)]


# ---------- auth ----------
class LoginIn(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str = Field(max_length=2000)


class UserBrief(BaseModel):
    id: int
    email: str
    role: str


class LoginOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserBrief


class MasjidBrief(BaseModel):
    id: int
    name: str
    city: str | None


class MeOut(UserBrief):
    masjids: list[MasjidBrief]


# ---------- timings ----------
class DailyIn(BaseModel):
    prayer: PRAYER
    azaan_time: Time = None
    jamaat_time: Time = None


class DailyPut(BaseModel):
    daily: list[DailyIn] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def unique_prayers(self):
        prayers = [d.prayer for d in self.daily]
        if len(set(prayers)) != len(prayers):
            raise ValueError("Each prayer may appear only once")
        return self


class JumuahIn(BaseModel):
    khutbah_time: Time = None
    jamaat_time: Time = None
    notes: Text(200) = None

    @model_validator(mode="after")
    def has_content(self):
        if self.khutbah_time is None and self.jamaat_time is None:
            raise ValueError("Each Jumu'ah shift needs a khutbah or jamaat time")
        return self


class JumuahPut(BaseModel):
    shifts: list[JumuahIn] = Field(max_length=5)


class EidIn(BaseModel):
    eid_type: Literal["fitr", "adha"]
    year: int = Field(ge=2000, le=2100)
    takbeer_time: Time = None
    jamaat_time: Time = None
    location_note: Text(200) = None
    notes: Text(500) = None

    @model_validator(mode="after")
    def has_content(self):
        if self.takbeer_time is None and self.jamaat_time is None:
            raise ValueError("Each Eid entry needs a takbeer or jamaat time")
        return self


class EidPut(BaseModel):
    entries: list[EidIn] = Field(max_length=20)

    @model_validator(mode="after")
    def unique_entries(self):
        keys = [(e.eid_type, e.year) for e in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("Each Eid type may appear only once per year")
        return self


# ---------- masjids ----------
def _facilities(value: dict) -> dict[str, bool]:
    unknown = set(value) - FACILITY_KEYS
    if unknown:
        raise ValueError(f"Unknown facilities: {', '.join(sorted(unknown))}")
    if not all(isinstance(v, bool) for v in value.values()):
        raise ValueError("Facility values must be true or false")
    return {k: True for k, v in value.items() if v}  # only enabled facilities are stored


Facilities = Annotated[dict, AfterValidator(_facilities)]


class _PhoneMixin(BaseModel):
    @field_validator("phone", check_fields=False)
    @classmethod
    def valid_phone(cls, value):
        if value is not None and not PHONE_RE.match(value):
            raise ValueError("Phone numbers may contain digits, spaces and + ( ) - . only")
        return value


class MasjidCreate(_PhoneMixin):
    name: Annotated[str, Field(min_length=2, max_length=255), AfterValidator(lambda v: v.strip())]
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    address: Text(500) = None
    city: Text(120) = None
    phone: Text(40) = None
    facilities: Facilities = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, value):
        if len(value) < 2:
            raise ValueError("Name must be at least 2 characters")
        return value


class MasjidPatch(_PhoneMixin):
    name: Annotated[str | None, Field(min_length=2, max_length=255), AfterValidator(lambda v: v.strip() if v else v)] = None
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    address: Text(500) = None
    city: Text(120) = None
    phone: Text(40) = None
    facilities: Facilities | None = None

    @model_validator(mode="after")
    def location_is_a_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be given together")
        return self


class MasjidListItem(BaseModel):
    id: int
    name: str
    address: str | None
    city: str | None
    phone: str | None
    source: str
    photo_url: str | None
    lat: float
    lng: float


class MasjidListOut(BaseModel):
    total: int
    items: list[MasjidListItem]


class OrganiserBrief(BaseModel):
    id: int
    email: str
    is_active: bool


class AdminMasjidDetail(MasjidListItem):
    facilities: dict
    daily: list[DailyTiming]
    jumuah: list[JumuahShift]
    eid: list[EidEntry]  # every year, so old entries can be corrected or removed
    organisers: list[OrganiserBrief]  # only filled for superadmins


class PhotoOut(BaseModel):
    photo_url: str | None


# ---------- users ----------
def _password(value: str) -> str:
    if len(value) < 10:
        raise ValueError("Password must be at least 10 characters")
    return value


Password = Annotated[str, Field(max_length=128), AfterValidator(_password)]


def _email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 255 or not EMAIL_RE.match(value):
        raise ValueError("Enter a valid email address")
    return value


Email = Annotated[str, AfterValidator(_email)]


class UserCreate(BaseModel):
    email: Email
    password: Password


class UserPatch(BaseModel):
    email: Email | None = None
    password: Password | None = None
    is_active: bool | None = None


class UserOut(UserBrief):
    is_active: bool
    created_at: dt.datetime
    masjid_ids: list[int]
    masjids: list[MasjidBrief]


class AssignIn(BaseModel):
    user_id: int
