from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import throwaway_database
from test_migration_062 import LOCAL, SEED_SQL, SESSION_A


async def test_erasure_removes_personal_fields_but_keeps_sporting_reference(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        org = await db.fetchval("SELECT create_organization_with_owner('Privacy', 'privacy-erasure', $1)", LOCAL)
        player = await db.fetchval("""
            INSERT INTO players (
                organization_id, first_name, last_name, document_type, national_id_encrypted,
                national_id_hmac, issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
            ) VALUES ($1, 'Original', 'Name', 'ID', decode('01', 'hex'), repeat('a', 64), 'ESP',
                      decode('02', 'hex'), 21, 2026)
            RETURNING id
        """, org)
        other_player = await db.fetchval("""
            INSERT INTO players (
                organization_id, first_name, last_name, document_type, national_id_encrypted,
                national_id_hmac, issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
            ) SELECT organization_id, 'Other', last_name, document_type, national_id_encrypted,
                     repeat('b', 64), issuing_country, birth_date_encrypted, age_at_reference, age_reference_year
              FROM players WHERE id = $1 RETURNING id
        """, player)
        tournament = await db.fetchval("""
            INSERT INTO tournaments (organization_id, name, season, start_date)
            VALUES ($1, 'Privacy cup', '2026', '2026-01-01') RETURNING id
        """, org)
        team = await db.fetchval("""
            INSERT INTO teams (organization_id, name, short_code) VALUES ($1, 'Privacy team', 'PRV')
            RETURNING id
        """, org)
        await db.execute("""
            INSERT INTO tournament_teams (organization_id, tournament_id, team_id) VALUES ($1, $2, $3)
        """, org, tournament, team)
        key = f"private/organizations/{org}/tournaments/{tournament}/rosters/{uuid4()}/photo.jpg"
        await db.execute("""
            INSERT INTO rosters (
                organization_id, tournament_id, team_id, player_id, dorsal_number, valid_from,
                eligible_from, photo_consent, photo_object_key
            ) VALUES ($1, $2, $3, $4, 1, now(), now(), TRUE, $6), ($1, $2, $3, $5, 2, now(), now(), TRUE, $6)
        """, org, tournament, team, player, other_player, key)
        version = await db.fetchrow("""
            INSERT INTO tournament_versions (
                organization_id, tournament_id, version_number, rules_config, phase_config,
                status, created_by_member_id, published_at
            )
            SELECT $1, $2, 1, '{}', '{}', 'published', id, now()
            FROM organization_users WHERE organization_id = $1 AND user_id = $3
            RETURNING *
        """, org, tournament, LOCAL)
        await db.execute("UPDATE tournaments SET status = 'finished', published_version_id = $2 WHERE id = $1",
                         tournament, version["id"])
        await db.execute("""
            INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)
            VALUES ($1, decode('01', 'hex'), 1)
        """, LOCAL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            await db.fetchval("SELECT set_config('app.current_organization_id', $1, true)", str(org))
            case = await db.fetchval("""
                SELECT privacy_open_player($1, $2, $3, 'erasure', 'player', NULL, TRUE, FALSE, NULL, NULL)
            """, SESSION_A, org, player)
            erase = "SELECT privacy_erase_player($1, $2, $3)"
            assert not await db.fetchval(erase, SESSION_A, uuid4(), case)
        await db.execute("UPDATE roles SET permissions = permissions - 'MANAGE_PERSONAL_DATA_REQUESTS' WHERE organization_id = $1", org)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            await db.fetchval("SELECT set_config('app.current_organization_id', $1, true)", str(org))
            assert not await db.fetchval(erase, SESSION_A, org, case)
        await db.execute("""
            UPDATE roles r SET permissions = d.system_permissions
            FROM role_definitions d WHERE d.id = r.role_definition_id AND r.organization_id = $1
        """, org)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            await db.fetchval("SELECT set_config('app.current_organization_id', $1, true)", str(org))
            assert await db.fetchval(erase, SESSION_A, org, case)
            assert not await db.fetchval(erase, SESSION_A, org, case)
            assert not await db.fetchval("SELECT privacy_claim_object_job()")
        assert await db.fetchrow("""
            SELECT first_name, last_name, national_id_encrypted, national_id_hmac,
                   birth_date_encrypted, age_at_reference FROM players WHERE id = $1
        """, player) == ("Jugador", "anonimizado", None, None, None, None)
        assert await db.fetchrow("""
            SELECT first_name, last_name, dorsal_number, public_age, photo_url
            FROM v_public_tournament_players WHERE player_id = $1
        """, player) == ("Jugador", "anonimizado", 1, None, None)
        assert await db.fetchrow("SELECT * FROM tournament_versions WHERE id = $1", version["id"]) == version
        roster = await db.fetchval("SELECT id FROM rosters WHERE player_id = $1", player)
        with pytest.raises(asyncpg.CheckViolationError) as consent_error:
            await db.execute("UPDATE rosters SET photo_consent = TRUE WHERE id = $1", roster)
        assert consent_error.value.constraint_name == "privacy_roster_photo_player_not_erased"
        await db.execute("UPDATE rosters SET photo_consent = FALSE, photo_object_key = NULL WHERE player_id = $1", other_player)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            assert await db.fetchval("SELECT privacy_claim_object_job()") == key
            await db.execute("SELECT privacy_finish_object_job($1, FALSE)", key)
            assert not await db.fetchval("SELECT privacy_claim_object_job()")
        await db.execute("UPDATE player_privacy_object_jobs SET available_at = now() WHERE object_key = $1", key)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            assert await db.fetchval("SELECT privacy_claim_object_job()") == key
            await db.execute("SELECT privacy_finish_object_job($1, TRUE)", key)
            assert not await db.fetchval("SELECT privacy_claim_object_job()")
