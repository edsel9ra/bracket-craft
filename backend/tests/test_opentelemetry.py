from httpx import ASGITransport, AsyncClient

from app import main


async def test_liveness_with_default_fastapi_telemetry():
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
