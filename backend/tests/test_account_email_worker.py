"""Worker de correos de cuenta de la spec 039 (T3).

Opt-in con ``RUN_DATABASE_TESTS=1``; reutiliza la API, el SMTP simulado y la
fábrica de sesiones de ``test_password_recovery_endpoints``.
"""

from __future__ import annotations

import logging
import smtplib
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.core import email as email_service
from app.modules.identity.password_recovery import token_hash
from app.workers import account_email
from tests import test_password_recovery_endpoints as shared

client = shared.client
sent = shared.sent
create_user = shared.create_user
run_worker = shared.run_worker


@pytest.mark.parametrize("providers, expected", [
    (("microsoft",), "Continuar con Microsoft"),
    (("google", "microsoft"), "Continuar con Google"),
    ((), None),
])
async def test_forgot_worker_reminds_account_of_a_linked_provider(
    client, db_session, database_admin_url, monkeypatch, providers, expected,
):
    admin = await shared.connect(database_admin_url)
    address = f"forgot-{uuid4().hex}@example.com"
    user = await admin.fetchval("INSERT INTO users (email, full_name) VALUES ($1, 'Forgot') RETURNING id", address)
    try:
        await admin.executemany(
            "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, $2, $3)",
            [(user, provider, uuid4().hex) for provider in providers],
        )
        messages = []

        async def send(recipient, _subject, body):
            if recipient == address:
                messages.append(body)

        monkeypatch.setattr(email_service, "_send_account_email", send)
        assert (await client.post("/api/v1/auth/password/forgot", json={"email": address})).status_code == 202
        await run_worker(db_session)
        if expected is None:
            assert messages == []
        else:
            assert len(messages) == 1 and expected in messages[0]
    finally:
        await db_session.rollback()
        await admin.execute("DELETE FROM users WHERE id = $1", user)
        await admin.close()


async def pending_targets(db, token: str) -> int:
    return (await db.execute(
        text("SELECT count(*) FROM password_reset_target(:h)"), {"h": token_hash(token)},
    )).scalar_one()


async def test_forgot_worker_smtp_failure_invalidates_the_link_and_hides_the_email(
    client, db_session, monkeypatch, caplog,
):
    _, email = await create_user(db_session)
    urls: list[str] = []

    async def failing(recipient, url, _expires_at):
        urls.append(url)
        raise smtplib.SMTPRecipientsRefused({recipient: (550, b"rejected")})

    monkeypatch.setattr(account_email, "send_password_reset_email", failing)
    caplog.set_level(logging.DEBUG)
    await client.post("/api/v1/auth/password/forgot", json={"email": email})
    assert await run_worker(db_session) == 1
    token = urls[0].split("#", 1)[1]
    assert await pending_targets(db_session, token) == 0
    assert await run_worker(db_session) == 0, "el reintento espera su turno"
    assert "SMTPRecipientsRefused" in caplog.text
    assert email not in caplog.text and token not in caplog.text and urls[0] not in caplog.text


async def test_forgot_worker_discards_requests_older_than_the_link_lifetime(client, db_session, sent, monkeypatch):
    _, email = await create_user(db_session)
    monkeypatch.setattr(account_email, "job_should_expire", lambda _created_at, _now: True)
    await client.post("/api/v1/auth/password/forgot", json={"email": email})
    assert await run_worker(db_session) == 1
    assert sent == []
    assert await run_worker(db_session) == 0, "el trabajo caducado queda procesado, sin reintento"


async def test_forgot_worker_emits_a_distinct_token_per_request(client, db_session, sent):
    _, email = await create_user(db_session)
    for _ in range(2):
        await client.post("/api/v1/auth/password/forgot", json={"email": email})
    assert await run_worker(db_session) == 2
    tokens = [message[2].split("#", 1)[1] for message in sent]
    assert len(set(tokens)) == 2 and all(len(token) >= 43 for token in tokens)
    assert [await pending_targets(db_session, token) for token in tokens] == [0, 1]
