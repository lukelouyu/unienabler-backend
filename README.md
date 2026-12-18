# UniEnabler API (Django)

The backend for the UniEnabler 2.0 app. It replaces the Node API in the app repo's `apps/api`, with **the same endpoints and JSON**, so the app's `api.ts` doesn't change.

Prototype only: **no login yet, fake data only.**

## Run it on your computer

You need **Python 3.12+**.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_sample
.venv\Scripts\python manage.py runserver 127.0.0.1:3001
```

- API: http://127.0.0.1:3001/api/health
- **Try every endpoint in the browser:** http://127.0.0.1:3001/api/docs
- Admin (your computer only): http://127.0.0.1:3001/admin. Make a login first with `manage.py createsuperuser`.
- Start again from empty: delete `db.sqlite3`, then `migrate` again.
- Tests: `.venv\Scripts\python -m pytest`

## Endpoints

| Method | Path | What it does |
|---|---|---|
| `GET` | `/api/health` | `{ "ok": true }` |
| `GET` | `/api/activities` | This phone's tasks with `priorityScore`. `?order=priority`, `demand` or `chronological` (default). Optional `?from=YYYY-MM-DD&to=YYYY-MM-DD` |
| `POST` | `/api/activities` | Add a task. Gives `{ "item": … }` (201) |
| `PATCH` | `/api/activities/:id` | Change a task: any of its fields (e.g. `{ "name": "…", "durationMin": 30 }`) and/or `completed`. Same checks as adding. Changing the date, times or duration clears an adopted plan's times |
| `DELETE` | `/api/activities/:id` | `{ "deleted": true }` |
| `GET` | `/api/phrases` | The 9 Talk phrase cards |

Errors are always `{ "error": "a plain message" }` with 400, 404, 413 or 500. Task fields and rules: see `API.md` in the app repo.

**Every task request sends `X-Device-Id`:** the phone's random ID, 8–64 letters, numbers or dashes. Each phone only sees and changes its own tasks; another phone's task gives 404. Without the header, task endpoints give 400. `/api/phrases` and `/api/health` don't need it.

### Plan my day

| Method | Path | What it does |
|---|---|---|
| `POST` | `/api/plan` | Body `{ "date": "2026-12-17", "preferences": { "energyBudget": 15 } }`. Gives the suggested times with a `reason` for each, the tasks that don't fit and why, and the focus rounds. **Nothing is saved** |
| `POST` | `/api/plan/adopt` | "Use this plan". Body: the same `date` and `preferences`, plus the plan's `items` (`id`, `start`, `end`). Saves `plannedStart`/`plannedEnd` onto the tasks. **409** if a start time has passed or the tasks changed since the plan was made |

The planner (`core/planner.py`) is a port of the app's `scheduler.ts`. `tests/test_planner_parity.py` checks both give the same plan for 301 days. If `scheduler.ts` changes, change `planner.py` the same way, then regenerate the cases:

```powershell
node tools/make_parity_cases.mjs "..\UniEnable-Duplicate\apps\mobile\src\scheduler.ts"
```

## Where things are

```
config/settings.py      settings (local SQLite, or Neon Postgres online)
core/models.py          Activity (task) and Phrase
core/activities.py      priority, checks, JSON shape, sorting
core/api.py             the endpoints
core/planner.py         the Plan my day planner (port of scheduler.ts)
core/plans.py           turns tasks into a plan, and checks "Use this plan"
core/migrations/        database changes; 0002 adds the phrase cards
tests/                  tests (test_planner_parity.py compares with the app's planner)
.github/workflows/      tests on every push; weekly database backup
render.yaml             Render hosting setup
```

## Online: Render + Neon

1. **Neon:** create a free project in the Singapore region (`ap-southeast-1`), and copy the **pooled** connection string.
2. **Render:** New → Blueprint → pick this repo. Paste the Neon string into `DATABASE_URL`.
3. Each push to `main` redeploys. `migrate` runs before each deploy.

**Data never resets:**
- Online data lives in Neon, never on Render's disk. The settings refuse to start on Render without `DATABASE_URL`.
- Database changes only happen through migrations. Nothing deletes or rebuilds the database.
- `seed_sample` refuses to run online.
- Neon can also restore the database to an earlier moment (about the last day on the free plan).

## Backups

`.github/workflows/backup.yml` copies the database **every Monday at 03:00** and keeps each copy for 30 days. Before a demo, run it by hand: **Actions → Database backup → Run workflow**. The copy is under the run's **Artifacts**.

One-time setup: add the repository secret **`NEON_DATABASE_URL`** (Settings → Secrets and variables → Actions), set to the `DATABASE_URL_UNPOOLED` value from `.env.local`.

To restore a copy into a database (this replaces its tables):

```powershell
pg_restore --clean --if-exists --no-owner -d "<database link>" unienabler.dump
```

## Limits

- **Rate limit:** 120 API requests a minute per IP address, of which 30 can be changes (add, edit, delete, plan). Over that gives `429`. Change them with the `RATE_LIMIT_PER_MINUTE` and `RATE_LIMIT_WRITES_PER_MINUTE` settings on Render (`0` switches one off). Each server worker counts on its own, so this stops runaway loops, not determined attackers.
- **Tasks:** at most 500 per phone.
- **Errors:** every unexpected error is logged with its full details in Render's **Logs**. The app only sees `{ "error": "Unexpected server error" }`.

## Accounts (v0.2.0 Track A)

Sign-in endpoints live under `/api/auth` (register, login, refresh, logout, me). Accounts sign in with **email**; `createsuperuser` now asks for an email instead of a username.

- Set `JWT_SIGNING_KEY` on Render (falls back to `DJANGO_SECRET_KEY`). Install the new dependency with `pip install -r requirements.txt` (adds PyJWT).
- **One-time step for an existing database.** This switches Django to a custom user model (`accounts.User`). A database that already ran the old `admin` migrations will refuse to migrate with `InconsistentMigrationHistory`. There are no real users yet, so on that database drop the old admin/auth tables (or start a fresh Neon branch) before running `python manage.py migrate`. Back up first.

## NUSMods import (v0.2.0 Track D)

The app sends only the NUSMods share link (`https://nusmods.com/timetable/sem-1/share?CS2113=LEC:1,TUT:5`).
The server fetches each module from `api.nusmods.com` (AY2026/27) and uses `core/data/academic_calendar.json`
to turn teaching weeks into dates, leaving out holidays. Code: `core/nusmods.py`; tests use fixture files
in `tests/fixtures/nusmods/` and never call NUSMods.

| Method & path | What it does |
|---|---|
| `POST /api/nusmods/preview` `{link}` | Classes, exams, non-teaching dates, counts, and any clash with a set-time task. Saves nothing |
| `POST /api/nusmods/import` `{link, entryIds}` | Saves the chosen classes (weekly series) and exams. 409 on a clash, and nothing is saved |
| `POST /api/nusmods/reimport` `{batchId, link, entryIds?, confirm?}` | Without `confirm`: the changes (added / changed / removed / unchanged), saved nothing. With `confirm: true`: applies them |
| `GET /api/nusmods/imports` | This phone's or account's imports with counts |
| `DELETE /api/nusmods/entries/{batchId}` | Removes that import's rows only. Manual tasks are never touched |

Re-import compares by module code + lesson type, so a tutorial-group switch is one "changed" item and an exam
that didn't move stays the same row. A session the student changed on its own ("Only this session") is
never overwritten: on re-import or removal it is kept as their own task.
