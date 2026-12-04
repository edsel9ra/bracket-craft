"""One-off administrative operation for PLAYER_DATA_KEY."""

import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import asyncpg
from sqlalchemy.engine import make_url

from app.core.config import DEVELOPMENT_PLAYER_DATA_KEY


@dataclass(frozen=True)
class Counts:
    documents: int
    dates: int
    emails: int
    players: int
    requests: int


class UnauthorizedRole(Exception):
    pass


class InconsistentData(Exception):
    pass


class NoData(Exception):
    pass


async def _validated_counts(connection: asyncpg.Connection, key: str) -> Counts:
    players = await connection.fetchrow("""
        SELECT count(*) AS total, count(national_id_encrypted) AS documents,
               count(birth_date_encrypted) AS dates,
               count(*) FILTER (WHERE
                   national_id_hmac IS DISTINCT FROM
                       encode(public.hmac(public.pgp_sym_decrypt(national_id_encrypted, $1), $1, 'sha256'), 'hex')
                   OR CASE WHEN birth_date_encrypted IS NOT NULL THEN NOT (
                       public.pgp_sym_decrypt(birth_date_encrypted, $1) ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                       AND pg_input_is_valid(public.pgp_sym_decrypt(birth_date_encrypted, $1), 'date')
                   ) ELSE false END
               ) AS invalid
        FROM public.players
    """, key)
    requests = await connection.fetchrow("""
        SELECT count(*) AS total, count(public.pgp_sym_decrypt(recipient_email, $1)) AS emails
        FROM public.player_privacy_requests
    """, key)
    if players["invalid"]:
        raise InconsistentData
    counts = Counts(players["documents"], players["dates"], requests["emails"], players["total"], requests["total"])
    if not (counts.documents or counts.dates or counts.emails):
        raise NoData
    return counts


async def _rotate(connection: asyncpg.Connection, old: str, new: str) -> Counts:
    async with connection.transaction():
        await connection.execute("SET LOCAL lock_timeout = '5s'")
        await connection.execute("LOCK TABLE public.players, public.player_privacy_requests IN ACCESS EXCLUSIVE MODE")
        counts = await _validated_counts(connection, old)
        if await connection.fetchval("""
            SELECT EXISTS (
                SELECT 1 FROM public.players WHERE national_id_encrypted IS NOT NULL
                GROUP BY organization_id, document_type, issuing_country,
                         public.hmac(public.pgp_sym_decrypt(national_id_encrypted, $1), $2, 'sha256')
                HAVING count(*) > 1
            )
        """, old, new):
            raise InconsistentData
        await connection.execute("""
            CREATE TEMP TABLE rotation_players ON COMMIT DROP AS
            SELECT id, national_id_encrypted, national_id_hmac, birth_date_encrypted
            FROM public.players;
            CREATE TEMP TABLE rotation_requests ON COMMIT DROP AS
            SELECT id, recipient_email FROM public.player_privacy_requests;
        """)
        await connection.execute("""
            UPDATE public.players
            SET national_id_encrypted = public.pgp_sym_encrypt(public.pgp_sym_decrypt(national_id_encrypted, $1), $2),
                national_id_hmac = encode(
                    public.hmac(public.pgp_sym_decrypt(national_id_encrypted, $1), $2, 'sha256'), 'hex'
                ),
                birth_date_encrypted = public.pgp_sym_encrypt(public.pgp_sym_decrypt(birth_date_encrypted, $1), $2)
            WHERE national_id_encrypted IS NOT NULL OR birth_date_encrypted IS NOT NULL
        """, old, new)
        await connection.execute("""
            UPDATE public.player_privacy_requests
            SET recipient_email = public.pgp_sym_encrypt(public.pgp_sym_decrypt(recipient_email, $1), $2)
            WHERE recipient_email IS NOT NULL
        """, old, new)
        if await connection.fetchval("""
            SELECT EXISTS (
                SELECT 1 FROM public.players p FULL JOIN pg_temp.rotation_players b USING (id)
                WHERE p.id IS NULL OR b.id IS NULL OR
                    public.pgp_sym_decrypt(p.national_id_encrypted, $2) COLLATE "C"
                    IS DISTINCT FROM public.pgp_sym_decrypt(b.national_id_encrypted, $1) OR
                    p.national_id_hmac IS DISTINCT FROM encode(
                        public.hmac(public.pgp_sym_decrypt(b.national_id_encrypted, $1), $2, 'sha256'), 'hex'
                    ) OR
                    public.pgp_sym_decrypt(p.birth_date_encrypted, $2) COLLATE "C"
                    IS DISTINCT FROM public.pgp_sym_decrypt(b.birth_date_encrypted, $1)
            ) OR EXISTS (
                SELECT 1 FROM public.player_privacy_requests p
                FULL JOIN pg_temp.rotation_requests b USING (id)
                WHERE p.id IS NULL OR b.id IS NULL OR
                    public.pgp_sym_decrypt(p.recipient_email, $2) COLLATE "C"
                    IS DISTINCT FROM public.pgp_sym_decrypt(b.recipient_email, $1)
            )
        """, old, new):
            raise InconsistentData
    return counts


async def run(admin_url: str, mode: str, keys: tuple[str, ...]) -> Counts:
    url = make_url(admin_url)
    if url.drivername not in {"postgresql", "postgresql+asyncpg"} or not url.database:
        raise ValueError
    connection = await asyncpg.connect(
        url.set(drivername="postgresql").render_as_string(hide_password=False),
        timeout=10,
        server_settings={"search_path": "pg_catalog", "client_min_messages": "error"},
    )
    try:
        if not await connection.fetchval("""
            SELECT current_user <> 'bracket_app' AND (rolsuper OR rolbypassrls)
            FROM pg_catalog.pg_roles WHERE rolname = current_user
        """):
            raise UnauthorizedRole
        if mode == "rotate":
            return await _rotate(connection, *keys)
        if mode == "verify":
            async with connection.transaction(isolation="repeatable_read", readonly=True):
                return await _validated_counts(connection, *keys)
        raise ValueError
    finally:
        await connection.close(timeout=10)


def _read_key(name: str) -> str:
    key = Path(os.environ[name]).read_bytes().decode("utf-8")
    if len(key.strip()) < 32 or "\x00" in key:
        raise ValueError
    return key


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--help"], ["-h"]):
        print("Uso: python -m scripts.rotate_player_data_key {rotate|verify}")
        return 0
    execution = uuid4()
    prefix = f"ejecución={execution}"
    if args not in (["rotate"], ["verify"]):
        print(f"{prefix} Modo inválido. Use rotate o verify, sin argumentos adicionales.", file=sys.stderr)
        return 2
    mode = args[0]
    try:
        admin_url = os.environ["DATABASE_ADMIN_URL"].strip()
        if not admin_url:
            raise ValueError
        new_key = _read_key("PLAYER_DATA_NEW_KEY_FILE")
        if mode == "rotate" and new_key == DEVELOPMENT_PLAYER_DATA_KEY:
            raise ValueError
        keys = (_read_key("PLAYER_DATA_CURRENT_KEY_FILE"), new_key) if mode == "rotate" else (new_key,)
        if mode == "rotate" and keys[0] == new_key:
            raise ValueError
    except (KeyError, OSError, ValueError):
        print(f"{prefix} Configuración administrativa o archivos de clave inválidos.", file=sys.stderr)
        return 2
    try:
        counts = asyncio.run(run(admin_url, mode, keys))
    except NoData:
        print(f"{prefix} Sin datos para validar la clave; no se acredita la operación.", file=sys.stderr)
        return 1
    except UnauthorizedRole:
        print(f"{prefix} Se requiere una conexión administrativa autorizada.", file=sys.stderr)
        return 2
    except (Exception, KeyboardInterrupt):
        print(f"{prefix} Operación no confirmada. Compruebe el estado mediante verify.", file=sys.stderr)
        return 1
    print(
        f"{prefix} {mode} confirmado: documentos={counts.documents} fechas={counts.dates} "
        f"correos={counts.emails} jugadores={counts.players} solicitudes={counts.requests}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
