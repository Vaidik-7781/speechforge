import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="speechforge-test-")
os.environ.setdefault("LOG_LEVEL", "WARNING")

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def app():
    from main import app
    with TestClient(app):          # runs start-up: database and worker
        yield app


def account(app, email, name="Test"):
    c = TestClient(app)
    r = c.post("/api/auth/register", json={"name": name, "email": email, "password": "correct horse"})
    assert r.status_code == 201, r.text
    return c


@pytest.fixture(scope="session")
def client(app):
    return account(app, "one@example.com")


@pytest.fixture(scope="session")
def stranger(app):
    return account(app, "two@example.com")
