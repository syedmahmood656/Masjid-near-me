"""Superadmin-only API: users, assignments, and adding or editing masjid details."""
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import SuperAdmin, get_session, no_store
from app.models import Masjid, MasjidOrganiser, User
from app.routers.admin import load_admin_masjid
from app.schemas import (
    AdminMasjid,
    MasjidCreate,
    MasjidPatch,
    MasjidRef,
    OrganiserAssign,
    OrganiserOut,
    UserAdminOut,
    UserCreate,
    UserOut,
    UserPatch,
)
from app.security import hash_password

router = APIRouter(prefix="/api/admin", tags=["admin (superadmin)"], dependencies=[Depends(no_store)])

INSERT_MASJID = text(
    """
    INSERT INTO masjids (name, location, address, city, phone, facilities, source)
    VALUES (:name, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :address, :city, :phone,
            CAST(:facilities AS jsonb), 'manual')
    RETURNING id
    """
)


# ---------- masjids ----------
@router.post("/masjids", response_model=AdminMasjid, status_code=201)
async def create_masjid(
    body: MasjidCreate, _admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> AdminMasjid:
    new_id = (
        await session.execute(
            INSERT_MASJID,
            {
                "name": body.name,
                "lat": body.lat,
                "lng": body.lng,
                "address": (body.address or "").strip() or None,
                "city": (body.city or "").strip() or None,
                "phone": body.phone,
                "facilities": json.dumps(body.facilities),
            },
        )
    ).scalar_one()
    await session.commit()
    return await load_admin_masjid(session, new_id)


@router.patch("/masjids/{masjid_id}", response_model=AdminMasjid)
async def patch_masjid(
    masjid_id: int, body: MasjidPatch, _admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> AdminMasjid:
    masjid = await session.get(Masjid, masjid_id)
    if masjid is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    changes = body.model_dump(exclude_unset=True)
    for field in ("address", "city"):
        if field in changes:
            changes[field] = (changes[field] or "").strip() or None
    for field, value in changes.items():
        setattr(masjid, field, value)
    await session.commit()
    return await load_admin_masjid(session, masjid_id)


# ---------- users ----------
async def _users_out(session: AsyncSession, users: list[User]) -> list[UserAdminOut]:
    rows = await session.execute(
        select(MasjidOrganiser.user_id, Masjid.id, Masjid.name, Masjid.city)
        .join(Masjid, Masjid.id == MasjidOrganiser.masjid_id)
        .where(MasjidOrganiser.user_id.in_([u.id for u in users]))
        .order_by(Masjid.name)
    )
    by_user: dict[int, list[MasjidRef]] = {}
    for user_id, mid, name, city in rows:
        by_user.setdefault(user_id, []).append(MasjidRef(id=mid, name=name, city=city))
    return [
        UserAdminOut(**UserOut.model_validate(u, from_attributes=True).model_dump(), masjids=by_user.get(u.id, []))
        for u in users
    ]


@router.get("/users", response_model=list[UserAdminOut])
async def list_users(_admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]) -> list[UserAdminOut]:
    users = (await session.scalars(select(User).order_by(User.role.desc(), User.email))).all()
    return await _users_out(session, list(users))


@router.post("/users", response_model=UserAdminOut, status_code=201)
async def create_user(
    body: UserCreate, _admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> UserAdminOut:
    user = User(email=body.email, password_hash=hash_password(body.password), role=body.role)
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=409, detail="A user with that email already exists") from None
    return (await _users_out(session, [user]))[0]


@router.patch("/users/{user_id}", response_model=UserAdminOut)
async def patch_user(
    user_id: int, body: UserPatch, admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> UserAdminOut:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if body.is_active is False and user.id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password is not None:
        user.password_hash = hash_password(body.password)  # also signs the user out everywhere
    await session.commit()
    return (await _users_out(session, [user]))[0]


# ---------- assignments ----------
async def _organisers(session: AsyncSession, masjid_id: int) -> list[OrganiserOut]:
    users = await session.scalars(
        select(User)
        .join(MasjidOrganiser, MasjidOrganiser.user_id == User.id)
        .where(MasjidOrganiser.masjid_id == masjid_id)
        .order_by(User.email)
    )
    return [OrganiserOut(id=u.id, email=u.email, is_active=u.is_active) for u in users]


@router.get("/masjids/{masjid_id}/organisers", response_model=list[OrganiserOut])
async def list_organisers(
    masjid_id: int, _admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> list[OrganiserOut]:
    if await session.get(Masjid, masjid_id) is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    return await _organisers(session, masjid_id)


@router.post("/masjids/{masjid_id}/organisers", response_model=list[OrganiserOut])
async def assign_organiser(
    masjid_id: int,
    body: OrganiserAssign,
    _admin: SuperAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[OrganiserOut]:
    if await session.get(Masjid, masjid_id) is None:
        raise HTTPException(status_code=404, detail="Masjid not found")
    user = await session.get(User, body.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role != "organiser":
        raise HTTPException(status_code=422, detail="Only organiser accounts can be assigned to a masjid")
    if await session.get(MasjidOrganiser, (user.id, masjid_id)) is None:
        session.add(MasjidOrganiser(user_id=user.id, masjid_id=masjid_id))
        await session.commit()
    return await _organisers(session, masjid_id)


@router.delete("/masjids/{masjid_id}/organisers/{user_id}", status_code=204)
async def unassign_organiser(
    masjid_id: int, user_id: int, _admin: SuperAdmin, session: Annotated[AsyncSession, Depends(get_session)]
) -> None:
    result = await session.execute(
        delete(MasjidOrganiser).where(MasjidOrganiser.masjid_id == masjid_id, MasjidOrganiser.user_id == user_id)
    )
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="That organiser is not assigned to this masjid")
    await session.commit()
