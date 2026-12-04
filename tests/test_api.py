"""API tests. Need Postgres + Redis running (docker compose up -d db redis, or the CI services)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    # 'with' runs startup/shutdown and keeps ONE event loop for all requests (like the real server)
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200, r.text
    assert r.json()["db"] == "ok"


def test_create_user_is_idempotent(client):
    a = client.post("/users", json={"email": "Test@Example.com"}).json()
    b = client.post("/users", json={"email": "test@example.com"}).json()
    assert a["user_id"] == b["user_id"]


def test_resume_must_be_pdf(client):
    uid = client.post("/users", json={"email": "pdfcheck@example.com"}).json()["user_id"]
    r = client.post(f"/users/{uid}/resume", files={"file": ("cv.txt", b"hello", "text/plain")})
    assert r.status_code == 400


def test_unknown_user_404(client):
    r = client.get("/users/00000000-0000-0000-0000-000000000000/applications")
    assert r.status_code == 404
