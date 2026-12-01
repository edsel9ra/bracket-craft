import pytest

from test_organizations_create import VALID_BODY, client as client, use_signed_in_user

from app.core.security import get_session_id
from app.main import api


PATH = "/api/v1/organizations/additional"


async def test_additional_requires_session(client):
    response = await client.post(PATH, json=VALID_BODY)
    assert response.status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": "x", "slug": "new-league"},
        {"name": "New League", "slug": "Upper Case"},
        {**VALID_BODY, "user_id": "untrusted"},
    ],
)
async def test_additional_rejects_invalid_body(client, body):
    use_signed_in_user()
    api.dependency_overrides[get_session_id] = lambda: None
    response = await client.post(PATH, json=body)
    assert response.status_code == 422
    assert "untrusted" not in response.text
