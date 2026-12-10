"""VVCE EventHub: a small Flask app for discovering and managing campus events."""

import csv
import hmac
import io
import os
import re
import sqlite3
from datetime import date, timedelta
from functools import wraps

from flask import (
    Flask,
    Response,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from prometheus_client import Counter
from prometheus_flask_exporter import PrometheusMetrics


# This counter is exported alongside the standard Flask metrics at /metrics.
registration_counter = Counter(
    "eventhub_registrations",
    "Total number of successful VVCE EventHub registrations",
)

# for_app_factory lets each app created by create_app use the exporter.
metrics = PrometheusMetrics.for_app_factory()


def create_app(test_config=None):
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", "admin123"),
        DATABASE_PATH=os.environ.get("DATABASE_PATH", "eventhub.db"),
    )

    if test_config:
        app.config.update(test_config)

    metrics.init_app(app)
    initialize_database(app)

    def get_db():
        """Return this request's SQLite connection, creating it when needed."""
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE_PATH"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_error=None):
        """Close the request's connection after Flask finishes the request."""
        database = g.pop("db", None)
        if database is not None:
            database.close()

    def admin_required(view):
        """Redirect visitors to the login page unless the session is an admin."""
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if not session.get("is_admin"):
                return redirect(url_for("admin_login"))
            return view(*args, **kwargs)

        return wrapped_view

    @app.route("/")
    def index():
        """Show future events, optionally filtered by type and search text."""
        event_type = request.args.get("type", "").strip()
        search_text = request.args.get("q", "").strip()
        query = "SELECT * FROM events WHERE event_date >= date('now')"
        parameters = []

        if event_type:
            query += " AND event_type = ?"
            parameters.append(event_type)
        if search_text:
            query += " AND (title LIKE ? OR venue LIKE ? OR description LIKE ?)"
            search_term = "%" + search_text + "%"
            parameters.extend([search_term, search_term, search_term])

        query += " ORDER BY event_date ASC"
        events = get_db().execute(query, parameters).fetchall()
        return render_template(
            "index.html",
            events=events,
            selected_type=event_type,
            search_text=search_text,
        )

    @app.route("/event/<int:event_id>", methods=["GET", "POST"])
    def event_detail(event_id):
        """Display an event and accept student registrations."""
        database = get_db()
        event = database.execute(
            "SELECT * FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        if event is None:
            return "Event not found", 404

        if request.method == "POST":
            name = request.form.get("name", "").strip()
            usn = request.form.get("usn", "").strip()
            email = request.form.get("email", "").strip()
            phone = request.form.get("phone", "").strip()
            errors = []

            if not all((name, usn, email, phone)):
                errors.append("Please fill in all fields.")
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                errors.append("Please enter a valid email address.")
            if event["registration_deadline"] < date.today().isoformat():
                errors.append("Registration for this event has closed.")

            if not errors:
                try:
                    database.execute(
                        """
                        INSERT INTO registrations (event_id, name, usn, email, phone)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (event_id, name, usn, email, phone),
                    )
                    database.commit()
                except sqlite3.IntegrityError:
                    database.rollback()
                    existing = database.execute(
                        "SELECT 1 FROM registrations WHERE event_id = ? AND usn = ?",
                        (event_id, usn),
                    ).fetchone()
                    if existing:
                        errors.append("You are already registered for this event.")
                    else:
                        raise
                else:
                    registration_counter.inc()
                    flash("Registration successful. See you there!", "success")
                    return redirect(url_for("event_detail", event_id=event_id))

            for error in errors:
                flash(error, "danger")

        return render_template("event.html", event=event)

    @app.route("/admin/login", methods=["GET", "POST"])
    def admin_login():
        """Authenticate an administrator using the configured password."""
        if request.method == "POST":
            password = request.form.get("password", "")
            if hmac.compare_digest(password, str(app.config["ADMIN_PASSWORD"])):
                session["is_admin"] = True
                return redirect(url_for("admin_dashboard"))
            flash("Incorrect password. Please try again.", "danger")

        return render_template("admin_login.html")

    @app.route("/admin")
    @admin_required
    def admin_dashboard():
        """List events with their registration totals."""
        events = get_db().execute(
            """
            SELECT events.*,
                   COUNT(registrations.id) AS registration_count
            FROM events
            LEFT JOIN registrations ON registrations.event_id = events.id
            GROUP BY events.id
            ORDER BY events.event_date ASC
            """
        ).fetchall()
        return render_template("admin_dashboard.html", events=events)

    @app.route("/admin/event/new", methods=["GET", "POST"])
    @admin_required
    def new_event():
        """Validate and save a new event."""
        if request.method == "POST":
            fields = {
                "title": request.form.get("title", "").strip(),
                "event_type": request.form.get("event_type", "").strip(),
                "event_date": request.form.get("event_date", "").strip(),
                "venue": request.form.get("venue", "").strip(),
                "description": request.form.get("description", "").strip(),
                "poster_url": request.form.get("poster_url", "").strip(),
                "registration_deadline": request.form.get(
                    "registration_deadline", ""
                ).strip(),
            }
            valid_types = {"Hackathon", "Workshop", "Seminar"}
            errors = []

            if any(not value for value in fields.values()):
                errors.append("Please fill in all event fields.")
            if fields["event_type"] and fields["event_type"] not in valid_types:
                errors.append("Choose Hackathon, Workshop, or Seminar as the type.")
            for field_name in ("event_date", "registration_deadline"):
                try:
                    date.fromisoformat(fields[field_name])
                except ValueError:
                    if fields[field_name]:
                        errors.append("Enter valid event and deadline dates.")
                        break

            if not errors:
                database = get_db()
                database.execute(
                    """
                    INSERT INTO events (
                        title, event_type, event_date, venue, description,
                        poster_url, registration_deadline
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fields["title"],
                        fields["event_type"],
                        fields["event_date"],
                        fields["venue"],
                        fields["description"],
                        fields["poster_url"],
                        fields["registration_deadline"],
                    ),
                )
                database.commit()
                flash("Event added successfully.", "success")
                return redirect(url_for("admin_dashboard"))

            for error in errors:
                flash(error, "danger")
            return render_template("event_form.html", event=fields)

        return render_template("event_form.html", event={})

    @app.route("/admin/event/<int:event_id>/delete", methods=["POST"])
    @admin_required
    def delete_event(event_id):
        """Delete an event and its registrations."""
        database = get_db()
        cursor = database.execute("DELETE FROM events WHERE id = ?", (event_id,))
        database.commit()
        if cursor.rowcount == 0:
            return "Event not found", 404
        flash("Event deleted.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.route("/admin/event/<int:event_id>/registrations")
    @admin_required
    def event_registrations(event_id):
        """Show students registered for one event."""
        database = get_db()
        event = database.execute(
            "SELECT * FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        if event is None:
            return "Event not found", 404

        registrations = database.execute(
            """
            SELECT name, usn, email, phone, registered_at
            FROM registrations
            WHERE event_id = ?
            ORDER BY registered_at ASC
            """,
            (event_id,),
        ).fetchall()
        return render_template(
            "registrations.html", event=event, registrations=registrations
        )

    @app.route("/admin/event/<int:event_id>/registrations.csv")
    @admin_required
    def download_registrations(event_id):
        """Download a CSV file containing one event's registrations."""
        database = get_db()
        event = database.execute(
            "SELECT title FROM events WHERE id = ?", (event_id,)
        ).fetchone()
        if event is None:
            return "Event not found", 404
        registrations = database.execute(
            """
            SELECT name, usn, email, phone, registered_at
            FROM registrations
            WHERE event_id = ?
            ORDER BY registered_at ASC
            """,
            (event_id,),
        ).fetchall()

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Name", "USN", "Email", "Phone", "Registered at"])
        for registration in registrations:
            writer.writerow(tuple(registration))
        safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", event["title"]).strip("_")
        return Response(
            output.getvalue(),
            mimetype="text/csv",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{safe_title or "event"}-registrations.csv"'
                )
            },
        )

    @app.route("/health")
    def health():
        """Return the simple response expected by health probes."""
        return {"status": "ok"}, 200

    return app


def initialize_database(app):
    """Create tables and add sample events when the database is empty."""
    with sqlite3.connect(app.config["DATABASE_PATH"]) as database:
        database.execute("PRAGMA foreign_keys = ON")
        database.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                event_type TEXT NOT NULL
                    CHECK (event_type IN ('Hackathon', 'Workshop', 'Seminar')),
                event_date TEXT NOT NULL,
                venue TEXT NOT NULL,
                description TEXT NOT NULL,
                poster_url TEXT NOT NULL,
                registration_deadline TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS registrations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                usn TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL,
                registered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (event_id, usn),
                FOREIGN KEY (event_id) REFERENCES events (id) ON DELETE CASCADE
            );
            """
        )

        event_count = database.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        if event_count == 0:
            today = date.today()
            sample_events = [
                (
                    "VVCE CodeSprint",
                    "Hackathon",
                    (today + timedelta(days=14)).isoformat(),
                    "Innovation Centre",
                    "Build a practical solution with a team of fellow students.",
                    "https://images.unsplash.com/photo-1516321318423-f06f85e504b3",
                    (today + timedelta(days=10)).isoformat(),
                ),
                (
                    "Web Development Workshop",
                    "Workshop",
                    (today + timedelta(days=21)).isoformat(),
                    "Computer Science Lab",
                    "A hands-on introduction to building responsive web pages.",
                    "https://images.unsplash.com/photo-1498050108023-c5249f4df085",
                    (today + timedelta(days=18)).isoformat(),
                ),
                (
                    "Engineering Futures Seminar",
                    "Seminar",
                    (today + timedelta(days=28)).isoformat(),
                    "Main Auditorium",
                    "Hear industry speakers discuss opportunities for engineers.",
                    "https://images.unsplash.com/photo-1475721027785-f74eccf877e2",
                    (today + timedelta(days=25)).isoformat(),
                ),
            ]
            database.executemany(
                """
                INSERT INTO events (
                    title, event_type, event_date, venue, description,
                    poster_url, registration_deadline
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                sample_events,
            )


# Expose a WSGI application for `gunicorn app:app`.
app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
