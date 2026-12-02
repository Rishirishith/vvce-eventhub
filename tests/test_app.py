"""Focused tests for the public and administrator flows."""

import re

import pytest

from app import create_app


@pytest.fixture
def client(tmp_path):
    """Create an isolated app and database for each test."""
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "ADMIN_PASSWORD": "test-admin-password",
            "DATABASE_PATH": str(tmp_path / "test-eventhub.db"),
        }
    )
    return app.test_client()


def first_event_id(client):
    """Read the ID of the first seeded event from its public event link."""
    response = client.get("/")
    match = re.search(rb'href="/event/(\d+)"', response.data)
    assert match is not None
    return int(match.group(1))


def registration_data(**overrides):
    """Return a valid registration form with any requested changes."""
    data = {
        "name": "Asha Rao",
        "usn": "4VV22CS001",
        "email": "asha@example.com",
        "phone": "9876543210",
    }
    data.update(overrides)
    return data


def test_home_page_returns_200(client):
    response = client.get("/")

    assert response.status_code == 200
    assert b"VVCE CodeSprint" in response.data


def test_health_returns_ok_json(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_registration_succeeds(client):
    response = client.post(
        f"/event/{first_event_id(client)}",
        data=registration_data(),
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Registration successful" in response.data


def test_duplicate_registration_is_rejected(client):
    event_id = first_event_id(client)
    client.post(f"/event/{event_id}", data=registration_data())

    response = client.post(
        f"/event/{event_id}",
        data=registration_data(),
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"already registered" in response.data


def test_invalid_email_is_rejected(client):
    response = client.post(
        f"/event/{first_event_id(client)}",
        data=registration_data(email="not-an-email"),
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"valid email address" in response.data


def test_admin_page_redirects_to_login(client):
    response = client.get("/admin")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/login")


def test_admin_login_accepts_configured_password(client):
    response = client.post(
        "/admin/login",
        data={"password": "test-admin-password"},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Admin dashboard" in response.data
