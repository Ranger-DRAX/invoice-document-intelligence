"""Phase 0 smoke test for FastAPI health endpoint."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint() -> None:
    """Verify the application boots and returns healthy status."""
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
