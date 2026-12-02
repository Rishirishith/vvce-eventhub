# VVCE EventHub

VVCE EventHub is a small Flask application for discovering campus hackathons,
workshops, and seminars, registering for events, and managing registrations.
It uses SQLite through Python's built-in `sqlite3` module and Bootstrap 5 from
its CDN.

## Requirements

- Python 3.9 or newer
- pip

## Run locally

Create and activate a virtual environment, then install the listed packages:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Set a Flask session secret before starting the app. You can also change the
administrator password and database location with environment variables:

```powershell
$env:SECRET_KEY = "replace-this-with-a-long-random-value"
$env:ADMIN_PASSWORD = "admin123"
$env:DATABASE_PATH = "eventhub.db"
flask --app app run --debug
```

The default administrator password is `admin123`. Set `ADMIN_PASSWORD` to a
different value outside local development. `SECRET_KEY` has a development
fallback, but should always be set to a long, random value when deployed.

On its first run, EventHub creates the SQLite tables and inserts three sample
events. Open <http://127.0.0.1:5000> to browse events and
<http://127.0.0.1:5000/admin/login> to sign in as the administrator.

The `/health` endpoint returns JSON for health probes, and `/metrics` exposes
Prometheus metrics including the `eventhub_registrations` counter.

## Run tests

Install the requirements as above, then run:

```powershell
pytest
```

The tests use a separate temporary SQLite database and do not rely on an
existing `eventhub.db` file.

## Run with Gunicorn

For a production deployment, set `SECRET_KEY`, `ADMIN_PASSWORD`, and optionally
`DATABASE_PATH` in the environment, then start:

```powershell
gunicorn app:app
```
