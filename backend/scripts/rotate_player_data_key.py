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
        raise NotImplementedError
    finally:
        await connection.close(timeout=10)


def _read_key(name: str) -> str:
    key = Path(os.environ[name]).read_bytes().decode("utf-8")
    if len(key.strip()) < 32 or "\x00" in key or key == DEVELOPMENT_PLAYER_DATA_KEY:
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
        keys = (_read_key("PLAYER_DATA_CURRENT_KEY_FILE"), new_key) if mode == "rotate" else (new_key,)
        if mode == "rotate" and keys[0] == new_key:
            raise ValueError
    except (KeyError, OSError, ValueError):
        print(f"{prefix} Configuración administrativa o archivos de clave inválidos.", file=sys.stderr)
        return 2
    try:
        counts = asyncio.run(run(admin_url, mode, keys))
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
