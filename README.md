# ai-crm-tracker

Private CRM and vehicle tracking for Desilets Landworks, run with Docker Compose. It
implements the *CRM User Requirements* (customers, properties, pricing, quotes, agreements,
snow events, jobs, invoices, payments, photos, activity history, dashboard and reports).

| App | What it does | URL |
| --- | --- | --- |
| **crm** | Customers, properties, pricing, quotes, agreements, jobs, billing, photos, reports | http://127.0.0.1:8001/docs |
| **tracking** | Vehicles, trips to job sites, live GPS positions | http://127.0.0.1:8002/docs |
| pgAdmin | Browse the databases | http://127.0.0.1:5050 |

Both apps share one Postgres server but each has **its own database** (`crm`, `tracking`).
This step builds the API and data model. A web UI on top of the API is the next step.

## First run

```bash
cp .env.example .env      # set real passwords; see "Security" for BIND_ADDRESS
docker compose up --build -d
```

Each app applies its database migrations on startup. Then create the first login (an
admin, who can add the other users):

```bash
docker compose exec crm python -m app.cli create-user you@example.com "Your Name" --admin
```

Open http://127.0.0.1:8001/docs, call `POST /auth/login` with that email and password,
click **Authorize** and paste the `access_token`. Every other request needs that token
(`Authorization: Bearer <token>`), on both apps.

Forgot a password? `docker compose exec crm python -m app.cli set-password you@example.com`

> **Upgrading from the earlier version of this project:** the CRM was rebuilt from
> scratch for the requirements. Old CRM data is not carried over, and Postgres now
> stores its files in `./data/postgres` instead of the `pgdata` Docker volume. Start
> fresh with `docker compose down`, then `docker volume rm ai-crm-tracker_pgdata`
> (this deletes the old data), then `docker compose up --build`.

## Demo data

To try the apps or show them off, fill an **empty** CRM with made-up data:

```bash
docker compose exec crm python -m app.cli seed-demo
docker compose exec tracking python -m app.seed you@example.com   # asks for your CRM password
```

- The CRM gets customers (60 by default, `--customers 1-100`), contacts, properties,
  quotes, agreements with snowfall-tier prices, the last two winters' snow events, jobs
  of every type (snow, excavation, retaining wall, hardscape, grading, land clearing,
  hauling) with their type-specific details, priced from the agreements, callbacks, invoices, payments, activity history, a few
  hardscape projects, four staff logins and demo photos. Tracking gets five vehicles,
  a trip for each recent job and GPS positions.
- **No table gets more than 100 rows.**
- Everything is invented: names, companies, streets and `@example.com` emails come from
  [Faker](https://faker.readthedocs.io/), phone numbers use the fictional `555-01xx` range, and
  the streets are placed in towns around Burlington, VT, each with its own address and map
  coordinates. The newest storm's work is left unbilled and partly under way, so there
  is something to invoice and dispatch.
- Both commands refuse to run if there is data already (any customer in the CRM, any
  vehicle in tracking), so they never mix with real records. To start over, recreate
  the databases: `docker compose down`, then empty `data/postgres/` (this deletes
  **all** data, real or not).
- `--random-seed 42` gives the same data every time. `--no-photos` skips the photo files.
- The staff logins (`owen@example.com` and so on) have random passwords; set one with
  `set-password` to log in as them.

## Folders

```
data/postgres/        database files (Postgres)
data/photos/          uploaded property photos (property-<id>/<uuid>.jpg)
data/backups/         backups from scripts/backup.sh
db/init/              creates the crm and tracking databases on first start
pgadmin/servers.json  pre-registers the Postgres server in pgAdmin
scripts/backup.sh     backs up both databases and the photos
scripts/routes_doc.py writes documentation/routes.md from the apps' OpenAPI specs
documentation/        ERD diagrams (ERD.md) and the API route reference (routes.md)
services/
  crm/
    app/models/       tables, one file per area (customers, properties, pricing, work, billing)
    app/schemas/      request and response shapes
    app/routers/      API endpoints
    app/cli.py        user admin commands and seed-demo
    app/seed.py       made-up demo data
    migrations/       Alembic migrations for the crm database
    tests/            pytest suite
  tracking/
    app/              FastAPI app (auth.py, cache.py for Redis, crm_client.py, seed.py)
    migrations/       Alembic migrations for the tracking database
```

`data/` is not committed to git (only the empty folders are).

## Data model (crm database)

Diagram of every table and how they connect: [documentation/ERD.md](documentation/ERD.md).

**Customers and contacts**

- `customers`: name, company, residential/commercial, **status** (`lead`, `quoted`,
  `active`, `inactive`, `lost`), preferred contact method (phone/text/email), lead source,
  first-contacted and follow-up dates, billing address, billing terms (due on receipt,
  net 15/30/45/60, prepaid, other), notes.
  - Customers are **never deleted** (a database trigger refuses it); set the status to
    `inactive` or `lost` instead.
  - Status is set by staff. Sending a quote moves a lead to `quoted`; accepting one moves
    the customer to `active`.
  - Two values are **calculated** on every read: `unpaid_balance` (owed on issued
    invoices) and **`has_open_work`** (money still owed, or a callback still outstanding).
- `customer_contacts`: phones, emails and other contacts, one primary per kind. The
  primary phone and email are shown on the customer.
- `activities`: history of notes, calls, texts, emails, site visits and follow-ups, with
  an optional property and follow-up date.

**Properties and photos**

- `properties`: a customer can have none, one or many; each property belongs to one
  customer. **One property per address**: the street, unit, city, state and ZIP are
  normalized (case, punctuation, abbreviations such as Road/Rd, ZIP+4) and must be unique,
  so adding an address that already exists returns 409 with the existing property's ID.
  `GET /properties/by-address` finds it first. **Latitude and longitude are required**,
  for route planning. Name, type (residential, commercial, mixed, other), driveway length
  and surface, size category, service difficulty, estimated service time, access
  instructions, parking restrictions, snow storage locations, hazards, special
  instructions, notes, active/inactive.
- `property_photos`: many per property, optionally tied to a job. Category (general,
  before service, after service, hazard, damage, other), caption, description, original
  file name, upload date and photo date (read from the camera data when present). The
  files are stored in `data/photos/`; the database keeps only the details.

**Services, pricing, quotes, agreements**

- `services`: plowing, shoveling, salting, snowblowing, vehicle clean-off, driveway
  staking, land clearing, site preparation, land grading, dump trailer, material
  delivery, other. Each has a billing unit (per visit, per storm, flat rate, hourly, per
  month, season, load, cubic yard, ton or unit) and an optional default rate. One of each
  is created to start with; add or rename them as you like.
- `quotes` and `quote_items`: a quote is for one property and has several service
  lines. Each line has a quantity and either a fixed price or **snowfall tiers** (minimum
  and maximum depth, with a price per tier), plus an optional activation depth. Statuses:
  `draft`, `sent`, `accepted`, `declined`, `expired`, `withdrawn`, with issued, expiry,
  sent, accepted and closed dates. Quotes are never overwritten once decided, so they
  stay as history.
- `agreements`: the accepted terms for a property. Start and end dates, status
  (`pending`, `active`, `paused`, `ended`, `cancelled`), activation depth, billing method
  (per visit, per storm, monthly, seasonal, on completion), special terms, crew
  instructions.
  - `POST /quotes/{id}/accept` creates the agreement with its **own copy** of the
    quote's prices, so later quotes or service rate changes never change accepted
    pricing.
- `agreement_prices`: the price of each service under the agreement, with an
  effective-from and effective-to date. A **rate change** adds a new row and ends the old
  one the day before, so price history is kept.
  - How a price is worked out: below the activation depth the price is 0. Otherwise a
    tiered price uses the tier where minimum ≤ depth < maximum, and a fixed price
    applies whatever the depth.
  - Preview a price with `GET /agreements/{id}/price?service_id=..&depth_in=..`.

**Jobs and snow events**

- `jobs`: a **job type**, property, agreement (picked automatically when the property
  has exactly one active agreement), scheduled/started/completed times, work notes and
  internal notes. Statuses: `scheduled`, `in_progress`, `completed`, `cancelled`.
  Types: `snow`, `excavation`, `retaining_wall`, `hardscape`, `land_clearing`,
  `grading`, `hauling`, `other`. Filter with `GET /jobs?job_type=..`.
- Type-specific details, one table per type, sent and returned as an object named
  after the type (`"snow": {...}`); only the job's own type is accepted, and every
  field is optional. Changing a job's type drops the old type's details.
  - `job_snow_details` (`snow`): snow event (the storm), measured depth, visit number
    within the storm, salt used (lbs), ice present.
  - `job_excavation_details` (`excavation`): purpose, Dig Safe ticket, length, width
    and depth (ft), volume (cu yd), soil type (topsoil, clay, sand, gravel, ledge,
    mixed), haul-off loads.
  - `job_retaining_wall_details` (`retaining_wall`): length and height (ft), material
    (segmental block, natural stone, boulder, poured concrete, timber), block product,
    block count, cap, drain pipe, geogrid layers, engineered.
- `snow_events`: a storm: name, start and end time, snowfall, notes. Snow jobs point
  to it. `POST /snow-events/{id}/jobs` schedules snow jobs for many properties at once.
- `job_items`: services performed, with quantities and prices. Leave the price out and
  it is priced from the agreement using the measured depth (or else the event's
  snowfall). `POST /jobs/{id}/reprice` recalculates after the depth changes.
- `job_callbacks`: a return visit still needed at the site.

**Billing**

- `invoices`: unique number (`INV-1001`, `INV-1002`, ...), customer and property, issue
  date, due date (from the customer's billing terms unless given), notes. Status is
  calculated: `draft`, `issued`, `partially_paid`, `paid`, `overdue` or `void`.
- `invoice_items`: built from completed jobs (each job item can only be billed once,
  unless its invoice is voided) plus any extra charges.
- `payments`: date, amount, method (cash, check, card, ACH, Venmo, Zelle, other),
  reference and notes. Partial payments are allowed, but a payment can't be more than
  the balance. Customer balances add up across all their invoices.

**Logins**

- `users` and `api_tokens`: staff accounts with hashed passwords (scrypt). Logging in
  returns a token, and only a hash of it is stored. Tokens expire after
  `TOKEN_TTL_HOURS` and can be revoked with `POST /auth/logout`. Admins manage users at
  `/users`.

## Data model (tracking database)

- `vehicles`: name, license plate, active flag.
- `trips`: a vehicle's drive to the property of a CRM **job**. Create one with
  `{"vehicle_id": 1, "job_id": 42}`. Only scheduled or in-progress jobs can have trips.
  The trip copies the job's customer, property, address and coordinates from the CRM.
  Status: `planned` → `en_route` → `arrived` (or `cancelled`). A vehicle can be en route
  on only one trip at a time.
- `location_pings`: GPS positions, linked to the vehicle's en-route trip automatically.
  Redis keeps the latest position of each vehicle.

The tracking app uses CRM logins. It checks each token with the CRM and remembers the
answer for `AUTH_CACHE_SECONDS` (60 by default), and it passes the token on when it calls
the CRM. Log a truck's phone or GPS device in with its own login and a `token_name`.

## API overview (crm)

| Area | Endpoints |
| --- | --- |
| Login | `POST /auth/login`, `/auth/logout`, `GET /auth/me`, `POST /auth/password`, `/users` |
| Customers | `/customers` (search with `q` by name, company, phone, email, street, city or ZIP; filter by `status`, `has_open_work`, `follow_up_due`), `/customers/{id}/summary`, `/customers/{id}/contacts` |
| Activity | `/activities`, `/customers/{id}/activities`, `/activities/follow-ups` |
| Properties | `/properties` (search and filters), `/properties/{id}/photos` (upload), `/photos/{id}/file` |
| Pricing | `/services`, `/quotes`, `/quotes/{id}/accept`, `/agreements`, `/agreements/{id}/prices` |
| Work | `/snow-events`, `/jobs` (`/start`, `/complete`, `/cancel`, `/items`, `/reprice`), `/callbacks` |
| Billing | `/invoices` (`/issue`, `/void`, `/jobs`, `/items`, `/payments`), `/payments` |
| Reports | `/dashboard`, `/reports/revenue?group_by=customer\|property`, `/reports/seasonal-revenue`, `/reports/unpaid-invoices`, `/reports/payments`, `/reports/jobs`, `/reports/customer-activity`, `/reports/quote-acceptance` |

`GET /customers/{id}/summary` gives counts and totals for everything linked to a customer,
with links to each list (properties, quotes, agreements, jobs, invoices, payments,
photos, activities). The full reference is at `/docs`, and the same reference is kept in
[documentation/routes.md](documentation/routes.md) (every endpoint, parameter and schema of both apps).

`documentation/routes.md` is generated from the code. After changing any route or schema,
regenerate it and commit it with the change (a GitHub check fails when it is stale):

```bash
pip install -r services/crm/requirements.txt -r services/tracking/requirements.txt
python scripts/routes_doc.py
```

## Security

This is a private system with no public customer portal.

- **Reach it only over your VPN.** Every published port binds to `BIND_ADDRESS`
  (`127.0.0.1` by default, meaning this machine only). Set it to the server's VPN
  address, for example `10.8.0.1`, so only VPN users can connect. Don't use
  `0.0.0.0` on a machine that's reachable from the internet. Postgres and Redis are
  never published.
- **Every API request needs a login token**, except `POST /auth/login` and `/health`.
  Only admins can create users or change other users. A deactivated user's tokens stop
  working right away in the CRM, and within `AUTH_CACHE_SECONDS` in tracking.
- **pgAdmin asks for its own login** (`PGADMIN_DEFAULT_EMAIL` / `PGADMIN_DEFAULT_PASSWORD`).
  The "ai-crm-tracker" server is already listed; enter `POSTGRES_PASSWORD` when asked. If
  you change `POSTGRES_USER`, update `pgadmin/servers.json` to match.
- Change every password in `.env`, and keep `.env` and `data/` out of git (both are
  already in `.gitignore`).

## Photos folder permissions

The crm app runs as user `APP_UID:APP_GID` (1000:1000 by default) and must be able to write
to `data/photos`. If your user ID isn't 1000, set `APP_UID` and `APP_GID` in `.env` to the
output of `id -u` and `id -g`, or run `sudo chown -R 1000:1000 data/photos`.

## Backups

```bash
docker compose run --rm backup
```

This writes `data/backups/<date>_<time>/` with `crm.dump` and `tracking.dump` (Postgres
custom format) and `photos.tar.gz`. It keeps the newest `BACKUP_KEEP` backups (14 by
default). To run it every night at 2:15, add a cron job on the server:

```
15 2 * * * cd /path/to/ai-crm-tracker && docker compose run --rm backup >> data/backups/backup.log 2>&1
```

Copy `data/backups` to another machine or drive as well; a backup on the same disk won't
survive that disk failing.

**Restore** (this replaces the current data):

```bash
docker compose stop crm tracking
B=data/backups/2026-12-03_021500        # the backup to restore
docker compose exec -T db pg_restore -U app -d crm --clean --if-exists --no-owner < $B/crm.dump
docker compose exec -T db pg_restore -U app -d tracking --clean --if-exists --no-owner < $B/tracking.dump
tar -xzf $B/photos.tar.gz -C data/photos
docker compose start crm tracking
```

## Tests

The crm tests need a throwaway Postgres database; they drop and rebuild its schema.

```bash
cd services/crm
pip install -r requirements.txt -r requirements-dev.txt
TEST_DATABASE_URL=postgresql+psycopg://app:pw@localhost:5432/crm_test pytest
```

## Changing the database schema

Edit the models in `app/models/`, then generate and review a migration:

```bash
docker compose exec crm alembic revision --autogenerate -m "describe the change"
```

The file is written inside the container. To keep it, either run Alembic locally with
`DATABASE_URL` pointing at Postgres (uncomment the `5432` port mapping), or copy it out
with `docker compose cp`. It is applied on the next start, or right away with
`docker compose exec crm alembic upgrade head`. Use `tracking` instead of `crm` for the
other app.

## Code style

Python code follows [PEP 8](https://peps.python.org/pep-0008/): 4-space indents,
88-character lines, sorted imports. Editor settings are in `.editorconfig` (most editors
read it automatically; VS Code needs the EditorConfig extension). Formatting and linting
use [Ruff](https://docs.astral.sh/ruff/), configured in `ruff.toml`:

```bash
pip install ruff
ruff format .     # format
ruff check .      # lint (add --fix to auto-fix)
```

## Stop

```bash
docker compose down        # stop; data in ./data is kept
```
