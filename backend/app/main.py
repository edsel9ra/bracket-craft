import asyncio
import json
import logging
import re
import tomllib
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from http.cookies import SimpleCookie
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

import socketio
from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.routing import iter_route_contexts
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, TimeoutError as PoolTimeoutError

from app.core.access_log import access_log_record
from app.core.redis_client import close_redis_client, get_redis_client
from app.core.config import get_settings
from app.core.csrf import (
    new_csrf_token,
    validate_csrf_token,
    validate_request_origin,
)
from app.core.database import (
    SessionFactory,
    log_database_configuration,
    set_rls_context,
    validate_application_role,
)
from app.core.outbox import OUTBOX_STREAM
from app.core.rate_limit import enforce_identity_rate_limit
from app.core.realtime_authorization import RealtimeAuthorizer
from app.core.realtime_delivery import PrivateDelivery
from app.core.realtime_registry import SocketRegistry
from app.core.security import decode_access_token_claims
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.totp import TotpRequired
from app.modules.account_preferences.router import PREFERENCES_PATH, router as account_preferences_router
from app.modules.crests.errors import CrestError
from app.modules.crests.router import router as crests_router
from app.modules.email_verification.router import router as email_verification_router
from app.modules.identity.errors import GoogleAuthError, google_error_body
from app.modules.identity.password_router import router as password_router
from app.modules.identity.router import router as identity_router
from app.modules.identity.microsoft_router import router as microsoft_router
from app.modules.personal_data.router import router as personal_data_router
from app.modules.totp.router import router as totp_router
from app.modules.totp.service import TotpInvalid
from app.modules.invitations.errors import InvitationConflict, conflict_body
from app.modules.invitations.router import router as invitations_router
from app.modules.matches.errors import (
    AssistPlayerInvalid,
    DoubleYellowInconsistent,
    EntryPositionInvalid,
    FormationNotSupportedForFormat,
    PublishedFormationMustBeUnpublished,
    ResolutionNotEnabled,
    WalkoverConfigInconsistent,
    WalkoverScoreMismatch,
    WalkoverStateNotAllowed,
)
from app.modules.matches.live_router import router as match_live_router
from app.modules.matches.router import router as matches_router
from app.modules.organizations.errors import OrganizationSlugTaken
from app.modules.organizations.router import router as organizations_router
from app.modules.platform.router import router as platform_router
from app.modules.organization_audit.router import router as organization_audit_router
from app.modules.notifications.router import router as notifications_router
from app.modules.observability.http import MetricsHTTPMiddleware
from app.modules.observability.metrics import Metrics
from app.modules.observability.router import metrics_router
from app.modules.webhooks.router import router as webhooks_router
from app.modules.exports.router import router as exports_router
from app.modules.tournament_roles.router import router as tournament_roles_router
from app.modules.public_api.catalog import OPENAPI_PATH as PUBLIC_OPENAPI_PATH
from app.modules.public_api.catalog import missing_routes as missing_public_api_routes
from app.modules.public_api.cors import PublicReadCorsMiddleware
from app.modules.public_api.router import router as public_api_router
from app.modules.rectifications.router import router as rectifications_router
from app.modules.sanction_appeals.router import router as sanction_appeals_router
from app.modules.rectifications.service import RectificationConflict, RectificationSelfApproval
from app.modules.tournaments.roster_status import RosterSizeOutOfRange
from app.modules.stage_advancement.router import router as stage_advancement_router
from app.modules.tournaments.router import router as tournaments_router


PUBLIC_REALTIME_EVENTS = frozenset({"MATCH_CLOSED", "MATCH_UPDATED", "STANDINGS_UPDATED"})
MATCH_LIVE_PUBLIC_UPDATED = "MATCH_LIVE_PUBLIC_UPDATED"
RESYNC = "RESYNC"
SOCKET_REVALIDATION_SECONDS = 30
SOCKET_PUBLIC_RATE_LIMIT = 60
SOCKET_PUBLIC_RATE_WINDOW_SECONDS = 60
RELAY_RETRY_SECONDS = 1
# nginx-style "client closed request": no body, no domain result. A disconnected
# client never receives it, but the connection is closed without running the
# handler or writing anything.
CLIENT_CLOSED_REQUEST = 499
VALIDATION_ERROR_FIELDS = ("type", "loc", "msg")
logger = logging.getLogger(__name__)
settings = get_settings()
metrics = Metrics(enabled=settings.observability_enabled)
PYPROJECT_PATH = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _product_version() -> str:
    """Lee la versión única del producto desde los metadatos del backend.

    Es la única fuente: no se repite como literal ni se toma de
    ``engine_version`` (versión del contrato de reglas, que es otra).
    """

    with PYPROJECT_PATH.open("rb") as pyproject:
        return tomllib.load(pyproject)["project"]["version"]


PRODUCT_VERSION = _product_version()
allowed_origins = [origin.strip() for origin in settings.cors_allowed_origins.split(",") if origin.strip()]
sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins=allowed_origins,
)
connected_socket_sessions = SocketRegistry()


async def _load_role_fingerprint(db, organization_id: UUID, user_id: UUID) -> str | None:
    result = await db.execute(
        text("""
            SELECT md5(
                string_agg(
                    effective_roles.scope
                        || ':' || effective_roles.role_id::TEXT
                        || ':' || COALESCE(effective_roles.code, '')
                        || ':' || effective_roles.permissions::TEXT
                        || ':' || COALESCE(effective_roles.system_permissions::TEXT, '[]'),
                    ',' ORDER BY effective_roles.scope, effective_roles.role_id::TEXT
                )
            )
            FROM (
                SELECT
                    'organization'::TEXT AS scope,
                    r.id AS role_id,
                    rd.code,
                    r.permissions,
                    rd.system_permissions
                FROM public.organization_users ou
                JOIN public.organization_user_roles our
                  ON our.organization_user_id = ou.id
                 AND our.organization_id = ou.organization_id
                JOIN public.roles r
                  ON r.id = our.role_id
                 AND r.organization_id = our.organization_id
                LEFT JOIN public.role_definitions rd
                  ON rd.id = r.role_definition_id
                WHERE ou.organization_id = :organization_id
                  AND ou.user_id = :user_id
                  AND ou.is_active = TRUE

            ) AS effective_roles
        """),
        {"organization_id": str(organization_id), "user_id": str(user_id)},
    )
    return result.scalar_one_or_none()


@sio.event
async def connect(sid, environ, auth):
    try:
        accepted = await _connect_socket(sid, environ, auth)
    except Exception:
        metrics.observe_socket("rejected", len(connected_socket_sessions))
        raise
    metrics.observe_socket("accepted" if accepted else "rejected", len(connected_socket_sessions))
    return accepted


async def _connect_socket(sid, environ, auth):
    if not isinstance(auth, dict):
        return False

    organization_value = auth.get("organization_id")
    if organization_value and not auth.get("tournament_id"):
        try:
            token = auth.get("token")
            if not token:
                cookies = SimpleCookie(environ.get("HTTP_COOKIE", ""))
                token_cookie = cookies.get(settings.auth_cookie_name)
                token = token_cookie.value if token_cookie else None
            claims = decode_access_token_claims(token)
            user_id = UUID(claims["sub"])
            session_id = UUID(claims["jti"])
            organization_id = UUID(str(organization_value))
            jwt_expires_at = datetime.fromtimestamp(claims['exp'], timezone.utc)
        except Exception:
            return False

        async with SessionFactory() as db:
            async with db.begin():
                await set_rls_context(db, organization_id, user_id)
                session = await db.execute(
                    text("""
                        SELECT 1
                        FROM users u
                        JOIN user_sessions s ON s.user_id = u.id
                        WHERE u.id = :user_id
                          AND u.is_active = TRUE
                          AND s.id = :session_id
                          AND s.revoked_at IS NULL
                          AND s.expires_at > CURRENT_TIMESTAMP
                          AND fn_verify_user_org_membership(:organization_id)
                          AND NOT account_org_totp_blocked(:organization_id)
                    """),
                    {"user_id": str(user_id), "session_id": str(session_id), "organization_id": str(organization_id)},
                )
                if session.scalar_one_or_none() is None:
                    return False
                role_fingerprint = await _load_role_fingerprint(db, organization_id, user_id)
                if role_fingerprint is None:
                    return False

        session_metadata = {
            "scope": "organization",
            "user_id": str(user_id),
            "session_id": str(session_id),
            "organization_id": str(organization_id),
            "role_fingerprint": role_fingerprint,
            "generation": str(uuid4()),
            "jwt_expires_at": jwt_expires_at,
        }
        await sio.save_session(sid, session_metadata)
        await sio.enter_room(sid, f"organization:{organization_id}")
        connected_socket_sessions[sid] = session_metadata
        await emit_join_resync(sid)
        return True

    tournament_value = auth.get("tournament_id")
    if not tournament_value:
        return False
    try:
        tournament_id = UUID(str(tournament_value))
    except (TypeError, ValueError):
        return False

    client = environ.get("asgi.scope", {}).get("client")
    client_host = str(client[0]) if client else environ.get("REMOTE_ADDR", "unknown")
    try:
        await enforce_identity_rate_limit(
            client_host, "socket_public", SOCKET_PUBLIC_RATE_LIMIT, SOCKET_PUBLIC_RATE_WINDOW_SECONDS,
        )
    except HTTPException:
        return False

    async with SessionFactory() as db:
        async with db.begin():
            public_tournament = await db.execute(
                text("SELECT 1 FROM v_public_tournaments WHERE id = :tournament_id"),
                {"tournament_id": str(tournament_id)},
            )
            if public_tournament.scalar_one_or_none() is None:
                return False

    session_metadata = {"scope": "public", "tournament_id": str(tournament_id)}
    await sio.save_session(sid, session_metadata)
    await sio.enter_room(sid, f"tournament:{tournament_id}")
    connected_socket_sessions[sid] = session_metadata
    await emit_join_resync(sid)
    return True


@sio.event
async def disconnect(sid):
    if connected_socket_sessions.pop(sid, None) is not None:
        metrics.observe_socket("closed", len(connected_socket_sessions))
    private_delivery.forget(sid)


@dataclass(frozen=True)
class ParsedEvent:
    event_id: str | None
    organization_id: str
    event_type: str
    payload: dict
    envelope: dict | None = None


@dataclass
class RelayState:
    position: str | None = None
    run_id: str | None = None
    started: bool = False


def _stream_id_parts(value: str) -> tuple[int, int]:
    milliseconds, _, sequence = value.partition("-")
    return int(milliseconds), int(sequence or 0)


def stream_id_gt(left: str, right: str) -> bool:
    """Compara ids de stream por ``(ms, seq)``, no como cadenas."""

    return _stream_id_parts(left) > _stream_id_parts(right)


def _delivery_identifier(value) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_envelope(fields) -> ParsedEvent | None:
    """Valida el sobre del stream y resuelve el identificador de entrega.

    Precedencia: ``event_id`` válido, luego ``id`` legado, luego ausente.
    Un sobre malformado devuelve ``None`` y el relay lo omite.
    """

    if not isinstance(fields, dict):
        return None
    try:
        event = json.loads(fields["event"])
    except (KeyError, TypeError, json.JSONDecodeError):
        return None
    if not isinstance(event, dict):
        return None

    event_type = event.get("event_type")
    organization_id = event.get("organization_id")
    payload = event.get("payload")
    if not isinstance(event_type, str) or not event_type:
        return None
    if not isinstance(organization_id, str) or not organization_id:
        return None
    if not isinstance(payload, dict):
        return None

    event_id = _delivery_identifier(event.get("event_id"))
    legacy_id = _delivery_identifier(event.get("id"))
    if event_id is None:
        event_id = legacy_id
        if event_id is None:
            # Compatibilidad: sin identificador el evento se reenvía igual.
            logger.warning(
                "Sobre del outbox sin event_id válido; se reenvía sin identificador"
            )
    elif legacy_id is not None and legacy_id != event_id:
        # La anomalía no incluye el sobre ni el payload.
        logger.warning("Sobre del outbox con event_id e id distintos; se usa event_id")

    return ParsedEvent(
        event_id=event_id,
        organization_id=organization_id,
        event_type=event_type,
        payload=payload,
        envelope=event,
    )


def build_realtime_payload(payload: dict, event_id: str | None) -> dict:
    """Copia el payload de dominio y fija el ``event_id`` del servidor."""

    realtime_payload = {
        key: value for key, value in payload.items() if key != "event_id"
    }
    if event_id is not None:
        realtime_payload["event_id"] = event_id
    return realtime_payload


async def live_public_projection_visible(
    match_id: str, tournament_id: str, organization_id: str
) -> bool:
    """Revalida en la proyección autorizada que el aviso sigue vigente.

    El torneo pudo ocultarse tras encolar; solo se emite si la selección
    interna sigue exponiendo el partido en un torneo público de la
    organización del sobre. Un fallo de consulta se propaga al relay para
    reintento: nunca se emite sin verificar.
    """

    async with SessionFactory() as db:
        async with db.begin():
            visible = await db.execute(
                text(
                    """
                    SELECT 1
                    FROM v_match_live_public_selection s
                    JOIN v_public_tournaments t
                      ON t.id = s.tournament_id
                     AND t.organization_id = :organization_id
                    WHERE s.id = :match_id AND s.tournament_id = :tournament_id
                    """
                ),
                {
                    "match_id": match_id,
                    "tournament_id": tournament_id,
                    "organization_id": organization_id,
                },
            )
            return visible.scalar_one_or_none() is not None


async def emit_live_public_updated(event: ParsedEvent) -> None:
    """Emite ``MATCH_LIVE_PUBLIC_UPDATED`` solo con proyección vigente."""

    payload = event.payload
    if set(payload) != {"match_id", "tournament_id"}:
        return
    match_id = payload["match_id"]
    tournament_id = payload["tournament_id"]
    try:
        identifiers = tuple(
            str(UUID(str(value)))
            for value in (match_id, tournament_id, event.organization_id)
        )
    except ValueError:
        return
    if not await live_public_projection_visible(*identifiers):
        return
    await sio.emit(
        event.event_type,
        build_realtime_payload(payload, event.event_id),
        room=f"tournament:{identifiers[1]}",
    )


async def emit_domain_event(event: ParsedEvent) -> None:
    tournament_id = event.payload.get("tournament_id")
    if event.event_type == MATCH_LIVE_PUBLIC_UPDATED:
        await emit_live_public_updated(event)
    elif tournament_id and event.event_type in PUBLIC_REALTIME_EVENTS and event.payload.get("scope") != "organization":
        await sio.emit(
            event.event_type,
            build_realtime_payload(event.payload, event.event_id),
            room=f"tournament:{tournament_id}",
        )
    await private_delivery.deliver(event.envelope if event.envelope is not None else {
        'event_id': event.event_id, 'organization_id': event.organization_id,
        'event_type': event.event_type, 'payload': event.payload,
    })


def new_resync_event_id() -> str:
    return f"resync:{uuid4()}"


def resync_rooms(sessions: dict[str, dict]) -> list[str]:
    """Deriva y deduplica las salas con sockets conectados y alcance conocido."""

    rooms: list[str] = []
    seen: set[str] = set()
    for metadata in sessions.values():
        if not isinstance(metadata, dict):
            continue
        scope = metadata.get("scope")
        if scope == "public":
            scope_id = metadata.get("tournament_id")
            room = f"tournament:{scope_id}" if scope_id else None
        else:
            room = None
        if room and room not in seen:
            seen.add(room)
            rooms.append(room)
    return rooms


async def emit_gap_resync(reason: str, sessions: dict[str, dict] | None = None) -> None:
    """Emite ``RESYNC`` a cada sala conectada; sin salas no emite nada."""

    current_sessions = connected_socket_sessions if sessions is None else sessions
    rooms = resync_rooms(current_sessions)
    private_sessions = {sid: dict(metadata) for sid, metadata in current_sessions.items()
                        if metadata.get('scope') == 'organization'
                        and metadata.get('generation') and metadata.get('jwt_expires_at')}
    if not rooms and not private_sessions:
        return
    payload = {"event_id": new_resync_event_id(), "reason": reason}
    for room in rooms:
        try:
            await _emit_resync(reason, payload, room=room)
        except Exception:
            logger.exception("No se pudo emitir RESYNC %s en %s", reason, room)
    await private_delivery.control(private_sessions, reason)


async def emit_join_resync(sid: str) -> None:
    """Emite ``RESYNC`` ``JOIN`` solo al socket que acaba de entrar en su sala."""

    if sid not in connected_socket_sessions:
        return
    metadata = connected_socket_sessions[sid]
    if metadata.get('scope') == 'organization':
        await private_delivery.control({sid: dict(metadata)}, 'JOIN')
        return
    payload = {"event_id": new_resync_event_id(), "reason": "JOIN"}
    try:
        await _emit_resync("JOIN", payload, to=sid)
    except Exception:
        logger.exception("No se pudo emitir RESYNC JOIN al socket %s", sid)


async def _emit_resync(reason, payload, **destination):
    try:
        await sio.emit(RESYNC, payload, **destination)
    except Exception:
        metrics.observe_resync(reason, "error")
        raise
    metrics.observe_resync(reason, "emitted")


def parse_run_id(info) -> str | None:
    if isinstance(info, dict):
        run_id = info.get("run_id")
        return run_id if isinstance(run_id, str) and run_id else None
    if isinstance(info, str):
        for line in info.splitlines():
            key, separator, value = line.partition(":")
            if separator and key.strip() == "run_id":
                run_id = value.strip()
                return run_id or None
    return None


async def read_run_id(redis) -> str | None:
    try:
        info = await redis.info("server")
    except Exception:
        logger.warning(
            "INFO server no disponible; se usan solo las comprobaciones de posición"
        )
        return None
    run_id = parse_run_id(info)
    if run_id is None:
        logger.warning(
            "INFO server sin run_id; se usan solo las comprobaciones de posición"
        )
    return run_id


async def resolve_first(redis) -> str | None:
    entries = await redis.xrange(OUTBOX_STREAM, count=1)
    if not entries:
        return None
    return entries[0][0]


async def resolve_tail(redis) -> str | None:
    entries = await redis.xrevrange(OUTBOX_STREAM, count=1)
    if not entries:
        return None
    return entries[0][0]


async def relay_cycle(
    redis,
    state: RelayState,
    emit,
    emit_resync=None,
    current_run_id: str | None = None,
) -> RelayState:
    """Una iteración del relay: comprueba continuidad y lee entradas.

    El arranque de un proceso nuevo fija la posición en el último id y no
    reemite el histórico ni emite ``RESYNC`` por el mero arranque. En los
    ciclos posteriores y tras reconectar detecta recorte, reinicio de datos de
    Redis y una posición inalcanzable; en ese caso emite ``RESYNC`` y salta al
    final sin reemitir el backlog retenido.
    """

    if not state.started:
        state.run_id = current_run_id
        state.position = await resolve_tail(redis)
        state.started = True
    else:
        if current_run_id is None:
            # ``INFO server`` no disponible: solo comprobaciones de posición.
            pass
        elif state.run_id is None:
            state.run_id = current_run_id
        elif current_run_id != state.run_id:
            state.run_id = current_run_id
            state.position = await resolve_tail(redis)
            if emit_resync is not None:
                await emit_resync("REDIS_RESET")
            return state

        first = await resolve_first(redis)
        last = await resolve_tail(redis)
        if state.position is not None:
            reason = None
            if first is None:
                # Redis perdió los datos: había una posición y ya no hay stream.
                reason = "REDIS_RESET"
            elif stream_id_gt(first, state.position):
                # El recorte eliminó entradas que el relay aún no había leído.
                reason = "STREAM_TRIMMED"
            elif last is None or stream_id_gt(state.position, last):
                reason = "REDIS_RESET"
            if reason is not None:
                state.position = last
                if emit_resync is not None:
                    await emit_resync(reason)
                return state

    messages = await redis.xread(
        {OUTBOX_STREAM: state.position or "0-0"},
        count=100,
        block=1000,
    )
    if not messages:
        return state

    for _, entries in messages:
        for entry_id, fields in entries:
            if state.position is not None and not stream_id_gt(entry_id, state.position):
                continue
            event = parse_envelope(fields)
            if event is not None:
                await emit(event)
            # Avance por entrada: si ``emit`` falla, la relectura repite como
            # máximo esta última entrada.
            state.position = entry_id
    return state


async def relay_loop(redis_factory=Redis.from_url, stop: asyncio.Event | None = None) -> None:
    # Cada réplica de la API lee el stream para sus propios clientes.
    state = RelayState()
    if connected_socket_sessions:
        # Reinicio de la tarea con clientes ya conectados: cubre la ventana
        # en la que el relay no estuvo leyendo.
        await emit_gap_resync("RELAY_START", connected_socket_sessions)
    while stop is None or not stop.is_set():
        redis = None
        try:
            redis = redis_factory(settings.redis_url, decode_responses=True)
            current_run_id = await read_run_id(redis)
            while stop is None or not stop.is_set():
                await relay_cycle(
                    redis,
                    state,
                    emit_domain_event,
                    emit_gap_resync,
                    current_run_id,
                )
                metrics.observe_relay_cycle("ok")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            metrics.observe_relay_cycle("read_error" if isinstance(exc, RedisError) else "other_error")
            if stop is not None and stop.is_set():
                break
            await asyncio.sleep(RELAY_RETRY_SECONDS)
        finally:
            if redis is not None:
                await redis.aclose()


async def revalidate_socket_contexts(sessions):
    validations = {}
    items = list(sessions.items())
    for start in range(0, len(items), 256):
        batch = items[start:start + 256]
        async with SessionFactory() as db:
            async with db.begin():
                result = await db.execute(
                    text("SELECT sid, is_valid FROM public.revalidate_socket_sessions(CAST(:sockets AS JSONB))"),
                    {"sockets": json.dumps([dict(metadata, sid=sid) for sid, metadata in batch],
                                           default=lambda value: value.isoformat())},
                )
                for row in result.mappings().all():
                    sid, valid = row['sid'], row['is_valid']
                    if sid not in dict(batch):
                        continue
                    if sid not in validations:
                        validations[sid] = valid
                    elif validations[sid] is not valid:
                        validations[sid] = None
    return validations


async def revalidate_socket_sessions_cycle():
    sessions = dict(connected_socket_sessions)
    if not sessions:
        return
    suspended = {sid for sid, state in private_delivery.states.items()
                 if sid in sessions and sessions[sid].get('generation') == state.generation}
    sessions = {sid: dict(metadata) for sid, metadata in sessions.items() if sid not in suspended}
    try:
        validations = await revalidate_socket_contexts(sessions)
    except Exception:
        # A transient database outage must not disconnect every client.
        logger.warning("No se pudo revalidar %s sockets", len(sessions))
        return
    for sid, valid in validations.items():
        if valid is False and connected_socket_sessions.get(sid) == sessions.get(sid):
            try:
                await sio.disconnect(sid)
            except Exception:
                logger.warning("No se pudo desconectar un socket invalidado")
                continue
    await private_delivery.recover()


async def _emit_private(event, payload, *, to):
    if event == RESYNC:
        await _emit_resync(payload["reason"], payload, to=to)
    else:
        await sio.emit(event, payload, to=to)


async def _disconnect_private(sid):
    await sio.disconnect(sid)


private_delivery = PrivateDelivery(
    lambda: connected_socket_sessions,
    RealtimeAuthorizer(lambda: SessionFactory(), lambda: datetime.now(timezone.utc)),
    revalidate_socket_contexts, _emit_private, _disconnect_private, lambda: datetime.now(timezone.utc),
)


async def _revalidate_socket_sessions():
    while True:
        await asyncio.sleep(SOCKET_REVALIDATION_SECONDS)
        await revalidate_socket_sessions_cycle()


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    settings.validate_totp_api_key()
    log_database_configuration()
    if settings.app_env.lower().strip() not in {"development", "dev", "local"}:
        await validate_application_role()
    relay_task = asyncio.create_task(relay_loop())
    revalidation_task = asyncio.create_task(_revalidate_socket_sessions())
    try:
        yield
    finally:
        relay_task.cancel()
        revalidation_task.cancel()
        try:
            await relay_task
        except asyncio.CancelledError:
            pass
        try:
            await revalidation_task
        except asyncio.CancelledError:
            pass
        await close_redis_client()


api = FastAPI(title="Bracket Craft API", version=PRODUCT_VERSION, lifespan=lifespan)


async def _request_validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Reject invalid payloads without echoing the rejected input.

    FastAPI's default 422 includes ``input`` and ``ctx``; both can carry the
    date of birth or the national document. Only ``type``, ``loc`` and ``msg``
    are kept so clients can still map the error to a field.
    """

    errors = [
        {field: error[field] for field in VALIDATION_ERROR_FIELDS if field in error}
        for error in exc.errors()
    ]
    headers = (
        {"Cache-Control": "no-store"}
        if _request.url.path.startswith("/api/v1/auth/")
        else None
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": errors},
        headers=headers,
    )


def _dbapi_sqlstate(exc: DBAPIError) -> str:
    code = getattr(exc.orig, "sqlstate", None) or getattr(exc.orig, "pgcode", None)
    return str(code) if code else "desconocido"


async def _dbapi_exception_handler(_request: Request, exc: DBAPIError) -> JSONResponse:
    """Answer an unhandled database error without leaking the failing row.

    Only the SQLSTATE is logged. Neither ``str(exc)`` (which contains the SQL
    statement and parameters) nor the driver message (which may contain the
    failing row) is written to logs or to the response.

    The published-structure trigger raises the stable, user-class SQLSTATE
    ``ZZ409``. It is mapped to 409 by that code only; other database errors
    keep the generic 500 response.
    """

    sqlstate = _dbapi_sqlstate(exc)
    if sqlstate == "BC409":
        return JSONResponse(status_code=409, content={
            "detail": "El partido tiene un procedimiento de impacto competitivo abierto",
            "code": "COMPETITIVE_IMPACT_OPEN"})
    if sqlstate == "ZZ409":
        logger.warning("Conflicto de estructura publicada (SQLSTATE ZZ409)")
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "La versión publicada es inmutable"},
        )

    logger.error("Error de base de datos no controlado (SQLSTATE %s)", sqlstate)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Error interno del servidor"},
    )


async def _pool_timeout_exception_handler(
    _request: Request, exc: PoolTimeoutError
) -> JSONResponse:
    """Answer pool exhaustion as a transient capacity error.

    One stable warning is emitted per failed request; the exception message can
    contain the pool size or the SQL, so it is never logged or returned.
    """

    del exc
    logger.warning("Pool de conexiones agotado")
    metrics.observe_pool_timeout()
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Servicio temporalmente no disponible"},
    )


async def _invitation_conflict_exception_handler(
    _request: Request, exc: InvitationConflict
) -> JSONResponse:
    """Answer an invitation 409 with the stable ``code`` next to ``detail``.

    The handler is registered once for the ``InvitationConflict`` subclass;
    every route keeps raising the domain exception. ``detail`` stays a string
    so existing clients and ``errorMessage`` keep working, and ``code`` is the
    additive identifier the frontend translates.
    """

    return JSONResponse(status_code=exc.status_code, content=conflict_body(exc))


async def _coded_exception_handler(
    _request: Request, exc: HTTPException
) -> JSONResponse:
    """Answer a coded domain error with the stable ``code`` next to ``detail``.

    One handler serves every coded error —a resolution the stage does not
    enable, an invalid assist, an inconsistent double yellow, a walkover state,
    score or configuration conflict, a roster size out of range, a taken
    organization slug and the crest catalog—: ``detail`` stays
    a string so clients that ignore ``code`` keep working, ``code`` is the
    additive identifier the frontend translates and any header the exception
    carries (``Retry-After``) is preserved. The response is never cached
    (``Cache-Control: no-store``).
    """

    headers = dict(exc.headers or {})
    headers.setdefault("Cache-Control", "no-store")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc.detail), "code": exc.code},
        headers=headers,
    )


async def _google_auth_exception_handler(
    _request: Request, exc: GoogleAuthError
) -> JSONResponse:
    """Answer any Google identity error with its stable additive ``code``.

    The handler respects the exception's HTTP status (503, 409, 429…), keeps
    ``detail`` as a string and forwards the headers the raiser set (for example
    ``Retry-After``). No message carries account, provider or token data.
    """

    headers = dict(exc.headers or {})
    headers.setdefault("Cache-Control", "no-store")
    return JSONResponse(
        status_code=exc.status_code,
        content=google_error_body(exc),
        headers=headers,
    )


async def _identity_http_exception_handler(
    request: Request, exc: HTTPException
) -> JSONResponse:
    """Default ``HTTPException`` response, without caching on identity routes.

    ``GET /auth/session`` (and any other 401/403/404 under ``/auth/``) keeps the
    exact body and headers of the standard handler and only adds
    ``Cache-Control: no-store`` where the identity data must not be stored.
    """

    headers = dict(exc.headers or {})
    if request.url.path.startswith("/api/v1/auth/"):
        headers.setdefault("Cache-Control", "no-store")
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=headers or None,
    )


api.add_exception_handler(RequestValidationError, _request_validation_exception_handler)
api.add_exception_handler(InvitationConflict, _invitation_conflict_exception_handler)
api.add_exception_handler(ResolutionNotEnabled, _coded_exception_handler)
api.add_exception_handler(AssistPlayerInvalid, _coded_exception_handler)
api.add_exception_handler(DoubleYellowInconsistent, _coded_exception_handler)
api.add_exception_handler(EntryPositionInvalid, _coded_exception_handler)
api.add_exception_handler(WalkoverStateNotAllowed, _coded_exception_handler)
api.add_exception_handler(WalkoverScoreMismatch, _coded_exception_handler)
api.add_exception_handler(WalkoverConfigInconsistent, _coded_exception_handler)
api.add_exception_handler(FormationNotSupportedForFormat, _coded_exception_handler)
api.add_exception_handler(PublishedFormationMustBeUnpublished, _coded_exception_handler)
api.add_exception_handler(RosterSizeOutOfRange, _coded_exception_handler)
api.add_exception_handler(OrganizationSlugTaken, _coded_exception_handler)
api.add_exception_handler(TotpInvalid, _coded_exception_handler)
api.add_exception_handler(TotpRequired, _coded_exception_handler)
api.add_exception_handler(CrestError, _coded_exception_handler)
api.add_exception_handler(RectificationConflict, _coded_exception_handler)
api.add_exception_handler(RectificationSelfApproval, _coded_exception_handler)
api.add_exception_handler(GoogleAuthError, _google_auth_exception_handler)
api.add_exception_handler(HTTPException, _identity_http_exception_handler)
api.add_exception_handler(DBAPIError, _dbapi_exception_handler)
api.add_exception_handler(PoolTimeoutError, _pool_timeout_exception_handler)


class BodyBufferResult(Enum):
    """Resultado de leer el cuerpo completo antes de ejecutar el manejador."""

    COMPLETE = "complete"
    TOO_LARGE = "too_large"
    DISCONNECTED = "disconnected"


async def _buffer_request_body(request: Request, max_bytes: int) -> BodyBufferResult:
    """Lee todo el cuerpo y lo deja disponible para el manejador.

    Un cuerpo incompleto por desconexión del cliente no se procesa como
    completo: se devuelve ``DISCONNECTED`` y no se instala un cuerpo parcial.
    """

    body = bytearray()
    while True:
        message = await request.receive()
        message_type = message.get("type")
        if message_type == "http.disconnect":
            return BodyBufferResult.DISCONNECTED
        if message_type != "http.request":
            continue
        body.extend(message.get("body", b""))
        if len(body) > max_bytes:
            return BodyBufferResult.TOO_LARGE
        if not message.get("more_body", False):
            break
    buffered_body = bytes(body)
    # BaseHTTPMiddleware creates a second Request object downstream, so replay
    # the buffered ASGI message instead of relying only on Request._body.
    request._body = buffered_body
    body_sent = False

    async def replay_body():
        nonlocal body_sent
        if body_sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        body_sent = True
        return {"type": "http.request", "body": buffered_body, "more_body": False}

    request._receive = replay_body
    return BodyBufferResult.COMPLETE


# Spec 043 RNF-004: las rutas públicas de compartir no emiten cookies en ninguna
# respuesta (tampoco 404/422); un proxy compartido no debe guardar el token.
# Spec 051: el documento OpenAPI público tampoco.
COOKIELESS_PUBLIC_PATHS = re.compile(
    r"^/api/v1/tournaments/public/"
    r"(?:share-image|[^/]+/share-image|[^/]+/matches/[^/]+(?:/share-image)?)/?$"
)


@api.middleware("http")
async def csrf_and_request_size_middleware(request: Request, call_next):
    current_settings = get_settings()
    raw_content_length = request.headers.get("content-length")
    if raw_content_length is not None:
        try:
            content_length = int(raw_content_length)
        except ValueError:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={"detail": "Content-Length inválido"},
            )
        if content_length < 0 or content_length > current_settings.max_request_body_bytes:
            return JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content={"detail": "La solicitud supera el tamaño máximo permitido"},
            )
    body_result = await _buffer_request_body(request, current_settings.max_request_body_bytes)
    if body_result is BodyBufferResult.TOO_LARGE:
        return JSONResponse(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            content={"detail": "La solicitud supera el tamaño máximo permitido"},
        )
    if body_result is BodyBufferResult.DISCONNECTED:
        # El cliente abortó a mitad del cuerpo: no se ejecuta el manejador, no
        # se escribe nada y la respuesta de cierre no es un resultado de dominio.
        return Response(status_code=CLIENT_CLOSED_REQUEST)

    try:
        has_auth_credentials = bool(
            request.headers.get("authorization")
            or request.cookies.get(current_settings.auth_cookie_name)
        )
        is_identity_endpoint = request.url.path.startswith("/api/v1/auth/")
        # El origen se valida en toda escritura; el token doble solo cuando la
        # petición lleva credenciales o va a una ruta de identidad.
        validate_request_origin(request, frozenset(allowed_origins))
        if has_auth_credentials or is_identity_endpoint:
            validate_csrf_token(request, current_settings.csrf_cookie_name)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    response = await call_next(request)
    if (
        request.method.upper() != "OPTIONS"
        and not COOKIELESS_PUBLIC_PATHS.match(request.url.path)
        and request.url.path != PUBLIC_OPENAPI_PATH
        and not request.cookies.get(current_settings.csrf_cookie_name)
    ):
        response.set_cookie(
            key=current_settings.csrf_cookie_name,
            value=getattr(request.state, "csrf_token", None) or new_csrf_token(),
            max_age=current_settings.csrf_token_ttl_seconds,
            httponly=False,
            secure=current_settings.cookie_secure,
            samesite=current_settings.auth_cookie_samesite,
            path="/",
        )
    return response


@api.middleware("http")
async def private_account_no_store(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/auth/totp/") or request.url.path.rstrip("/") == f"/api/v1{PREFERENCES_PATH}":
        response.headers["Cache-Control"] = "no-store"
    return response


api.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Organization-ID", "X-CSRF-Token"],
    expose_headers=["Retry-After"],
)
api.add_middleware(PublicReadCorsMiddleware, site_origins=allowed_origins)


@api.middleware("http")
async def access_log_middleware(request: Request, call_next):
    """Una línea saneada por petición (RNF-5, D-11).

    Se registra **después** del middleware de CSRF y tamaño, de modo que queda
    por fuera y también cubre sus rechazos (403/413/400). No altera la respuesta
    ni las excepciones: si el handler falla, registra 500 y relanza.
    """

    try:
        response = await call_next(request)
    except Exception:
        logger.info(access_log_record(request.method, request.url.path, 500))
        raise
    logger.info(
        access_log_record(request.method, request.url.path, response.status_code)
    )
    return response


@api.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@api.get("/health/ready")
@api.get("/ready")
async def readiness() -> dict[str, object]:
    checks: dict[str, str] = {}
    started = monotonic()
    result = "ok"
    try:
        async with SessionFactory() as db:
            await db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except PoolTimeoutError:
        checks["database"] = "error"
        result = "pool_timeout"
        metrics.observe_pool_timeout()
    except Exception:
        checks["database"] = "error"
        result = "error"
    metrics.observe_dependency("postgresql", result, monotonic() - started)

    redis = get_redis_client()
    started = monotonic()
    try:
        await redis.ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"
    metrics.observe_dependency("redis", checks["redis"], monotonic() - started)

    if any(value != "ok" for value in checks.values()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "checks": checks},
        )
    return {"status": "ready", "checks": checks}


api.include_router(identity_router, prefix="/api/v1")
api.include_router(microsoft_router, prefix="/api/v1")
api.include_router(password_router, prefix="/api/v1")
api.include_router(email_verification_router, prefix="/api/v1")
api.include_router(totp_router, prefix="/api/v1")
api.include_router(personal_data_router, prefix="/api/v1")
api.include_router(account_preferences_router, prefix="/api/v1")
api.include_router(invitations_router, prefix="/api/v1")
api.include_router(organizations_router, prefix="/api/v1")
api.include_router(platform_router, prefix="/api/v1")
api.include_router(tournaments_router, prefix="/api/v1")
api.include_router(stage_advancement_router, prefix="/api/v1")
api.include_router(matches_router, prefix="/api/v1")
api.include_router(match_live_router, prefix="/api/v1")
api.include_router(rectifications_router, prefix="/api/v1")
api.include_router(sanction_appeals_router, prefix="/api/v1")
api.include_router(crests_router, prefix="/api/v1")
api.include_router(organization_audit_router, prefix="/api/v1")
api.include_router(notifications_router, prefix="/api/v1")
api.include_router(metrics_router(lambda: metrics, lambda: settings.observability_token_file))
api.include_router(webhooks_router, prefix="/api/v1")
api.include_router(exports_router, prefix="/api/v1")
api.include_router(tournament_roles_router, prefix="/api/v1")
api.include_router(public_api_router, prefix="/api/v1")
if missing_public_api_routes(api.routes):
    raise RuntimeError("Faltan rutas del catálogo público v1 (spec 051)")

sio_app = socketio.ASGIApp(sio, other_asgi_app=api)
app = SecurityHeadersMiddleware(sio_app, app_env=settings.app_env)
app = MetricsHTTPMiddleware(
    app, lambda: metrics,
    templates={id(context.original_route): context.path_format for context in iter_route_contexts(api.routes)},
)
