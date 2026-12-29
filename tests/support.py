"""Shared set-up: a fresh database and HTTP clients for both deployment shapes.

Set ``TEST_DATABASE_URL`` to run the API tests on PostgreSQL. Its ``public`` schema is DELETED for
every test, so the name of that database has to end with ``_test``.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi.testclient import TestClient

from backend import storage
from backend.auth import jwt_secret
from backend.db import close_pool
from backend.main import create_app
from backend.models import LoadUnit, Project, ProjectSettings

PASSWORD = "correct-horse-battery"
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")


def reset_postgres(url: str) -> None:
    import psycopg

    if not url.split("?")[0].endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL must name a database that ends with _test.")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")


def load(tag: str, load_type: str, **values: Any) -> LoadUnit:
    dc = load_type in ("solenoid_group", "sensor_group", "safety_circuit")
    defaults = {"voltage": 24, "phases": 0} if dc else {}
    return LoadUnit(**{"id": f"id-{tag}", "tag": tag, "name": f"{tag} load", "load_type": load_type, **defaults, **values})


def project(*loads: LoadUnit, project_id: str = "PRJ-T", **settings: Any) -> Project:
    return Project(id=project_id, name="Test panel", settings=ProjectSettings(**settings), loads=list(loads))


class ApiTestCase(unittest.TestCase):
    """Starts the app on an empty database. Subclasses choose the environment."""

    environment: dict[str, str] = {}

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        kept = {k: v for k, v in os.environ.items() if not k.startswith("PANELCRAFT_") and k != "DATABASE_URL"}
        database = Path(folder.name) / "test.db"
        self.prepare_database(database)
        values = {**kept, "PANELCRAFT_DB_PATH": str(database), **self.environment}
        if TEST_DATABASE_URL:
            reset_postgres(TEST_DATABASE_URL)
            values["DATABASE_URL"] = TEST_DATABASE_URL
            values.setdefault("PANELCRAFT_AUTH_REQUIRED", "false")  # PostgreSQL means "server" by default
            storage._initialized.discard("postgresql")
            self.addCleanup(close_pool)
        patch = mock.patch.dict(os.environ, values, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        jwt_secret.cache_clear()
        self.addCleanup(jwt_secret.cache_clear)
        self.app = create_app()
        started = self.client()
        started.__enter__()
        self.addCleanup(started.__exit__, None, None, None)

    def prepare_database(self, path: Path) -> None:
        """Called before the app starts for the first time."""

    def client(self, host: str = "203.0.113.9", base_url: str = "http://panel.example") -> TestClient:
        return TestClient(self.app, base_url=base_url, client=(host, 50000), raise_server_exceptions=False)

    def local_client(self) -> TestClient:
        return self.client("127.0.0.1", "http://localhost:8000")

    def sign_up(self, email: str, organization: str) -> TestClient:
        client = self.client()
        answer = client.post(
            "/api/auth/register",
            json={"email": email, "password": PASSWORD, "full_name": email.split("@")[0], "organization_name": organization},
        )
        self.assertEqual(answer.status_code, 201, answer.text)
        client.headers["Authorization"] = f"Bearer {answer.json()['access_token']}"
        return client

    def add_member(self, admin: TestClient, email: str, role: str) -> TestClient:
        body = {"email": email, "password": PASSWORD, "full_name": email.split("@")[0], "role": role}
        self.assertEqual(admin.post("/api/auth/users", json=body).status_code, 201)
        return self.sign_in(email)

    def sign_in(self, email: str, password: str = PASSWORD) -> TestClient:
        client = self.client()
        answer = client.post("/api/auth/login", json={"email": email, "password": password})
        self.assertEqual(answer.status_code, 200, answer.text)
        client.headers["Authorization"] = f"Bearer {answer.json()['access_token']}"
        return client


class ServerTestCase(ApiTestCase):
    environment = {"PANELCRAFT_AUTH_REQUIRED": "true", "PANELCRAFT_ALLOW_SIGNUP": "true"}
