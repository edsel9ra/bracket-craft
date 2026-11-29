import json
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pyotp
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import main
from app.core.config import get_settings
from app.core.database import set_rls_context
from app.core.security import create_access_token
from app.modules.identity import router as identity_router
from db_helpers import application_database_url
from test_migration_031 import USER
from test_migration_062 import LOCAL, SESSION_A
from test_realtime_delivery_db import authorize, candidate, flow as flow
from test_totp_management import FIRST, PASSWORD, PATH, account as account


async def create_organization(db, role):
    organization = uuid4()
    await db.execute("SELECT set_config('app.current_user_id', $1, false)", LOCAL)
    created = await db.fetchval("SELECT create_organization_with_owner($1, $2, $3)", "Role gate", organization.hex, LOCAL)
    await change_role(db, created, role)
    return created


async def change_role(db, organization_id, role):
    await db.execute("""
        UPDATE roles SET role_definition_id = (SELECT id FROM role_definitions WHERE code = $2)
        WHERE id IN (
            SELECT our.role_id FROM organization_user_roles our
            JOIN organization_users ou ON ou.id = our.organization_user_id
            WHERE ou.user_id = $1 AND ou.organization_id = $3
        )
    """, LOCAL, role, organization_id)


@pytest.mark.parametrize("protected", ["owner", "administrator"])
async def test_promotion_in_open_session_only_blocks_affected_organization(account, protected, monkeypatch):
    client, db, _ = account
    monkeypatch.setattr(identity_router, "enforce_rate_limit", AsyncMock())
    email = "local@example.com"
    await db.execute("UPDATE users SET email = $1 WHERE id = $2", email, LOCAL)
    target = await create_organization(db, "operator")
    other = await create_organization(db, "operator")
    path = "/api/v1/organizations/current"
    header = {"X-Organization-ID": str(target)}
    assert (await client.get(path, headers=header)).status_code == 200
    await change_role(db, target, protected)
    denied = await client.get(path, headers=header)
    assert denied.status_code == 403 and denied.json()["code"] == "TOTP_REQUIRED"
    assert (await client.get(path, headers={"X-Organization-ID": str(other)})).status_code == 200
    assert (await client.get("/api/v1/organizations")).status_code == 200
    assert (await client.get("/api/v1/auth/session")).status_code == 200
    status = await client.get(f"{PATH}/status")
    assert status.json() == {"active": False, "required": True, "setup_pending": False, "google_reauth_ready": False}
    material = await client.post(f"{PATH}/setup", json=FIRST)
    assert material.status_code == 201
    confirmed = await client.post(f"{PATH}/setup/confirm", json={"code": pyotp.TOTP(material.json()["manual_key"]).now()})
    assert confirmed.status_code == 200
    old = create_access_token(UUID(LOCAL), UUID(SESSION_A))
    assert (await client.get(path, headers={**header, "Authorization": f"Bearer {old}"})).status_code == 401
    client.cookies.delete(get_settings().auth_cookie_name)
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 202
    assert (await client.get(path, headers=header)).status_code == 401
    assert await main.connect("pending", {}, {
        "organization_id": str(target), "token": login.cookies["bc_totp_attempt"],
    }) is False
    recovery = confirmed.json()["recovery_codes"][0]
    verified = await client.post(f"{PATH}/challenge/verify", json={"proof": {"type": "recovery", "code": recovery}})
    assert verified.status_code == 200
    assert (await client.get(path, headers=header)).status_code == 200


@pytest.mark.parametrize("role", ["platform_admin", "platform_support"])
async def test_platform_activation_requirement_preserves_write_distinction(account, role):
    client, db, _ = account
    await db.execute("INSERT INTO platform_admins (user_id, role_code) VALUES ($1, $2)", LOCAL, role)
    denied = await client.get("/api/v1/platform/users")
    assert denied.status_code == 403 and denied.json()["code"] == "TOTP_REQUIRED"
    assert (await client.get("/api/v1/platform/access")).json() == {"allowed": False}
    await db.execute("""
        INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step) VALUES ($1, decode('01', 'hex'), 0)
    """, LOCAL)
    assert (await client.get("/api/v1/platform/access")).json() == {"allowed": True}
    assert (await client.get("/api/v1/platform/users")).status_code == 200
    write = await client.post("/api/v1/platform/outbox/reprocess", json={"limit": 1})
    assert write.status_code == (200 if role == "platform_admin" else 403)


@pytest.mark.parametrize("scope", ["platform", "organization", "socket"])
async def test_enrollment_after_session_read_does_not_admit_old_session(account, monkeypatch, scope):
    client, db, _ = account
    target = await create_organization(db, "owner")
    await db.execute("INSERT INTO platform_admins (user_id, role_code) VALUES ($1, 'platform_admin')", LOCAL)
    execute = AsyncSession.execute

    async def enroll():
        await db.execute("""
            WITH enrolled AS (
                INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)
                VALUES ($1, decode('01', 'hex'), 0)
            )
            UPDATE user_sessions SET revoked_at = clock_timestamp() WHERE user_id = $1 AND revoked_at IS NULL
        """, LOCAL)

    async def enroll_during_validation(self, statement, *args, **kwargs):
        query = str(statement)
        if "JOIN user_sessions s" not in query:
            return await execute(self, statement, *args, **kwargs)
        if scope == "socket" and "account_org_totp_blocked" in query:
            await enroll()
            return await execute(self, statement, *args, **kwargs)
        result = await execute(self, statement, *args, **kwargs)
        if "account_org_totp_blocked" not in query and "account_has_totp" not in query:
            await enroll()
        return result

    monkeypatch.setattr(AsyncSession, "execute", enroll_during_validation)
    if scope != "socket":
        path = "/api/v1/platform/users" if scope == "platform" else "/api/v1/organizations/current"
        result = await client.get(path, headers={"X-Organization-ID": str(target)})
        assert result.status_code == 401
        return
    name = await db.fetchval("SELECT current_database()")
    engine = create_async_engine(make_url(application_database_url()).set(database=name))
    monkeypatch.setattr(main, "SessionFactory", async_sessionmaker(engine))
    monkeypatch.setattr(main.sio, "save_session", AsyncMock())
    monkeypatch.setattr(main.sio, "enter_room", AsyncMock())
    monkeypatch.setattr(main, "emit_join_resync", AsyncMock())
    sid = str(uuid4())
    try:
        assert await main.connect(sid, {}, {
            "organization_id": str(target), "token": create_access_token(UUID(LOCAL), UUID(SESSION_A)),
        }) is False
    finally:
        main.connected_socket_sessions.pop(sid, None)
        await engine.dispose()


async def test_private_socket_gate_checks_current_role_even_with_current_fingerprint(account, monkeypatch):
    _, db, _ = account
    target = await create_organization(db, "operator")
    name = await db.fetchval("SELECT current_database()")
    engine = create_async_engine(make_url(application_database_url()).set(database=name))
    sessions = async_sessionmaker(engine)
    monkeypatch.setattr(main, "SessionFactory", sessions)
    monkeypatch.setattr(main.sio, "save_session", AsyncMock())
    monkeypatch.setattr(main.sio, "enter_room", AsyncMock())
    monkeypatch.setattr(main, "emit_join_resync", AsyncMock())
    auth = {"organization_id": str(target), "token": create_access_token(UUID(LOCAL), UUID(SESSION_A))}
    sid = str(uuid4())
    try:
        assert await main.connect(sid, {}, auth)
        metadata = main.connected_socket_sessions[sid]
        await change_role(db, target, "administrator")
        async with sessions.begin() as session:
            await set_rls_context(session, target, UUID(LOCAL))
            fingerprint = await main._load_role_fingerprint(session, target, UUID(LOCAL))
            result = await session.execute(
                text("SELECT sid, is_valid FROM public.revalidate_socket_sessions(CAST(:sockets AS JSONB))"),
                {"sockets": json.dumps([{"sid": sid, **metadata, "role_fingerprint": fingerprint}], default=str)},
            )
            assert result.one() == (sid, False)
        assert await main.connect(sid, {}, auth) is False
    finally:
        main.connected_socket_sessions.pop(sid, None)
        await engine.dispose()


@pytest.mark.parametrize("flow", [{"schema": 72}], indirect=True)
async def test_fresh_delivery_denies_protected_member_without_factor(flow):
    principal = await candidate(flow)
    key = (principal["user_id"], principal["session_id"])
    assert await authorize(flow, [principal]) == {key: "DENY"}
    await flow.admin.execute("""
        INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step) VALUES ($1, decode('01', 'hex'), 0)
    """, USER)
    assert await authorize(flow, [principal]) == {key: "ALLOW"}
