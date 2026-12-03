import json
from contextlib import asynccontextmanager
from io import BytesIO
from unittest.mock import AsyncMock, Mock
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


async def test_account_export_only_includes_saved_preferences(database_admin_url):
    async with throwaway_database(database_admin_url, last=78) as db:
        await db.execute(SEED_SQL)
        await db.execute("""
            INSERT INTO account_preferences (user_id, theme, locale)
            SELECT id, 'dark', 'es' FROM users WHERE email = 'google@example.test'
        """)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'export')", SESSION_A)
            assert await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_A, case, OLD_HASH,
            )
            query = "SELECT privacy_export_account($1, $2)"
            empty = json.loads(await db.fetchval(query, SESSION_A, case))
            assert empty["schema_version"] == 1
            assert "preferences" not in empty["account"]
            await db.fetchrow("SELECT * FROM write_account_preferences($1, 'system', NULL)", SESSION_A)
            partial = json.loads(await db.fetchval(query, SESSION_A, case))
            assert partial["account"]["preferences"] == {"theme": "system"}
            await db.fetchrow("SELECT * FROM write_account_preferences($1, NULL, 'en')", SESSION_A)
            complete = json.loads(await db.fetchval(query, SESSION_A, case))
            assert complete["account"]["preferences"] == {"theme": "system", "locale": "en"}


@pytest.mark.parametrize("object_value", [None, b"invalid-image", b"\xff\xd8\xffphoto", StorageError("storage unavailable")])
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
    if object_value in (None, b"invalid-image"):
        assert result.media_type == "application/json"
        assert json.loads(result.body) == document
    else:
        assert result.media_type == "application/zip"
        with ZipFile(BytesIO(result.body)) as archive:
            assert archive.namelist() == ["personal-data.json", "photos/1.jpg"]
            assert archive.read("photos/1.jpg") == object_value


@pytest.mark.parametrize("still_authorized", [True, False, None])
async def test_player_download_revalidates_photos_after_reading_storage(monkeypatch, still_authorized):
    document = {"player": {"name": "Fixture"}}
    initial = {"document": document, "object_keys": ["owned-object"]}
    current = (
        {**initial, "object_keys": ["owned-object"] if still_authorized else []}
        if still_authorized is not None else None
    )
    storage = AsyncMock()
    storage.read_export_object.return_value = b"\xff\xd8\xffphoto"
    monkeypatch.setattr(router, "get_object_storage", lambda: storage)
    monkeypatch.setattr(router, "set_rls_context", AsyncMock())
    db = AsyncMock()
    db.execute.side_effect = [
        Mock(**{"mappings.return_value.one_or_none.return_value": row}) for row in (initial, current)
    ]

    @asynccontextmanager
    async def transaction():
        yield

    db.begin = transaction
    if still_authorized is None:
        with pytest.raises(HTTPException) as unavailable:
            await router.download_player(uuid4(), "Privacy " + "t" * 43, db)
        assert unavailable.value.status_code == 404
        return
    response = await router.download_player(uuid4(), "Privacy " + "t" * 43, db)
    if still_authorized:
        assert response.media_type == "application/zip"
    else:
        assert response.media_type == "application/json"
        assert json.loads(response.body) == document


async def test_json_only_download_checks_for_revocation_after_preparing_response(monkeypatch):
    prepare = router._player_download
    revoked = False

    async def prepare_then_revoke(document, keys):
        response = await prepare(document, keys)
        nonlocal revoked
        revoked = True
        return response

    async def read(*_):
        row = None if revoked else {"document": {"player": {}}, "object_keys": []}
        return Mock(**{"mappings.return_value.one_or_none.return_value": row})

    @asynccontextmanager
    async def transaction():
        yield

    monkeypatch.setattr(router, "_player_download", prepare_then_revoke)
    monkeypatch.setattr(router, "set_rls_context", AsyncMock())
    db = AsyncMock()
    db.begin = transaction
    db.execute.side_effect = read
    with pytest.raises(HTTPException) as unavailable:
        await router.download_player(uuid4(), "Privacy " + "t" * 43, db)
    assert unavailable.value.status_code == 404


async def test_player_export_over_the_zip_budget_still_returns_json(monkeypatch):
    storage = AsyncMock()
    storage.read_export_object.return_value = b"\xff\xd8\xff" + b"x" * (26 * 1024 * 1024)
    monkeypatch.setattr(router, "get_object_storage", lambda: storage)
    document = {"player": {"name": "Fixture"}}
    response = await router._player_download(document, ["photo-1", "photo-2"])
    assert response.headers["Cache-Control"] == "no-store"
    assert response.media_type == "application/json"
    assert json.loads(response.body) == document


@pytest.mark.parametrize(("extension", "image"), [
    ("png", b"\x89PNG\r\n\x1a\nphoto"),
    ("webp", b"RIFF\x10\x00\x00\x00WEBPphoto"),
])
async def test_player_export_names_images_by_their_signature(monkeypatch, extension, image):
    storage = AsyncMock()
    storage.read_export_object.return_value = image
    monkeypatch.setattr(router, "get_object_storage", lambda: storage)
    response = await router._player_download({}, ["photo.jpg"])
    with ZipFile(BytesIO(response.body)) as archive:
        assert archive.namelist() == ["personal-data.json", f"photos/1.{extension}"]
        assert archive.read(f"photos/1.{extension}") == image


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
