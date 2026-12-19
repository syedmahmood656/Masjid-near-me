# Namaz Finder v2 (SIO Telangana)

Mobile-first web app to find masjids near you (or near a chosen place) with Azaan, Jamaat, Jumu'ah and Eid
timings entered by organisers. **No prayer times are ever calculated.**

> Status: Phases 1 to 6 are complete (discovery, timings and detail view, Qibla compass, admin panel, optional
> Google Places). Hardening and final docs arrive in Phase 7. The full README is finished in Phase 7.

## Quickstart (Windows PowerShell, Docker Desktop running)

```powershell
Copy-Item .env.example .env
notepad .env                      # set POSTGRES_PASSWORD (letters/digits only) and CONTACT_EMAIL
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8080/api/health
Start-Process http://localhost:8080
```

macOS/Linux: `cp .env.example .env && docker compose up --build`.
API docs: http://localhost:8080/api/docs . Stop with `docker compose down` (add `-v` to wipe the database).

Geolocation only works on `https://` or `http://localhost`. On a phone over your LAN (`http://192.168.x.x:8080`)
"Use my location" will be refused by the browser; "Choose location manually" still works.

## What the frontend does (Phase 2)

- Home screen: **Use my location** (browser permission is requested only on click), **Choose location manually**,
  radius chips (1/3/5/10 km), List/Map toggle on phones, list and map side by side from 960 px.
- Manual location: debounced place search (Nominatim via `/api/geocode`) or **Drop a pin on the map**. The last
  manual/pin place can be remembered on this device only (with a Clear button). GPS positions are never saved.
- Masjid cards: photo (lazy) or a generated placeholder, distance, address, facility icons, next jamaat time or
  "Timings not added yet", Directions chooser (Google Maps / Apple Maps / OpenStreetMap, with your position as origin).
- Skeleton loaders, empty state (offers a wider radius), error state with retry, `aria-live` announcements.
- All UI text lives in `frontend/js/strings.js`. Leaflet is vendored in `frontend/vendor/leaflet`, so there are no
  external render-blocking requests. Drop your logo at `frontend/assets/sio-logo.png` (a placeholder ships; it hides
  itself if the file is missing).

## Masjid detail view (Phase 3)

- Open it with **View timings** (or the masjid name) on a card or map card. Bottom sheet on phones with a sticky
  action bar (Directions, Call, Share); a right-hand panel on desktop.
- **Daily** tab: azaan and jamaat for the five prayers, with the next prayer highlighted ("Next" badge, plus
  "tomorrow" after the last one). **Jumu'ah** tab: every shift with khutbah, jamaat and notes (e.g. language).
  **Eid** tab: Fitr/Adha entries for the current and next year. Anything not entered shows "not added yet" with a
  note that organisers can add it. A "Last updated" date is shown per tab.
- **Share** uses the Web Share API, or copies a link of the form `https://your-host/#/masjid/12` (never any
  coordinates). Opening such a link goes straight to that masjid; browser Back closes the sheet.
- Only timings entered by organisers are ever shown; nothing is calculated.

## Qibla compass (Phase 4)

- Open it from the **Qibla** button in the header or in a masjid's action bar. It uses your current or chosen
  search location; if there is none it asks you to share your location or choose a place. A location found inside
  the compass is kept in memory only: it is not saved and no search is run with it.
- The bearing to the Kaaba (21.4225, 39.8262) is the great-circle bearing, shown in degrees with a compass point
  (e.g. "283° WNW") and the distance. The dial rotates with your phone; a green zone at the top and a banner
  ("Aligned: you are facing the Qibla") appear within 5 degrees, with a short vibration where supported.
- **iOS** (and any browser that offers `DeviceOrientationEvent.requestPermission`): tap **Enable compass**; uses
  `webkitCompassHeading`. **Android/Chrome**: the `deviceorientationabsolute` event. Readings are tilt-compensated
  (works held flat or upright), corrected for landscape and smoothed.
- **No compass, permission declined, or insecure page:** a fixed north-up dial with the numeric bearing, plus a map
  with a great-circle line to the Kaaba, and a plain-language explanation.
- Phones only expose compass readings and location to **https** pages (or `localhost`). To test on a phone, put
  the app behind an HTTPS tunnel or a real certificate.

## Admin panel (Phase 5)

Open **http://localhost:8080/admin/**.

**First sign-in.** Set `SUPERADMIN_EMAIL` and `SUPERADMIN_PASSWORD` (at least 10 characters) in `.env` before the
first start. On startup the API creates that superadmin if no superadmin exists yet; it never overwrites or resets
an existing one. Also set `JWT_SECRET` (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). If you leave
it empty a random secret is used and everyone is signed out whenever the API restarts. If you are upgrading an existing
`.env`, copy the new "Admin panel" block from `.env.example`, then `docker compose up --build -d`.

**Create an organiser and give them a masjid.** Sign in as the superadmin, then:
1. **Users, Add a user:** email, a password of at least 10 characters, role *Organiser*. Share the password privately.
2. **Masjids, Add a masjid** (only if it is not already listed from OpenStreetMap), or find it in the list.
3. **Assignments:** search the masjid, pick the organiser, **Assign**.

The organiser signs in and sees only their masjid(s): **Daily** (azaan and jamaat with time pickers), **Jumu'ah**
(add or remove shifts), **Eid** (Fitr and Adha for this year and next), **Photo** (JPEG, PNG or WebP, up to 3 MB).
Saving again with the same times refreshes "Last updated", which organisers can use to confirm the times are current.
Superadmins can also edit a masjid's name, address, city, phone and facilities; organisers cannot.

**How access is enforced (server side, not just the UI).**
- Every `/api/admin` endpoint needs a bearer token. Editing endpoints go through one dependency that returns **403** for
  any masjid the organiser is not assigned to (the same answer whether or not that id exists). Superadmin-only
  endpoints return 403 to organisers.
- Access tokens last 15 minutes and are kept in memory only. A 7-day refresh token is an `HttpOnly`, `SameSite=Strict`
  cookie scoped to `/api/admin`, so a page reload signs back in without JavaScript ever seeing the token.
- Deactivating a user, or changing their password, ends their sessions immediately (accounts are checked on every request).
- Sign-in is rate limited: 5 failed attempts per client and email, 30 per client, per 15 minutes (`429` with `Retry-After`).
  Passwords are hashed with Argon2; unknown emails take the same time as wrong passwords.
- Photos are decoded and re-encoded server side (JPEG, longest side 1280 px). That drops EXIF/GPS data and anything that
  is not pixels. Files are stored in the `uploads` volume and served by Nginx from `/uploads/`.
- Set `COOKIE_SECURE=true` once the site is served over https.

| Endpoint | Who |
|---|---|
| `POST /api/admin/login`, `/refresh`, `/logout`; `GET /api/admin/me` | anyone / signed in |
| `GET /api/admin/masjids` (own masjids; all for superadmin, `?q=` search), `GET /api/admin/masjids/{id}` | assigned organiser or superadmin |
| `PUT /api/admin/masjids/{id}/timings`, `/jumuah`, `/eid`; `POST` or `DELETE .../photo` | assigned organiser or superadmin |
| `GET/POST/PATCH /api/admin/users`; `POST /api/admin/masjids`; `PATCH /api/admin/masjids/{id}`; `GET/POST /api/admin/masjids/{id}/organisers`; `DELETE .../organisers/{user_id}` | superadmin only |

Save semantics: **Daily** `PUT` changes only the prayers sent (a prayer with both times empty is cleared). **Jumu'ah**
`PUT` replaces all shifts (their order becomes shift 1, 2, ...). **Eid** `PUT` replaces the entries for the current and
next year only; older years are kept.

## Google Places enrichment (Phase 6, optional)

Off by default. With `GOOGLE_PLACES_API_KEY` empty the app makes no Google calls and behaves exactly as before.

**Turn it on.** In Google Cloud create a key, enable **Places API (New)**, restrict the key to that API (and to your
server's IP if it is static), and set a billing budget alert. Put it in `.env` and restart the API. Nothing else to do.

**What it does.** During a nearby search the API runs one Google *Nearby Search* (type `mosque`) for the ~2 km grid cell
you are in, and merges the result into the masjids already loaded from OpenStreetMap:
- A Google place within ~50 m of an existing masjid with a similar name is **linked** to it (`google_place_id` is stored).
  Within ~15 m it is treated as the same building whatever the name. Names in another script (Urdu or Telugu against
  English) match only when almost on the same spot. Existing name, address and phone always win; Google only fills gaps.
- A place with no match is added as a new masjid (`source = google`). A second Google listing of the same masjid is skipped.
- Its photo is shown through **`GET /api/masjids/{id}/photo`**, which fetches and caches the image on the server
  (volume `photocache`, refreshed after 30 days). The API key never reaches the browser, and an organiser-uploaded photo
  is never replaced by a Google one.
- Google's required **attribution** is shown: the photo author on every Google photo, and a "details from Google Maps" note.
- Google failures, quota errors or timeouts are logged (status only) and ignored; OSM results are served as usual.
  If OpenStreetMap's Overpass is unreachable, Google can still supply masjids.

**Cost controls.** One paid search per grid cell per 30 days (the cell, not your exact position, is what Google sees),
fixed minimal field mask, photos fetched once and cached, and per-day caps (`GOOGLE_PLACES_MAX_SEARCHES_PER_DAY`,
`GOOGLE_PLACES_MAX_PHOTOS_PER_DAY`, per API process). Phone numbers are in a pricier Google tier; set
`GOOGLE_PLACES_FILL_CONTACT=false` to skip copying phone and address (photos and place ids still work).

**Please check Google's terms before enabling it.** I am not a lawyer; these are the points I would verify:
Google's Maps Platform terms limit how long Places content (names, addresses, phone numbers, photos) may be cached,
other than place ids, and restrict showing Places content over a non-Google map (this app uses OpenStreetMap tiles).
Copying Google addresses and phone numbers into your own database, as this phase does by default, is the part most
likely to conflict. `GOOGLE_PLACES_FILL_CONTACT=false` reduces it; running without the key avoids it entirely.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/masjids/nearby?lat=&lng=&radius_km=` | Masjids sorted by distance (default 3 km, max 25). Fetches from OpenStreetMap Overpass on first use of an area, then serves from PostGIS. |
| `GET /api/masjids/{id}` | Details + ready-made Google / Apple / OSM direction URLs |
| `GET /api/masjids/{id}/timings` | Daily (always the 5 prayers, nulls where not entered), Jumu'ah shifts, Eid for current and next year, `updated_at` per section |
| `GET /api/geocode?q=` | Nominatim proxy (cached, max 1 outgoing request/second) |
| `GET /api/search?q=` | Search stored masjids by name or city |
| `GET /api/health` | Liveness + DB check |

## Tests

Backend (needs PostGIS; runs the migrations itself). With Docker running:

```powershell
docker compose exec db psql -U namaz -d namaz -c "CREATE DATABASE namaz_test;"
$pw = (Select-String -Path .env -Pattern '^POSTGRES_PASSWORD=(.*)$').Matches.Groups[1].Value
docker compose exec -e "TEST_DATABASE_URL=postgresql+asyncpg://namaz:$pw@db:5432/namaz_test" api python -m pytest -q
```

Frontend helpers (Node 20+):

```powershell
node --test frontend/tests/util.test.mjs frontend/tests/admin.test.mjs
```

## Design decisions / defaults

- **"Next prayer"** compares the masjid's local time (`APP_TIMEZONE`, default Asia/Kolkata, not the visitor's clock)
  with each prayer's jamaat time, falling back to the azaan time if no jamaat is entered.
- **Eid years:** the API returns the current and the following calendar year (Eid dates move about 11 days earlier
  each Gregorian year, so organisers will enter both).
- **Nearby cards** show the next jamaat *today* only; after the last jamaat of the day the line is simply empty.
- **True vs magnetic north:** Qibla bearings are measured from true north while a phone compass reads magnetic
  north. The difference (declination) is about 0 to 1 degree in Telangana but can reach 20 degrees elsewhere; the
  app shows a note and does not apply a declination model.
- **Alignment tolerance** is 5 degrees (`ALIGN_TOLERANCE_DEG` in `frontend/js/util.js`).

- **Async SQLAlchemy 2.x** (asyncpg). Spatial queries use raw PostGIS SQL; the schema is in Alembic.
- **`masjids.osm_id` is a string like `node/123` or `way/456`**, because OSM ids are only unique per element type.
- **Overpass refresh:** a search is "covered" if a stored fetch (5 to 25 km radius) fully contains the requested
  circle and is younger than `OVERPASS_REFRESH_DAYS` (30). Failed fetches are not recorded, so the next request
  retries; stored data is served meanwhile. The first search in a new area can take several seconds.
- **Re-ingestion never overwrites manual edits** (existing name/address/city/phone win; only the position follows OSM).
- **Location privacy:** lat/lng are query parameters only, rounded to 4 decimals (about 11 m) by the browser.
  Uvicorn runs with `--no-access-log`; Nginx logs `$uri` (no query string); nothing stores or logs coordinates.
- **Outbound etiquette:** descriptive User-Agent (includes `CONTACT_EMAIL`), spaced Overpass calls, Nominatim at
  1 req/sec with a bounded queue (excess gets HTTP 429) and a 24 h in-memory cache (per process).
- **Map tiles** come from the public OpenStreetMap tile server, fine for modest traffic; for heavy use switch the
  tile URL in `frontend/js/map.js` to a provider you have an agreement with (OSM's tile usage policy).
- **No marker clustering:** a search returns at most 100 masjids, which Leaflet handles comfortably.
- `NOMINATIM_COUNTRY_CODES` is empty (worldwide) by default; set `in` to bias place search to India.
- Muted text colour is `#5F6E65` (a touch darker than the suggested `#6B7A71`) so small text meets 4.5:1 contrast.
- **Admin password rules:** at least 10 characters (enforced for new users and the seeded superadmin). There is no
  self-service password reset yet; a superadmin resets passwords from Users.
- **Admin accounts live in memory-free tokens:** the login limiter and JWT checks are per API process. If you ever run
  several API workers, move the limiter to a shared store (e.g. Redis).
- **A masjid's location is not editable** after it is added: OpenStreetMap re-imports would overwrite it. Add a new
  masjid manually instead if a spot is wrong.
- **Google enrichment covers up to 20 places per grid cell** (a single Nearby Search returns at most 20, nearest first),
  so in very dense areas some masjids stay OpenStreetMap-only until you search from a nearby cell.
- **Spelling variants** beyond the matching rules (for example two different transliterations more than 15 m apart) can
  produce a duplicate; a superadmin can fix it in Masjids. The daily Google caps are per API process.
