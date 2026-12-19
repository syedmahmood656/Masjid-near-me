import pytest

from tests.conftest import PASSWORD, assign, auth, make_masjid, make_user


@pytest.fixture
async def boss(client, session):
    await make_user(session, "boss@example.org", role="superadmin")
    return await auth(client, "boss@example.org")


async def test_create_organiser_assign_and_organiser_can_then_edit(client, session, boss):
    mid = await make_masjid(session, "Assigned Masjid")
    created = await client.post("/api/admin/users", headers=boss, json={"email": "New@Example.org", "password": "twelve-chars-ok"})
    assert created.status_code == 201
    user = created.json()
    assert user["email"] == "new@example.org" and user["role"] == "organiser" and "password" not in str(user)

    org = await auth(client, "new@example.org", "twelve-chars-ok")
    timings = {"timings": [{"prayer": "fajr", "azaan_time": "05:00"}]}
    assert (await client.put(f"/api/admin/masjids/{mid}/timings", headers=org, json=timings)).status_code == 403

    listed = await client.post(f"/api/admin/masjids/{mid}/organisers", headers=boss, json={"user_id": user["id"]})
    assert [o["email"] for o in listed.json()] == ["new@example.org"]
    assert (await client.put(f"/api/admin/masjids/{mid}/timings", headers=org, json=timings)).status_code == 200

    again = await client.post(f"/api/admin/masjids/{mid}/organisers", headers=boss, json={"user_id": user["id"]})
    assert len(again.json()) == 1  # assigning twice is harmless

    assert (await client.delete(f"/api/admin/masjids/{mid}/organisers/{user['id']}", headers=boss)).status_code == 204
    assert (await client.put(f"/api/admin/masjids/{mid}/timings", headers=org, json=timings)).status_code == 403
    assert (await client.delete(f"/api/admin/masjids/{mid}/organisers/{user['id']}", headers=boss)).status_code == 404


async def test_user_validation_and_duplicates(client, session, boss):
    base = {"email": "a@example.org", "password": "long-enough-pass"}
    assert (await client.post("/api/admin/users", headers=boss, json=base)).status_code == 201
    assert (await client.post("/api/admin/users", headers=boss, json={**base, "email": "A@EXAMPLE.org"})).status_code == 409
    assert (await client.post("/api/admin/users", headers=boss, json={**base, "email": "b@example.org", "password": "short"})).status_code == 422
    assert (await client.post("/api/admin/users", headers=boss, json={**base, "email": "not-an-email"})).status_code == 422
    assert (await client.post("/api/admin/users", headers=boss, json={**base, "email": "c@example.org", "role": "root"})).status_code == 422


async def test_deactivate_blocks_login_and_existing_sessions(client, session, boss):
    org = await make_user(session, "org@example.org")
    headers = await auth(client, "org@example.org")
    off = await client.patch(f"/api/admin/users/{org.id}", headers=boss, json={"is_active": False})
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert (await client.get("/api/admin/me", headers=headers)).status_code == 401
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": PASSWORD})).status_code == 401
    await client.patch(f"/api/admin/users/{org.id}", headers=boss, json={"is_active": True})
    assert (await client.post("/api/admin/login", json={"email": "org@example.org", "password": PASSWORD})).status_code == 200


async def test_superadmin_cannot_deactivate_themselves(client, session, boss):
    me = (await client.get("/api/admin/me", headers=boss)).json()
    assert (await client.patch(f"/api/admin/users/{me['id']}", headers=boss, json={"is_active": False})).status_code == 400


async def test_password_reset_by_superadmin(client, session, boss):
    org = await make_user(session, "org@example.org")
    old = await auth(client, "org@example.org")
    assert (await client.patch(f"/api/admin/users/{org.id}", headers=boss, json={"password": "short"})).status_code == 422
    assert (await client.patch(f"/api/admin/users/{org.id}", headers=boss, json={"password": "a-new-password-1"})).status_code == 200
    assert (await client.get("/api/admin/me", headers=old)).status_code == 401
    await auth(client, "org@example.org", "a-new-password-1")


async def test_only_organisers_can_be_assigned(client, session, boss):
    mid = await make_masjid(session)
    other_boss = await make_user(session, "boss2@example.org", role="superadmin")
    res = await client.post(f"/api/admin/masjids/{mid}/organisers", headers=boss, json={"user_id": other_boss.id})
    assert res.status_code == 422
    assert (await client.post(f"/api/admin/masjids/{mid}/organisers", headers=boss, json={"user_id": 99999})).status_code == 404
    assert (await client.post("/api/admin/masjids/99999/organisers", headers=boss, json={"user_id": other_boss.id})).status_code == 404


async def test_users_list_shows_assignments(client, session, boss):
    org = await make_user(session, "org@example.org")
    mid = await make_masjid(session, "Listed Masjid")
    await assign(session, org.id, mid)
    users = {u["email"]: u for u in (await client.get("/api/admin/users", headers=boss)).json()}
    assert [m["name"] for m in users["org@example.org"]["masjids"]] == ["Listed Masjid"]
    assert users["boss@example.org"]["masjids"] == []


async def test_add_and_edit_masjid(client, session, boss):
    created = await client.post(
        "/api/admin/masjids", headers=boss,
        json={"name": "  Masjid-e-Test ", "lat": 18.4386, "lng": 79.1288, "city": "Karimnagar",
              "phone": "+91 98765 43210", "facilities": {"wudu": True, "parking": False}},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Masjid-e-Test" and body["source"] == "manual" and body["facilities"] == {"wudu": True}
    assert (body["lat"], body["lng"]) == (18.4386, 79.1288)

    nearby = (await client.get(f"/api/masjids/{body['id']}")).json()
    assert nearby["source"] == "manual"

    patched = await client.patch(
        f"/api/admin/masjids/{body['id']}", headers=boss,
        json={"address": "Main Road", "phone": "", "facilities": {"ac": True, "womens_section": True}},
    )
    out = patched.json()
    assert out["address"] == "Main Road" and out["phone"] is None and out["name"] == "Masjid-e-Test"
    assert out["facilities"] == {"womens_section": True, "ac": True}
    assert (out["lat"], out["lng"]) == (18.4386, 79.1288)  # location untouched


@pytest.mark.parametrize(
    "patch",
    [{"name": None}, {"name": "x"}, {"facilities": {"jacuzzi": True}}, {"facilities": {"wudu": "yes"}}, {"phone": "call me maybe"}],
)
async def test_invalid_masjid_edits_are_rejected(client, session, boss, patch):
    mid = await make_masjid(session)
    assert (await client.patch(f"/api/admin/masjids/{mid}", headers=boss, json=patch)).status_code == 422


@pytest.mark.parametrize("payload", [{"name": "A Masjid", "lat": 95, "lng": 78}, {"name": "A Masjid", "lat": 17}, {"lat": 17, "lng": 78}])
async def test_invalid_new_masjid_is_rejected(client, boss, payload):
    assert (await client.post("/api/admin/masjids", headers=boss, json=payload)).status_code == 422


async def test_patch_unknown_masjid_is_404(client, boss):
    assert (await client.patch("/api/admin/masjids/99999", headers=boss, json={"name": "Whatever"})).status_code == 404
