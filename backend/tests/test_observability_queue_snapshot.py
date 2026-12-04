import asyncpg
import pytest

from migration_helpers import apply_migrations, throwaway_database

SNAPSHOT = "SELECT * FROM public.observability_queue_snapshot()"
CLASSES = {"outbox_relay", "notification_email", "webhook", "account_email", "privacy_cleanup"}


@pytest.mark.parametrize("incremental", [False, True])
async def test_snapshot_roles_and_empty_database(database_admin_url, incremental):
    async with throwaway_database(database_admin_url, last=78 if incremental else 79) as db:
        if incremental:
            assert not await db.fetchval("SELECT to_regprocedure('public.observability_queue_snapshot()') IS NOT NULL")
            await apply_migrations(db, first=79, last=79)
        assert not await db.fetchval("""
            SELECT bool_or(rolsuper OR rolbypassrls OR rolinherit OR rolcreaterole)
            FROM pg_roles WHERE rolname IN ('bracket_observability_reader', 'bracket_observability_sampler')
        """)
        definer_functions = await db.fetch("""
            SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'public' AND p.prosecdef
              AND has_function_privilege('bracket_observability_sampler', p.oid, 'EXECUTE')
        """)
        assert [r["proname"] for r in definer_functions] == ["observability_queue_snapshot"]
        assert not await db.fetchval("SELECT pg_has_role('bracket_observability_sampler', 'bracket_observability_reader', 'MEMBER')")
        assert not await db.fetchval("SELECT has_function_privilege('bracket_app', 'public.observability_queue_snapshot()', 'EXECUTE')")
        assert not await db.fetchval("""
            SELECT EXISTS (SELECT FROM pg_proc p, aclexplode(p.proacl) a
                WHERE p.oid = 'public.observability_queue_snapshot()'::regprocedure AND a.grantee = 0)
        """)
        await db.execute("SET ROLE bracket_observability_sampler")
        rows = await db.fetch(SNAPSHOT)
        assert {r["work_class"] for r in rows} == CLASSES
        assert all((r["eligible"], r["deferred"], r["in_progress"], r["oldest_age_seconds"]) == (0, 0, 0, 0) for r in rows)
        assert len({r["sample_at"] for r in rows}) == 1
        for table in ("outbox_events", "account_email_jobs", "player_privacy_object_jobs", "rosters"):
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await db.execute(f"SELECT * FROM public.{table}")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await db.execute("SELECT public.claim_outbox_events()")


async def test_snapshot_tracks_real_claim_and_completion_across_tenants(database_admin_url):
    async with throwaway_database(database_admin_url, last=79) as db:
        ids = await db.fetch("""
            INSERT INTO public.organizations(name, slug) VALUES ('First', 'first'), ('Second', 'second')
            RETURNING id
        """)
        async with db.transaction():
            due = await db.fetchval("""
                INSERT INTO public.outbox_events(organization_id, event_type, payload, available_at)
                VALUES ($1, 'PUBLIC_EVENT', '{}', CURRENT_TIMESTAMP - INTERVAL '20 seconds') RETURNING id
            """, ids[0]["id"])
            await db.execute("""
                INSERT INTO public.outbox_events(organization_id, event_type, payload, status, available_at, locked_at)
                VALUES ($1, 'PUBLIC_EVENT', '{}', 'processing', CURRENT_TIMESTAMP - INTERVAL '2 days',
                            CURRENT_TIMESTAMP - INTERVAL '5 minutes 10 seconds'),
                       ($1, 'NOTIFICATION_EMAIL', '{}', 'pending', CURRENT_TIMESTAMP + INTERVAL '1 minute', NULL),
                       ($1, 'NOTIFICATION_INBOX', '{}', 'pending', CURRENT_TIMESTAMP, NULL),
                       ($1, 'SANCTION_CASE_NOTICE_INTERNAL', '{}', 'pending', CURRENT_TIMESTAMP, NULL),
                       ($1, 'SANCTION_CASE_NOTICE_EMAIL', '{}', 'pending', CURRENT_TIMESTAMP, NULL),
                       ($1, 'RECTIFICATION_DECISION_EMAIL', '{}', 'pending', CURRENT_TIMESTAMP, NULL),
                       ($1, 'WEBHOOK_DELIVERY', '{}', 'processing', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """, ids[1]["id"])
            await db.execute("""
                INSERT INTO public.account_email_jobs(kind) VALUES ('password_reset_request');
                INSERT INTO public.player_privacy_object_jobs(object_key, available_at)
                VALUES ('due', CURRENT_TIMESTAMP - INTERVAL '3 seconds'), ('later', CURRENT_TIMESTAMP + INTERVAL '1 hour')
            """)
            org = ids[1]["id"]
            tournament = await db.fetchval("""
                INSERT INTO public.tournaments (organization_id, name, season, start_date)
                VALUES ($1, 'Sample', '2026', '2026-01-01') RETURNING id
            """, org)
            team = await db.fetchval("""
                INSERT INTO public.teams (organization_id, name, short_code)
                VALUES ($1, 'Sample', 'SPL') RETURNING id
            """, org)
            player = await db.fetchval("""
                INSERT INTO public.players (
                    organization_id, first_name, last_name, document_type, national_id_encrypted,
                    national_id_hmac, issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
                ) VALUES ($1, 'Synthetic', 'Player', 'ID', decode('01', 'hex'), repeat('a', 64), 'ESP',
                          decode('02', 'hex'), 21, 2026) RETURNING id
            """, org)
            await db.execute("""
                INSERT INTO public.tournament_teams (organization_id, tournament_id, team_id) VALUES ($1, $2, $3)
            """, org, tournament, team)
            key = f"private/organizations/{org}/tournaments/{tournament}/rosters/{player}/photo.jpg"
            await db.execute("""
                INSERT INTO public.rosters (organization_id, tournament_id, team_id, player_id, dorsal_number,
                                            valid_from, eligible_from, photo_consent, photo_object_key)
                VALUES ($1, $2, $3, $4, 1, now(), now(), true, $5)
            """, org, tournament, team, player, key)
            await db.execute("""
                INSERT INTO public.player_privacy_object_jobs(object_key, available_at)
                VALUES ($1, CURRENT_TIMESTAMP - INTERVAL '2 days')
            """, key)
            await db.execute("SET LOCAL ROLE bracket_observability_sampler")
            before = {r["work_class"]: r for r in await db.fetch(SNAPSHOT)}
            assert before["outbox_relay"]["eligible"] == 2
            assert 20 <= before["outbox_relay"]["oldest_age_seconds"] < 30
            await db.execute("RESET ROLE; SET LOCAL ROLE bracket_app")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with db.transaction():
                    await db.fetch(SNAPSHOT)
            claimed = await db.fetch("SELECT * FROM public.claim_outbox_events(20)")
            assert due in {row["id"] for row in claimed}
            assert await db.fetchval("SELECT public.complete_outbox_event($1)", due)
            await db.execute("RESET ROLE; SET LOCAL ROLE bracket_observability_sampler")
            rows = {r["work_class"]: r for r in await db.fetch(SNAPSHOT)}
            assert rows["outbox_relay"]["in_progress"] == 1
            assert rows["notification_email"]["in_progress"] == 2
            assert rows["notification_email"]["deferred"] == 1
            assert rows["webhook"]["in_progress"] == 1
            assert rows["account_email"]["eligible"] == 1
            assert rows["privacy_cleanup"]["eligible"] == rows["privacy_cleanup"]["deferred"] == 1
            assert 3 <= rows["privacy_cleanup"]["oldest_age_seconds"] < 10


async def test_transition_codes_preserve_old_results_and_match_committed_states(database_admin_url):
    async with throwaway_database(database_admin_url, last=79) as db:
        org = await db.fetchval("INSERT INTO public.organizations(name, slug) VALUES ('Sample', 'sample') RETURNING id")
        async with db.transaction():
            event = await db.fetchval("""
                INSERT INTO public.outbox_events(organization_id, event_type, payload, status)
                VALUES ($1, 'PUBLIC_EVENT', '{}', 'processing') RETURNING id
            """, org)
            job = await db.fetchval("""
                INSERT INTO public.account_email_jobs(kind, status, attempts)
                VALUES ('password_reset_request', 'processing', 5) RETURNING id
            """)
            await db.execute("SET LOCAL ROLE bracket_app")
            assert await db.fetchval("""
                WITH t AS MATERIALIZED (SELECT public.fail_outbox_event($1, 'synthetic') AS changed)
                SELECT CASE WHEN changed THEN current_setting('app.observability_transition', true) END FROM t
            """, event) == "retry"
            assert await db.fetchval("""
                WITH t AS MATERIALIZED (SELECT public.fail_account_email_job($1))
                SELECT current_setting('app.observability_transition', true) FROM t
            """, job) == "terminal"
            assert await db.fetchval("SELECT public.fail_outbox_event($1, 'synthetic')", event) is None
        assert await db.fetchval("SELECT status FROM public.outbox_events WHERE id=$1", event) == "pending"
        assert await db.fetchval("SELECT status FROM public.account_email_jobs WHERE id=$1", job) == "failed"
