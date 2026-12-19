import datetime as dt

import pytest

from app.config import Settings
from app.security import create_token, hash_password
from app.services.accounts import seed_superadmin
from tests.conftest import PASSWORD, auth, make_user


async def test_login_success_returns_token_and_refresh_cookie(client, session):
    await make_user(session, "org@example.org")
    res = await client.post("/api/admin/login", json={"email": " Org@Example.org ", "password": PASSWORD})
    assert res.status_code == 200
    body = res.json()
    assert body["user"]["email"] == "org@example.org" and body["user"]["role"] == "organiser"
    assert "password" not in str(body)
    cookie = res.headers["set-cookie"].lower()
    assert "nf_refresh=" in cookie and "httponly" in cookie and "samesite=strict" in cookie and "path=/api/admin" in cookie


async def test_passwords_are_stored_hashed_with_argon2(session):
    user = await make_user(session, "org@example.org")
    assert user.password_hash.startswith("$argon2") and PASSWORD not in user.password_hash


@pytest.mark.parametrize(
    "email,password,active",
    [("org@example.org", "wrong-password-here", True), ("nobody@example.org", PASSWORD, True), ("off@example.org", PASSWORD, False)],
)
async def test_login_failures_are_indistinguishable(client, session, email, password, active):
    await make_user(session, "org@example.org")
    await make_user(session, "off@example.org", active=False)
    res = await client.post("/api/admin/login", json={"email": email, "password": password})
    assert res.status_code == 401
    assert res.json() == {"detail": "Incorrect email or password"}


async def test_login_is_rate_limited_per_client_and_email(client, session):
    await make_user(session, "org@example.org")
    await make_user(session, "other@example.org")
    bad = {"email": "org@example.org", "password": "nope-nope-nope"}
    for _ in range(5):
        assert (await client.post("/api/admin/login", json=bad)).status_code == 401
    blocked = await client.post("/api/admin/login", json=bad)
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    # even the right password is refused while blocked
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": PASSWORD})).status_code == 429
    # another account from the same client is not affected
    assert (await client.post("/api/admin/login", json={"email": "other@example.org", "password": PASSWORD})).status_code == 200
    # a different client address is not affected either
    other_client = await client.post(
        "/api/admin/login",
        json={"email": "org@example.org", "password": PASSWORD},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert other_client.status_code == 200


async def test_endpoints_require_a_valid_access_token(client, session):
    user = await make_user(session, "org@example.org")
    assert (await client.get("/api/admin/me")).status_code == 401
    assert (await client.get("/api/admin/me", headers={"Authorization": "Bearer junk"})).status_code == 401
    refresh_token = create_token(user, "refresh", dt.timedelta(days=1))
    assert (await client.get("/api/admin/me", headers={"Authorization": f"Bearer {refresh_token}"})).status_code == 401
    expired = create_token(user, "access", dt.timedelta(seconds=-5))
    assert (await client.get("/api/admin/me", headers={"Authorization": f"Bearer {expired}"})).status_code == 401


async def test_refresh_cookie_flow_and_logout(client, session):
    await make_user(session, "org@example.org")
    login = await client.post("/api/admin/login", json={"email": "org@example.org", "password": PASSWORD})
    client.cookies.set("nf_refresh", login.cookies["nf_refresh"], path="/api/admin")
    res = await client.post("/api/admin/refresh")
    assert res.status_code == 200
    token = res.json()["access_token"]
    assert (await client.get("/api/admin/me", headers={"Authorization": f"Bearer {token}"})).status_code == 200
    out = await client.post("/api/admin/logout")
    assert out.status_code == 204 and "nf_refresh" in out.headers["set-cookie"]
    client.cookies.clear()
    assert (await client.post("/api/admin/refresh")).status_code == 401


async def test_deactivated_user_loses_access_immediately(client, session):
    user = await make_user(session, "org@example.org")
    headers = await auth(client, "org@example.org")
    assert (await client.get("/api/admin/me", headers=headers)).status_code == 200
    user.is_active = False
    await session.commit()
    assert (await client.get("/api/admin/me", headers=headers)).status_code == 401


async def test_password_change_invalidates_old_tokens(client, session):
    user = await make_user(session, "org@example.org")
    headers = await auth(client, "org@example.org")
    user.password_hash = hash_password("a-brand-new-password")
    await session.commit()
    assert (await client.get("/api/admin/me", headers=headers)).status_code == 401


async def test_me_lists_assigned_masjids(client, session):
    from tests.conftest import assign, make_masjid

    user = await make_user(session, "org@example.org")
    mine, _other = await make_masjid(session, "Mine"), await make_masjid(session, "Not mine")
    await assign(session, user.id, mine)
    body = (await client.get("/api/admin/me", headers=await auth(client, "org@example.org"))).json()
    assert [m["name"] for m in body["masjids"]] == ["Mine"]


async def test_seed_superadmin_once(session):
    settings = Settings(superadmin_email="Boss@Example.org", superadmin_password="a-long-enough-pass")
    assert await seed_superadmin(session, settings) is True
    assert await seed_superadmin(session, settings) is False  # already exists
    from sqlalchemy import select

    from app.models import User

    users = (await session.scalars(select(User))).all()
    assert [(u.email, u.role) for u in users] == [("boss@example.org", "superadmin")]


async def test_seed_superadmin_refuses_weak_or_missing_credentials(session):
    assert await seed_superadmin(session, Settings(superadmin_email="a@b.org", superadmin_password="short")) is False
    assert await seed_superadmin(session, Settings(superadmin_email="", superadmin_password="")) is False


async def test_admin_responses_are_not_cacheable(client, session):
    await make_user(session, "org@example.org")
    res = await client.post("/api/admin/login", json={"email": "org@example.org", "password": PASSWORD})
    assert res.headers["cache-control"] == "no-store"
