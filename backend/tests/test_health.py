"""健康检查与应用入口测试。"""

from fastapi.testclient import TestClient


def test_health_ok(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["service"] == "ai-companion"
    assert data["db"] == "down"  # 测试桩无数据库
    assert data["redis"] == "down"  # 测试桩无 Redis


def test_root(client: TestClient) -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.json()["service"] == "ai-companion"


def test_openapi_docs_available(client: TestClient) -> None:
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    paths = resp.json()["paths"]
    assert "/api/v1/health" in paths
    assert "/api/v1/auth/token" in paths
    assert "/api/v1/conversations/{conversation_id}/messages" in paths
