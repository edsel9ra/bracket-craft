import asyncio
import json
from contextlib import asynccontextmanager
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import asyncpg
import pytest
from fastapi import UploadFile
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.database import set_rls_context
from app.core.tenancy import AuthContext
from app.modules.tournaments.routes import rosters
from app.modules.tournaments.schemas import CreateRosterPlayerRequest
from db_helpers import application_database_url
from migration_helpers import connect, throwaway_database
from scripts import rotate_player_data_key as rotation
from test_migration_062 import LOCAL, SEED_SQL

ADMIN = "postgresql+asyncpg://operator:fixture-dsn-password@localhost/fixture"
OLD = "fixture previous key (not a real secret)"
NEW = "fixture replacement key (not a real secret)"


@pytest.fixture
def cli_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_ADMIN_URL", ADMIN)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://runtime@localhost/fixture")
    for name, value in (("CURRENT", OLD), ("NEW", NEW)):
        mount = tmp_path / name
        mount.write_text(value, encoding="utf-8")
        monkeypatch.setenv(f"PLAYER_DATA_{name}_KEY_FILE", str(mount))


@pytest.mark.parametrize(("mode", "keys"), [("rotate", (OLD, NEW)), ("verify", (NEW,))])
def test_cli_reads_only_explicit_mounts(cli_environment, monkeypatch, capsys, mode, keys):
    if mode == "verify":
        monkeypatch.delenv("PLAYER_DATA_CURRENT_KEY_FILE")
    run = AsyncMock(return_value=rotation.Counts(3, 4, 2, 5, 1))
    monkeypatch.setattr(rotation, "run", run)
    assert rotation.main([mode]) == 0
    run.assert_awaited_once_with(ADMIN, mode, keys)
    output = capsys.readouterr().out
    assert "documentos=3" in output and "correos=2" in output
    assert all(secret not in output for secret in (ADMIN, OLD, NEW))


def test_cli_can_rotate_away_from_development_key(cli_environment, monkeypatch, tmp_path):
    current_key = rotation.DEVELOPMENT_PLAYER_DATA_KEY
    (tmp_path / "CURRENT").write_text(current_key, encoding="utf-8")
    run = AsyncMock(return_value=rotation.Counts(3, 4, 2, 5, 1))
    monkeypatch.setattr(rotation, "run", run)

    assert rotation.main(["rotate"]) == 0
    run.assert_awaited_once_with(ADMIN, "rotate", (current_key, NEW))


@pytest.mark.parametrize(
    "error", ["no_admin", "no_current", "no_new", "same_keys", "development_key", "positional_key"],
)
def test_cli_rejects_unsafe_inputs(cli_environment, monkeypatch, capsys, tmp_path, error):
    args = ["rotate"]
    if error == "no_admin":
        monkeypatch.delenv("DATABASE_ADMIN_URL")
    elif error == "no_current":
        monkeypatch.delenv("PLAYER_DATA_CURRENT_KEY_FILE")
    elif error == "no_new":
        monkeypatch.delenv("PLAYER_DATA_NEW_KEY_FILE")
    elif error == "same_keys":
        (tmp_path / "NEW").write_text(OLD, encoding="utf-8")
    elif error == "development_key":
        (tmp_path / "NEW").write_text(rotation.DEVELOPMENT_PLAYER_DATA_KEY, encoding="utf-8")
    else:
        args.append(NEW)
    run = AsyncMock()
    monkeypatch.setattr(rotation, "run", run)
    assert rotation.main(args) == 2
    run.assert_not_awaited()
    assert all(secret not in capsys.readouterr().err for secret in (ADMIN, OLD, NEW))


def test_cli_sanitizes_driver_errors(cli_environment, monkeypatch, capsys):
    monkeypatch.setattr(
        rotation, "run", AsyncMock(side_effect=RuntimeError(f"driver: {ADMIN} {OLD} {NEW}")),
    )
    assert rotation.main(["rotate"]) == 1
    captured = capsys.readouterr()
    assert "mediante verify" in captured.err
    assert all(secret not in captured.err + captured.out for secret in (ADMIN, OLD, NEW))


DOCUMENT = "Fixture 01234"
BIRTH_DATE = "2001-02-03"
EMAIL = "rotation@example.test"
INSERT_PLAYER = """
    INSERT INTO players (
        organization_id, first_name, last_name, document_type, issuing_country,
        national_id_encrypted, national_id_hmac, birth_date_encrypted, age_at_reference, age_reference_year
    )
    VALUES ($1, 'Test', 'Player', 'ID', 'ESP', pgp_sym_encrypt($2, $4),
            encode(hmac($2, $4, 'sha256'), 'hex'), pgp_sym_encrypt($3, $4), 25, 2026)
    RETURNING id
"""


@pytest.fixture
async def rotation_db(database_admin_url):
    async with throwaway_database(database_admin_url, last=78) as db:
        database = await db.fetchval("SELECT current_database()")
        url = make_url(database_admin_url).set(database=database).render_as_string(hide_password=False)
        yield db, url


async def _seed_rotation(db, key=OLD):
    await db.execute(SEED_SQL)
    org_a = await db.fetchval("SELECT create_organization_with_owner('First', 'rotation-first', $1)", LOCAL)
    org_b = await db.fetchval("SELECT create_organization_with_owner('Second', 'rotation-second', $1)", LOCAL)
    player_a = await db.fetchval(INSERT_PLAYER, org_a, DOCUMENT, BIRTH_DATE, key)
    player_b = await db.fetchval(INSERT_PLAYER, org_b, DOCUMENT, BIRTH_DATE, key)
    erased = await db.fetchval("""
        INSERT INTO players (organization_id, first_name, last_name, erased_at)
        VALUES ($1, 'Jugador', 'anonimizado', CURRENT_TIMESTAMP) RETURNING id
    """, org_a)
    case = await db.fetchval("""
        INSERT INTO player_privacy_requests (
            organization_id, player_id, opened_by_member_id, requester_kind, purpose, expires_at, recipient_email
        )
        SELECT $1, $2, ou.id, 'player', 'export', CURRENT_TIMESTAMP + INTERVAL '1 hour', pgp_sym_encrypt($4, $5)
        FROM organization_users ou WHERE ou.organization_id = $1 AND ou.user_id = $3
        RETURNING id
    """, org_a, player_a, LOCAL, EMAIL, key)
    await db.execute("""
        INSERT INTO player_privacy_requests (
            organization_id, player_id, opened_by_member_id, requester_kind, purpose, expires_at, status
        )
        SELECT organization_id, player_id, opened_by_member_id, requester_kind, purpose, expires_at, 'rejected'
        FROM player_privacy_requests WHERE id = $1
    """, case)
    return org_a, org_b, player_a, player_b, erased, case


async def _snapshot(db):
    return (
        await db.fetch("SELECT * FROM players ORDER BY id"),
        await db.fetch("SELECT * FROM player_privacy_requests ORDER BY id"),
    )


async def test_rotation_transaction_preserves_values_and_scope(rotation_db):
    db, url = rotation_db
    org_a, org_b, player_a, player_b, erased, case = await _seed_rotation(db)
    before = await _snapshot(db)
    assert await rotation.run(url, "rotate", (OLD, NEW)) == rotation.Counts(2, 2, 1, 3, 2)
    after = await _snapshot(db)
    for old_rows, new_rows, fields in zip(before, after, (
        {"national_id_encrypted", "national_id_hmac", "birth_date_encrypted"},
        {"recipient_email"},
    ), strict=True):
        for old, new in zip(old_rows, new_rows, strict=True):
            for field in old.keys():
                if field not in fields or old[field] is None:
                    assert old[field] == new[field]
                else:
                    assert old[field] != new[field]
    documents = await db.fetch("""
        SELECT id, organization_id, pgp_sym_decrypt(national_id_encrypted, $1) AS doc,
               pgp_sym_decrypt(birth_date_encrypted, $1) AS birth,
               national_id_hmac = encode(hmac($2, $1, 'sha256'), 'hex') AS valid
        FROM players WHERE id <> $3
    """, NEW, DOCUMENT, erased)
    assert {(r["id"], r["organization_id"]) for r in documents} == {(player_a, org_a), (player_b, org_b)}
    assert {(r["doc"], r["birth"], r["valid"]) for r in documents} == {(DOCUMENT, BIRTH_DATE, True)}
    assert await db.fetchval("SELECT pgp_sym_decrypt(recipient_email, $2) FROM player_privacy_requests WHERE id = $1",
                             case, NEW) == EMAIL
    with pytest.raises(asyncpg.UniqueViolationError):
        await db.fetchval(INSERT_PLAYER, org_a, DOCUMENT, BIRTH_DATE, NEW)


@pytest.mark.parametrize("failure", ["wrong_key", "corrupt", "hmac", "date", "between_tables", "collision", "empty"])
async def test_rotation_transaction_rejects_without_partial_updates(rotation_db, failure):
    db, url = rotation_db
    keys = (OLD, NEW)
    expected = rotation.NoData
    if failure != "empty":
        org, _, player, *_ = await _seed_rotation(db)
        if failure == "wrong_key":
            keys = ("unrelated fixture key that is incorrect", NEW)
            expected = asyncpg.PostgresError
        elif failure == "corrupt":
            await db.execute("UPDATE player_privacy_requests SET recipient_email = decode('01', 'hex')")
            expected = asyncpg.PostgresError
        elif failure == "hmac":
            await db.execute("UPDATE players SET national_id_hmac = repeat('1', 64) WHERE id = $1", player)
            expected = rotation.InconsistentData
        elif failure == "date":
            await db.execute("UPDATE players SET birth_date_encrypted = pgp_sym_encrypt('not-a-date', $1)"
                             " WHERE id = $2", OLD, player)
            expected = rotation.InconsistentData
        elif failure == "between_tables":
            await db.execute("""
                CREATE FUNCTION public.test_rotation_abort() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'fixture update rejection'; END;
                $$;
                CREATE TRIGGER test_rotation_abort BEFORE UPDATE OF recipient_email ON player_privacy_requests
                FOR EACH ROW EXECUTE FUNCTION public.test_rotation_abort();
            """)
            expected = asyncpg.RaiseError
        else:
            await db.fetchval(INSERT_PLAYER, org, "different document", BIRTH_DATE, OLD)
            await db.execute("""
                CREATE FUNCTION public.test_rotation_collision() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN NEW.national_id_hmac := repeat('1', 64); RETURN NEW; END;
                $$;
                CREATE TRIGGER test_rotation_collision BEFORE UPDATE OF national_id_hmac ON players
                FOR EACH ROW EXECUTE FUNCTION public.test_rotation_collision();
            """)
            expected = asyncpg.UniqueViolationError
    before = await _snapshot(db)
    with pytest.raises(expected):
        await rotation.run(url, "rotate", keys)
    assert await _snapshot(db) == before


async def test_rotation_transaction_times_out_without_waiting_for_writer(rotation_db):
    db, url = rotation_db
    await _seed_rotation(db)
    async with db.transaction():
        await db.execute("LOCK TABLE player_privacy_requests IN ROW EXCLUSIVE MODE")
        with pytest.raises(asyncpg.LockNotAvailableError):
            await rotation.run(url, "rotate", (OLD, NEW))


async def test_verify_counts_independently_without_writes(rotation_db):
    db, url = rotation_db
    await _seed_rotation(db)
    counts = await rotation.run(url, "rotate", (OLD, NEW))
    before = await _snapshot(db)
    assert await rotation.run(url, "verify", (NEW,)) == counts
    with pytest.raises(asyncpg.PostgresError):
        await rotation.run(url, "verify", (OLD,))
    assert await _snapshot(db) == before


async def test_verify_distinguishes_empty_database(rotation_db):
    db, url = rotation_db
    with pytest.raises(rotation.NoData):
        await rotation.run(url, "verify", (NEW,))
    assert await _snapshot(db) == ([], [])


async def test_verify_can_check_development_key_as_previous_state(
    rotation_db, cli_environment, monkeypatch, tmp_path, capsys,
):
    db, url = rotation_db
    current = rotation.DEVELOPMENT_PLAYER_DATA_KEY
    await _seed_rotation(db, key=current)
    before = await _snapshot(db)
    monkeypatch.setenv("DATABASE_ADMIN_URL", url)
    monkeypatch.delenv("PLAYER_DATA_CURRENT_KEY_FILE")
    candidate = tmp_path / "NEW"

    assert await asyncio.to_thread(rotation.main, ["verify"]) == 1
    candidate.write_text(current, encoding="utf-8")
    assert await asyncio.to_thread(rotation.main, ["verify"]) == 0
    output = capsys.readouterr().out
    assert "documentos=2" in output and "correos=1" in output
    assert current not in output
    assert await _snapshot(db) == before


async def test_verify_detects_hmac_drift(rotation_db):
    db, url = rotation_db
    await _seed_rotation(db)
    await db.execute("UPDATE players SET national_id_hmac = repeat('1', 64) WHERE national_id_hmac IS NOT NULL")
    before = await _snapshot(db)
    with pytest.raises(rotation.InconsistentData):
        await rotation.run(url, "verify", (OLD,))
    assert await _snapshot(db) == before


async def test_verify_resolves_lost_commit_ack_without_retry(rotation_db, monkeypatch):
    db, url = rotation_db
    await _seed_rotation(db)
    connect = asyncpg.connect
    connections = 0

    class LostCommitAck:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        @asynccontextmanager
        async def transaction(self, **options):
            async with self.connection.transaction(**options):
                yield
            raise ConnectionError("lost commit acknowledgement")

    async def connect_with_lost_ack(*args, **kwargs):
        nonlocal connections
        connections += 1
        connection = await connect(*args, **kwargs)
        return LostCommitAck(connection) if connections == 1 else connection

    monkeypatch.setattr(rotation.asyncpg, "connect", connect_with_lost_ack)
    with pytest.raises(ConnectionError):
        await rotation.run(url, "rotate", (OLD, NEW))
    assert connections == 1
    assert await rotation.run(url, "verify", (NEW,)) == rotation.Counts(2, 2, 1, 3, 2)
    with pytest.raises(asyncpg.PostgresError):
        await rotation.run(url, "verify", (OLD,))


def test_cli_verify_reports_empty_without_accreditation(cli_environment, monkeypatch, capsys):
    monkeypatch.setattr(rotation, "run", AsyncMock(side_effect=rotation.NoData))
    assert rotation.main(["verify"]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert "Sin datos para validar la clave" in captured.err


def _runtime_url(admin_url):
    return make_url(application_database_url()).set(database=make_url(admin_url).database)


async def test_runtime_role_cannot_rotate_or_read_protected_columns(rotation_db):
    db, url = rotation_db
    org_a, org_b, player_a, player_b, _, _ = await _seed_rotation(db)
    await rotation.run(url, "rotate", (OLD, NEW))
    runtime_url = _runtime_url(url).render_as_string(hide_password=False)
    with pytest.raises(rotation.UnauthorizedRole):
        await rotation.run(runtime_url, "rotate", (NEW, OLD))
    with pytest.raises(rotation.UnauthorizedRole):
        await rotation.run(runtime_url, "verify", (NEW,))
    runtime = await connect(runtime_url)
    try:
        assert await runtime.fetchval("SELECT current_user") == "bracket_app"
        for statement in (
            "SELECT national_id_encrypted FROM players",
            "SELECT birth_date_encrypted FROM players",
            "UPDATE players SET national_id_encrypted = NULL",
            "UPDATE players SET birth_date_encrypted = NULL",
            "SELECT recipient_email FROM player_privacy_requests",
            "UPDATE player_privacy_requests SET recipient_email = NULL",
        ):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await runtime.execute(statement)
        async with runtime.transaction():
            await runtime.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            await runtime.fetchval("SELECT set_config('app.current_organization_id', $1, true)", str(org_a))
            assert await runtime.fetchval("SELECT id FROM players WHERE id = $1", player_a) == player_a
            assert await runtime.fetchval("SELECT id FROM players WHERE id = $1", player_b) is None
            assert await runtime.fetchval(INSERT_PLAYER, org_a, "new fixture document", BIRTH_DATE, NEW)
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with runtime.transaction():
                    await runtime.fetchval(INSERT_PLAYER, org_b, "cross-tenant document", BIRTH_DATE, NEW)
    finally:
        await runtime.close()


async def _team_registered_in(db, org):
    team = await db.fetchval("""
        INSERT INTO teams (organization_id, name, short_code) VALUES ($1, 'Rotation team', 'ROT')
        RETURNING id
    """, org)
    tournament = await db.fetchval("""
        INSERT INTO tournaments (organization_id, name, season, start_date, status, current_draft_config)
        VALUES ($1, 'Rotation cup', '2026', DATE '2026-01-01', 'draft', '{}'::jsonb)
        RETURNING id
    """, org)
    await db.execute("""
        INSERT INTO tournament_teams (organization_id, tournament_id, team_id) VALUES ($1, $2, $3)
    """, org, tournament, team)
    return tournament, team


async def test_runtime_registration_and_csv_reuse_player_in_each_organization(rotation_db, monkeypatch):
    db, url = rotation_db
    org_a, org_b, player_a, player_b, *_ = await _seed_rotation(db)
    await rotation.run(url, "rotate", (OLD, NEW))
    settings = SimpleNamespace(player_data_key=NEW, storage_max_archive_bytes=1024)
    monkeypatch.setattr(rosters, "get_settings", lambda: settings)
    csv = (
        "first_name,last_name,national_id,birth_date,dorsal_number,document_type,issuing_country\n"
        f"Test,Import,{DOCUMENT},{BIRTH_DATE},7,ID,ESP\n"
    ).encode()
    engine = create_async_engine(_runtime_url(url))
    try:
        for org, player, other in ((org_a, player_a, player_b), (org_b, player_b, player_a)):
            member = await db.fetchrow("""
                SELECT id, user_id FROM organization_users WHERE organization_id = $1 AND user_id = $2
            """, org, LOCAL)
            context = AuthContext(member["user_id"], org, member["id"])
            tournament, team = await _team_registered_in(db, org)
            async with AsyncSession(engine) as session:
                async with session.begin():
                    await set_rls_context(session, org, context.user_id)
                    assert (await session.execute(text("SELECT current_user"))).scalar_one() == "bracket_app"
                    assert (await session.execute(
                        text("SELECT count(*) FROM players WHERE id = :other"), {"other": other},
                    )).scalar_one() == 0
                created = await rosters.create_roster_player(
                    tournament, CreateRosterPlayerRequest(
                        team_id=team, first_name="Test", last_name="New", document_type="ID",
                        national_id=DOCUMENT, issuing_country="ESP", birth_date=BIRTH_DATE, dorsal_number=7,
                    ), context, session,
                )
                assert created["player_id"] == player
                other_tournament = await db.fetchval("""
                    INSERT INTO tournaments (organization_id, name, season, start_date, status, current_draft_config)
                    VALUES ($1, 'Rotation import cup', '2026', DATE '2026-01-01', 'draft', '{}'::jsonb)
                    RETURNING id
                """, org)
                await db.execute("""
                    INSERT INTO tournament_teams (organization_id, tournament_id, team_id) VALUES ($1, $2, $3)
                """, org, other_tournament, team)
                imported = await rosters.create_roster_players_bulk(
                    other_tournament, team, UploadFile(BytesIO(csv), filename="players.csv"), None,
                    context, session,
                )
                assert imported["count"] == 1
                assert imported["players"][0]["player_id"] == player
    finally:
        await engine.dispose()
    assert await db.fetchval("SELECT count(*) FROM players") == 3


async def test_runtime_export_only_with_authorized_valid_delivery_after_rotation(rotation_db):
    db, url = rotation_db
    *_, case = await _seed_rotation(db)
    digest = "a" * 64
    await db.execute("""
        UPDATE player_privacy_requests SET status = 'authorized', delivery_session_digest = $2,
            delivery_session_expires_at = CURRENT_TIMESTAMP + INTERVAL '1 hour'
        WHERE id = $1
    """, case, digest)
    assert not await db.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a
            WHERE p.oid = 'public.privacy_export_player(uuid,text,text)'::regprocedure
              AND a.grantee = 0 AND a.privilege_type = 'EXECUTE'
        )
    """)
    runtime = await connect(_runtime_url(url).render_as_string(hide_password=False))
    try:
        query = "SELECT document FROM privacy_export_player($1, $2, $3)"
        original = json.loads(await runtime.fetchval(query, case, digest, OLD))
        await rotation.run(url, "rotate", (OLD, NEW))
        assert json.loads(await runtime.fetchval(query, case, digest, NEW)) == original
        assert original["player"]["national_id"] == DOCUMENT
        assert original["player"]["birth_date"] == BIRTH_DATE
        assert await runtime.fetchval(query, case, "b" * 64, NEW) is None
        assert await runtime.fetchval(query, uuid4(), digest, NEW) is None
        await db.execute("""
            UPDATE player_privacy_requests SET delivery_session_expires_at = CURRENT_TIMESTAMP - INTERVAL '1 hour'
            WHERE id = $1
        """, case)
        assert await runtime.fetchval(query, case, digest, NEW) is None
        await db.execute("""
            UPDATE player_privacy_requests SET status = 'rejected',
                delivery_session_expires_at = CURRENT_TIMESTAMP + INTERVAL '1 hour'
            WHERE id = $1
        """, case)
        assert await runtime.fetchval(query, case, digest, NEW) is None
    finally:
        await runtime.close()
