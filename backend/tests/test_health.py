from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_root_is_not_a_404():
    # The deployed root URL should return something, not a bare Not Found.
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_cors_allows_the_vercel_frontend_origin():
    origin = "https://trust-invoice-six.vercel.app"
    response = client.get("/health", headers={"Origin": origin})
    assert response.headers.get("access-control-allow-origin") == origin


def test_cors_rejects_an_unknown_origin():
    response = client.get("/health", headers={"Origin": "https://not-the-frontend.example"})
    assert response.headers.get("access-control-allow-origin") is None
