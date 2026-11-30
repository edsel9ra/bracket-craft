import json
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi import HTTPException

from app.core.storage import StorageError
from app.modules.personal_data import router
from migration_helpers import throwaway_database
from test_migration_062 import LOCAL, OLD_HASH, SEED_SQL, SESSION_A


async def test_account_export_checks_authorization_and_uses_only_own_fields(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'export')", SESSION_A)
            read = "SELECT privacy_export_account($1, $2)"
            assert await db.fetchval(read, SESSION_A, case) is None
            assert await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_A, case, OLD_HASH,
            )
            assert await db.fetchval(read, uuid4(), case) is None
            document = await db.fetchval(read, SESSION_A, case)
            assert json.loads(document)["account"]["email"] == "Local@Example.test"
            assert "password_hash" not in document
            assert "google@example.test" not in document
        await db.execute("UPDATE account_privacy_requests SET status = 'rejected' WHERE id = $1", case)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            assert await db.fetchval(read, SESSION_A, case) is None


@pytest.mark.parametrize("object_value", [None, b"photo-bytes", StorageError("storage unavailable")])
async def test_player_export_uses_zip_only_for_available_files(monkeypatch, object_value):
    storage = AsyncMock()
    if isinstance(object_value, StorageError):
        storage.read_export_object.side_effect = object_value
    else:
        storage.read_export_object.return_value = object_value
    monkeypatch.setattr(router, "get_object_storage", lambda: storage)
    document = {"player": {"name": "Fixture"}}
    if isinstance(object_value, StorageError):
        with pytest.raises(HTTPException) as error:
            await router._player_download(document, ["owned-object"])
        assert error.value.status_code == 503
        return
    result = await router._player_download(document, ["owned-object"])
    assert result.headers["Cache-Control"] == "no-store"
    if object_value is None:
        assert result.media_type == "application/json"
        assert json.loads(result.body) == document
    else:
        assert result.media_type == "application/zip"
        with ZipFile(BytesIO(result.body)) as archive:
            assert archive.namelist() == ["personal-data.json", "photos/1.jpg"]
            assert archive.read("photos/1.jpg") == object_value


async def test_player_export_decrypts_only_the_authorized_case(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        org = await db.fetchval("SELECT create_organization_with_owner('Privacy', 'privacy-export', $1)", LOCAL)
        key = "synthetic-export-fixture"
        player = await db.fetchval("""
            INSERT INTO players (
                organization_id, first_name, last_name, document_type, national_id_encrypted,
                national_id_hmac, issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
            ) VALUES ($1, 'Test', 'Player', 'ID', pgp_sym_encrypt('fixture-id', $2), repeat('a', 64), 'ESP',
                      pgp_sym_encrypt('2005-01-01', $2), 21, 2026)
            RETURNING id
        """, org, key)
        case = await db.fetchval("""
            INSERT INTO player_privacy_requests (
                organization_id, player_id, opened_by_member_id, requester_kind, purpose, status, expires_at,
                delivery_session_digest, delivery_session_expires_at
            ) SELECT $1, $2, id, 'player', 'export', 'authorized', now() + interval '1 day',
                     repeat('b', 64), now() + interval '15 minutes'
              FROM organization_users WHERE organization_id = $1 AND user_id = $3
            RETURNING id
        """, org, player, LOCAL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            query = "SELECT * FROM privacy_export_player($1, $2, $3)"
            assert await db.fetchrow(query, case, "c" * 64, key) is None
            row = await db.fetchrow(query, case, "b" * 64, key)
            document = json.loads(row["document"])
            assert document["player"]["national_id"] == "fixture-id"
            assert document["player"]["birth_date"] == "2005-01-01"
            assert document["registrations"] == []
            assert row["object_keys"] == []
