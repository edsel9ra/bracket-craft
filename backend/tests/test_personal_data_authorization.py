from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException, Response

from app.core.tenancy import AuthContext
from app.modules.personal_data import router
from migration_helpers import throwaway_database
from test_migration_062 import LOCAL, OLD_HASH, SEED_SQL, SESSION_A, SESSION_B


async def test_account_proof_requires_own_live_session_and_is_single_use(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'export')", SESSION_A)
            assert case
            assert await db.fetchval("SELECT privacy_open_account($1, 'export')", uuid4()) is None
            assert not await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'erasure', $3, NULL)", SESSION_A, case, OLD_HASH,
            )
            assert not await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_A, case, "old-hash",
            )
            assert await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_A, case, OLD_HASH,
            )
            assert not await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_A, case, OLD_HASH,
            )
            expired = await db.fetchval("SELECT privacy_open_account($1, 'export')", SESSION_B)
        await db.execute("""
            UPDATE account_privacy_requests
            SET created_at = now() - interval '1 day', expires_at = now() - interval '1 minute'
            WHERE id = $1
        """, expired)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            assert not await db.fetchval(
                "SELECT privacy_confirm_account($1, $2, 'export', $3, NULL)", SESSION_B, expired, OLD_HASH,
            )


async def test_player_case_checks_accreditation_tenant_and_delivery(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        org = await db.fetchval("SELECT create_organization_with_owner('First', 'privacy-first', $1)", LOCAL)
        player = await db.fetchval("""
            INSERT INTO players (
                organization_id, first_name, last_name, document_type, national_id_encrypted,
                national_id_hmac, issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
            ) VALUES ($1, 'Test', 'Player', 'ID', decode('01', 'hex'), repeat('a', 64), 'ESP',
                      decode('02', 'hex'), 21, 2026)
            RETURNING id
        """, org)
        digest, session = "a" * 64, "b" * 64
        create_sql = """SELECT privacy_open_player(
            $1, $2, $3, 'export', 'representative', 'recipient@example.test', $4, $5, $6, 'fixture-player-key'
        )"""
        async with db.transaction():
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            await db.fetchval("SELECT set_config('app.current_organization_id', $1, true)", str(org))
            assert await db.fetchval(create_sql, SESSION_A, org, player, True, False, digest) is None
            # The owner's policy requires enrollment, even for an accredited request.
            assert await db.fetchval(create_sql, SESSION_A, org, player, True, True, digest) is None
            await db.execute("""
                INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)
                VALUES ($1, decode('01', 'hex'), 1)
            """, LOCAL)
            await db.execute("SET LOCAL ROLE bracket_app")
            list_cases = "SELECT privacy_list_player_requests($1, $2, 25, $3)"
            assert await db.fetchval(list_cases, SESSION_A, org, 0) == "[]"
            assert await db.fetchval(create_sql, SESSION_A, uuid4(), player, True, True, digest) is None
            case = await db.fetchval(create_sql, SESSION_A, org, player, True, True, digest)
            assert case
            assert not await db.fetchval("SELECT privacy_redeem_player($1, $2, $3)", case, "c" * 64, session)
            assert await db.fetchval("SELECT privacy_redeem_player($1, $2, $3)", case, digest, session)
            assert not await db.fetchval("SELECT privacy_redeem_player($1, $2, $3)", case, digest, session)
            second = await db.fetchval(create_sql, SESSION_A, org, player, True, True, "d" * 64)
            third = await db.fetchval(create_sql, SESSION_A, org, player, True, True, "e" * 64)
            assert second and third
            assert await db.fetchval("SELECT privacy_redeem_player($1, $2, $3)", second, "d" * 64, "f" * 64)
            assert "recipient@example.test" not in await db.fetchval(list_cases, SESSION_A, org, 0)
            assert await db.fetchval(list_cases, SESSION_A, org, 3) == "[]"
            assert await db.fetchval(list_cases, SESSION_A, uuid4(), 0) is None
            revoke = "SELECT privacy_revoke_player($1, $2, $3)"
            assert not await db.fetchval(revoke, SESSION_A, uuid4(), second)
            assert await db.fetchval(revoke, SESSION_A, org, second)
            assert await db.fetchval(revoke, SESSION_A, org, third)
            assert not await db.fetchval("SELECT privacy_player_delivery_valid($1, $2)", second, "f" * 64)
            assert not await db.fetchval("SELECT privacy_redeem_player($1, $2, $3)", third, "e" * 64, session)
            assert not await db.fetchval(revoke, SESSION_A, org, second)
        assert await db.fetchval("""
            SELECT payload = '{}'::jsonb AND performed_by_member_id IS NOT NULL
            FROM administrative_audit_logs WHERE entity_id = $1 AND action = 'ACCREDIT_PLAYER_PRIVACY_REQUEST'
        """, case)
        assert await db.fetchval(
            "SELECT pgp_sym_decrypt(recipient_email, 'fixture-player-key') FROM player_privacy_requests WHERE id = $1",
            case,
        ) == "recipient@example.test"
        assert await db.fetchval("""
            SELECT count(*) FROM player_privacy_requests
            WHERE id IN ($1, $2) AND status = 'rejected' AND recipient_email IS NULL
              AND delivery_code_digest IS NULL AND delivery_session_digest IS NULL
        """, second, third) == 2
        assert await db.fetchval("""
            SELECT count(*) FROM administrative_audit_logs
            WHERE entity_id IN ($1, $2) AND action = 'REVOKE_PLAYER_PRIVACY_REQUEST'
              AND payload = '{}'::jsonb AND performed_by_member_id IS NOT NULL
        """, second, third) == 2
        await db.execute("UPDATE organization_users SET is_active = FALSE WHERE organization_id = $1", org)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            assert not await db.fetchval("SELECT privacy_player_delivery_valid($1, $2)", case, session)


@pytest.mark.parametrize("send_error", [None, OSError("unavailable")])
async def test_player_delivery_sends_code_only_by_email(monkeypatch, send_error):
    case = uuid4()
    context = AuthContext(uuid4(), uuid4(), uuid4())
    email = "recipient@example.com"
    payload = router.PlayerRequest(
        player_id=uuid4(), purpose="export", requester_kind="player", identity_accredited=True,
        recipient_email=email,
    )
    sent = AsyncMock(side_effect=send_error)
    monkeypatch.setattr(router, "send_notification_email", sent)
    monkeypatch.setattr(router, "enforce_rate_limit", AsyncMock())
    monkeypatch.setattr(router, "set_rls_context", AsyncMock())
    db = AsyncMock()
    db.scalar.return_value = case

    @asynccontextmanager
    async def transaction():
        yield

    db.begin = transaction
    response = Response()
    if send_error:
        with pytest.raises(HTTPException) as unavailable:
            await router.open_player(payload, None, response, context, uuid4(), db)
        assert unavailable.value.status_code == 503
    else:
        receipt = await router.open_player(payload, None, response, context, uuid4(), db)
        assert receipt.model_dump() == {"id": case}
        assert response.headers["Cache-Control"] == "no-store"
    recipient, _, body = sent.await_args.args
    assert recipient == email
    code = body.splitlines()[1].split(": ")[1]
    assert db.scalar.await_args.args[1]["digest"] == router.digest(code)
