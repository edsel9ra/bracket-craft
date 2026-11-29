# Plan — Spec 054: Segundo factor TOTP (F18)

Estado: aprobado el 2026-11-29 («Apruebo el plan y las tareas, empieza por T1»). Fuente: [spec 054 aprobada](spec.md), incluidas DA-1–DA-4.

## 1. Alcance y bloques

- **A — Backend y migración:** custodia del factor, primera y segunda pruebas, recuperación, revocación y exigencia por rol en HTTP y tiempo real.
- **B — Frontend, E2E y documentación:** ingreso con segundo paso, configuración y recuperación, regresiones de navegador y despliegue. No activar la política en un entorno con usuarios hasta poder desplegar A y B juntos.

No altera el contrato de la 039 ni de la 053, la vinculación de la 013, las membresías, los permisos, el contenido público ni la auditoría organizacional. No crea eventos de outbox, envío por correo, ni un nuevo evento Socket.IO.

## 2. Archivos y responsabilidades

### Base de datos — migración `072_account_totp.sql`

- Una fila de factor activo por usuario: secreto cifrado `BYTEA` y último intervalo TOTP aceptado. Una configuración pendiente por usuario: secreto nuevo cifrado, caducidad y vínculo al intento/sesión de origen. Una tabla de verificaciones pendientes: digest único del token, usuario, propósito, prueba de origen, vencimiento y sesión de origen cuando corresponda. Un conjunto activo de verificadores de recuperación por usuario: digest único por titular y consumo indivisible. FK e índices por usuario y vencimiento.
- Generación de autenticación del factor por cuenta, independiente de que exista un factor activo; generación de contraseña por cuenta incrementada por `complete_password_reset` y `change_account_password` de 062. La 072 redefine esas funciones conservando sus demás efectos y sus permisos. Un intento de origen local queda ligado a la generación de contraseña; uno de origen Google a la identidad vinculada vigente. Todos se ligan a la generación del factor. No persistir contraseña, su hash dentro del intento, ni tokens o claims del proveedor.
- RLS en tablas privadas de cuenta, sin permisos directos para `bracket_app` ni `PUBLIC`; no pertenecen a un tenant. Operaciones SQL estrechas, con `search_path` fijo y permisos explícitos como en 062/071, que validan titular y contexto, o resuelven exclusivamente un intento por su digest. Las comprobaciones de acceso devuelven solo la decisión, no el material del factor. `set_rls_context(db, None, user_id)` para la cuenta y contexto completo antes de consultas de tenant. Los nuevos datos no entran en vistas públicas.
- `account_security_events` incorpora tipos cerrados de activación, desactivación, sustitución, recuperación y uso de código. Solo identificador, fecha y tipo; no se integra con `administrative_audit_logs` ni `platform_audit_logs`. Los eventos de éxito se escriben en la transacción del hecho.
- Caducidad aplicada en cada lectura/escritura, no dependiente del mantenimiento; purga acotada por lote en el bucle existente de `backend/app/workers/retention.py` (`purge_account_recovery_once`), sin entregar ninguna clave TOTP al worker. Los datos de auditoría conservan la política de la 039.

### Backend

| Punto real | Cambio previsto |
|---|---|
| `backend/app/modules/totp/{router,schemas,service,policy}.py` (nuevos); `backend/app/main.py` | Router bajo `/api/v1/auth/totp`, modelos cerrados, comprobación transaccional y lógica pura, respectivamente. Reutilizar CSRF, CORS con `Retry-After`, `no-store` y validación saneada; probar inventario de esquemas y OpenAPI de los contratos tocados, sin cambiar el de lectura pública de la 051. |
| `modules/identity/router.py:login`, `core/security.py:create_user_session/set_auth_cookie` | Conservar Argon2 ficticio, límite y 401; tras la prueba válida bloquear cuenta, revalidar hash y estado y decidir sesión o reto. Para el segundo paso reutilizar la sesión normal solo tras confirmar la transacción. Revisar los otros dos emisores, `register` y `invitations/router.py:accept_invitation`: conservar alta inicial, comprobar que no emiten sesión para una cuenta existente con factor por esa vía. |
| `modules/identity/router.py:google_start/google_callback`, `google_state.py`, `google_accounts.py:resolve_login/_resolve_login_once/link_identity` | Separar la resolución de identidad y decisión sesión/reto dentro de la transacción de `_resolve_login_once`, conservando su segundo pase por unicidad, la prueba F20 y el destino validado de la 013. La rama explícita de vinculación queda intacta. La revocación de la sesión presentada de un login Google se difiere al éxito real si hay reto; ligar esa sesión al intento, sin retener un JWT. Nueva rama de reverificación distinta de iniciar sesión y de vincular: consume estado OAuth y exige la misma identidad ya vinculada a la sesión que la inició; no crea cuentas, vínculos ni sesiones, ni registra una prueba de correo por esa operación. |
| `modules/identity/password_router.py:reset_password/change_password`, SQL de 062, `core/security.py:get_current_user_id/get_session_id` | Mantener reset 204 sin login, revocación total en reset y conservación de la actual en change. TOTP permanece activo. Las operaciones de factor revalidan en transacción la sesión, el estado de cuenta y la primera prueba antes de usarla. |
| `core/tenancy.py:get_auth_context`, `core/permissions.py:require_permission`, `core/platform.py:get_platform_context/require_platform_write` | Exigir factor activo para owner/administrator en la organización de destino (códigos de `role_definitions`) y para `platform_admin/platform_support` en plataforma; sin alterar la distinción lectura/escritura. Comprobar roles vigentes, no JWT/Pinia. Revisar rutas de cuenta, selección de organización y rutas cuyo contexto no pasa por esas dependencias; mantener listados personales, configuración y las demás organizaciones donde no ejerce esos roles. La prohibición de desactivar sí comprueba todos los roles activos del titular. |
| `main.py:connect/revalidate_socket_contexts/revalidate_socket_sessions_cycle`, SQL `revalidate_socket_sessions` (032), `core/realtime_authorization.py` y `core/realtime_delivery.py` | Comprobar política por organización al conectar y revalidar en privado, manteniendo sesión revocada/membresía/fingerprint. Revisar además la autorización fresca por destinatario antes de emitir, sin confiar solo en que venza el ciclo; preservar contrato y eventos públicos. Una denegación comprobada es un resultado inválido explícito, no una excepción SQL que haga desaparecer la fila de la revalidación. |
| `core/rate_limit.py:enforce_rate_limit/enforce_identity_rate_limit`, `core/redis_client.py` | Reutilizar ventana Redis atómica, claves IP y cuenta, 429 con demora y 503 si Redis falla. Resolver titular mediante sesión o digest del intento; nunca aceptar un identificador de cuenta del cuerpo. Aplicar cuota por IP si no se resuelve una cuenta, y ambas cuotas si se resuelve, sin contar dos veces la IP. |

### Frontend y documentación

- `frontend/app/pages/login.vue`, `stores/auth.ts:login/adoptSession/restoreSession` y `pages/auth/callback.vue`: distinguir 200 de 202, no guardar sesión ni cargar organizaciones para un reto, conservar destinos seguros incluida invitación y completar la navegación solo con sesión válida. Nueva página `/auth/totp` sin guard de sesión: verificar código, iniciar reemplazo por pérdida o cancelar; no usar un query para identificar el intento. Mantener las rutas 013 existentes cuando no hay reto.
- `pages/account/totp.vue` con `middleware/session.ts` (no requiere organización), componentes UI con imports explícitos, `useConfirm` para desactivar/regenerar, mensajes y foco en ES/EN (`useI18n.ts`), tokens de diseño, entrada manual siempre disponible. `useTotp` (nuevo) usa `useApi.ts` para todo HTTP, sin persistir secretos en SSR, Pinia, almacenamiento del navegador, URL o telemetría; solicitudes y respuestas sensibles solo al interactuar en cliente. Tras revocación, limpiar estado local sin borrar la pantalla efímera que muestra los diez códigos antes de volver a entrar.
- `middleware/auth.ts` y `middleware/platform.ts`: enviar el 403 específico a configuración sin hacer logout ni generar bucles; los otros 403 mantienen su destino. Mostrar el acceso a configuración también para una cuenta sin organización. La UI no decide la autorización.
- Al implementar: README, manual, AGENTS, informe F18 y MEMORY describen el flujo, la recuperación, el secreto de despliegue y pruebas realizadas.

## 3. Funciones puras y algoritmo

- `policy.py`: calcular vencimientos, seleccionar intervalos TOTP candidatos y decidir si un intervalo es posterior al último consumido. Recibe `now` (UTC) del límite de servicio, sin reloj interno; generar aleatoriedad fuera de las funciones de decisión. Mantener la verificación de roles basada en registros vigentes.
- Orden consistente: bloquear fila de `users` antes de filas de intento/factor/código, siguiendo el orden de la 039. Resolver el digest sin lock para conocer titular y aplicar Redis antes de la transacción de escritura; releer el intento tras el lock. Login local verifica Argon2 antes de tomar el lock y compara el hash de nuevo. No mantener el lock durante OAuth/Redis. Un fallo no consume un intento o código ni crea sesión; una cuota sí cuenta el intento fallido.

```text
primer paso:
  exigir credencial válida y cuenta activa; bloquear y revalidar
  si no hay factor: emitir sesión normal (guardas por rol en cada acceso)
  si hay factor: guardar digest del intento y generaciones; no emitir sesión

segundo paso:
  aplicar cuotas; bloquear cuenta; volver a leer intento y factor
  exigir vigencia, propósito, titular, origen y generaciones actuales
  verificar TOTP y reservar intervalo posterior al último, o consumir código
  consumir intento y, según operación, crear sesión o autorizar configuración
  insertar auditoría aplicable; confirmar antes de escribir cookies

confirmación de configuración:
  validar propósito, vigencia, origen, generación y código del secreto nuevo
  promover un solo factor y marcar su intervalo de confirmación como usado
  invalidar pendientes y conjunto anterior; emitir diez códigos nuevos
  cambiar generación, revocar todas las sesiones, auditar y confirmar
```

Desactivar invalida intentos y códigos, cambia la generación y revoca todas las sesiones; recalcula obligatoriedad antes de escribir. Regenerar invalida solo el conjunto anterior y exige primera credencial y factor vigente; no revoca sesiones. En pérdida, consumir el código e iniciar el reemplazo en la misma transacción **sin iniciar sesión ni pedir un segundo código**. Si la confirmación falla, se abandona o caduca, el factor anterior sigue vigente; el código ya consumido no se repone. Al comparar varios intervalos válidos seleccionar el mayor y bloquear cualquiera igual o anterior al último aceptado.

## 4. Interfaz propuesta

Las rutas nuevas de API comparten `/api/v1/auth/totp`. `proof` es una unión estricta TOTP/código de recuperación; `first` es contraseña actual o una reverificación Google consumible del propósito de cuenta, nunca una credencial externa en el cuerpo. Una configuración solo devuelve material al iniciarse; el estado solo devuelve indicadores.

| Operación | Respuesta y prerrequisito |
|---|---|
| `POST /api/v1/auth/login` | 200 y `TokenResponse` intacto si no hay factor; 202 `{next:"totp"}` y cookie de intento si hay factor, sin sesión nueva; 401 genérico intacto. |
| Callback de Google (013) | 302 al puente existente si no hay factor; 302 fijo a `/auth/totp` con cookie de intento si lo hay. Destino validado guardado en servidor; no incluir reto, código, sujeto o token en la URL. En reverificación 302 fijo a `/account/totp`, sin emitir sesión. |
| `GET /status` | 200 `{active, required, setup_pending, google_reauth_ready}`; requiere sesión propia. Los indicadores de pendiente y reverificación se refieren a esa sesión. |
| `GET /challenge` | 200 `{step:"verify"\|"setup"}` para un intento vigente; no devuelve cuenta, destino ni material. |
| `POST /challenge/verify` | Cuerpo `{proof}`; 200 con campos de sesión habituales y destino seguro (o nulo para login local), cookie normal y borrado del intento. |
| `POST /challenge/cancel`, `POST /setup/cancel` | 204 sin material; invalida intento o configuración del origen presentado y borra su cookie cuando corresponda. |
| `POST /reauth/google/start` | 200 con URL del proveedor por el mecanismo 013, ligado a la sesión y a la cuenta; callback existente distingue el propósito y deja la prueba de reverificación de un solo uso. |
| `POST /setup`, `POST /replacement`, `POST /challenge/replacement` | 201 `{manual_key,qr_image}`. Respectivamente: sesión + `{first}`; sesión + `{first,proof}`; o intento de login vigente + `{recovery_code}` (sin sesión). |
| `POST /setup/confirm` | `{code}` y configuración ligada a sesión o intento de reemplazo; 200 `{recovery_codes}`, sin nueva sesión, borra cookies de operación y de sesión revocada, si la hay. |
| `POST /recovery-codes/regenerate`, `POST /disable` | Sesión + `{first,proof}`: 200 `{recovery_codes}` o 204 respectivamente. Desactivar con rol obligatorio devuelve 403 `TOTP_REQUIRED`, mismo código que deniega acceso de un rol protegido sin factor activo. |

Intento/código inválido, usado, expirado o ajeno: 401 genérico `TOTP_INVALID`, sin distingos; 422 saneado para estructura JSON inválida, no para un código bien transportado pero inválido. Segundo factor: 429 + `Retry-After`, 503 genérico sin emitir sesión si no se puede comprobar. Todas las mutaciones requieren CSRF (el callback OAuth conserva su estado de un solo uso); respuestas del namespace y páginas sensibles sin caché. Reemplazar el intento por el siguiente paso no da una cookie aceptable como bearer ni sesión. Si se realiza un flujo de reemplazo sin sesión y se recarga tras perder la presentación efímera del QR/clave, puede cancelarse y reiniciarse; no se vuelve a mostrar el material desde una lectura.

## 5. Decisiones justificadas

| Decisión del plan | Alternativa descartada y motivo |
|---|---|
| Rutas y contratos de §4; 202 distinto del 200 de login | No devolver un falso `TokenResponse` ni tratar el segundo paso como sesión limitada. |
| Tokens opacos aleatorios de 256 bits; cookie distinta HttpOnly, Secure fuera de dev, SameSite como cookie de sesión y path del namespace, digest SHA-256 en PostgreSQL | No JWT, query ni Redis como estado autoritativo: el consumo, la revocación y la sesión se confirman en una sola base. El callback redirige sin leer el token desde frontend. |
| Intento inicial de login y reverificación: 5 min; configuración: 10 min; una pendiente por cuenta, originada por sesión o intento | No dejar grants reutilizables o indefinidos ni reanudar mostrando el secreto en GET. |
| Pérdida de dispositivo (decisión del usuario, 2026-11-29): el intento de reemplazo, su cookie y la configuración pendiente caducan a los 10 min del consumo del código de recuperación | Ese intento solo permite confirmar o cancelar la configuración; nunca permite iniciar sesión. |
| Google reverifica con un flujo redirigido nuevo para la misma identidad vinculada; la cuenta solo-Google no obtiene contraseña | No aceptar cookie de Bracket Craft ni el mismo callback anterior como primera prueba. La autenticación ante Google sigue bajo el proveedor; no se promete que vuelva a pedir su contraseña. |
| TOTP interoperable de 6 dígitos, SHA-1 según RFC 6238, 30 s, ±1 intervalo, secreto Base32 de 160 bits, anti-replay monotónico por factor | No ventanas amplias ni reaceptación en un intervalo desplazado; validar reloj operativo antes del despliegue. |
| Códigos de recuperación de 128 bits aleatorios, base32 y agrupación para entrada manual; SHA-256 del valor canónico | No códigos cortos ni cifrado reversible. Normalizar mayúsculas/separadores de presentación sin alterar la entropía. |
| Cinco comprobaciones de segundo factor por 60 s por IP y por cuenta, cubo compartido entre propósitos incluidos confirmación y recuperación | No reiniciar cuota con un reto nuevo ni separar cupos por tipo de código; no cambiar el límite 013/039/local existente. |
| Reutilizar `pgcrypto` (`pgp_sym_encrypt/decrypt`, `BYTEA`), como `_find_or_create_player_record` en `tournaments/routes/rosters.py` y `webhooks/service.py`; clave de API dedicada `TOTP_SECRET_KEY` | No reutilizar `PLAYER_DATA_KEY`, `WEBHOOK_SECRET_KEY` ni `JWT_SECRET`; la fecha de nacimiento es write-only, TOTP requiere descifrado acotado. Parámetros ligados y redacción: no trazar cuerpos/cookies/parámetros SQL, ni mostrar excepciones con material. |
| `pyotp` para RFC/URI de aprovisionamiento y `qrcode` de Python sin Pillow para generar SVG como imagen embebida local; versiones fijas y auditadas al implementar | No HMAC/QR casero ni servicio QR externo; no dependencia frontend, ni renderizar SVG mediante HTML sin sanear. |
| Guardas por ámbito de acceso, evaluación viva y recuperación explícita sin sesión | No bloqueo global del titular por un rol en otro ámbito, bypass de soporte ni doble consumo para llegar a configurar. |

## 6. Pruebas y cobertura

| Cobertura | Evidencia prevista |
|---|---|
| RF-001–RF-004, RF-011, RF-013–RF-014, RF-017; RNF-001–RNF-003 | Migración limpia e incremental, permisos SQL y auditoría, datos cifrados, caducidad, cancelación, doble envío, carreras cambio de factor/password/sesión, denegación por rol y por sesión en HTTP y sockets. Incluir activación/promoción con sesión abierta, plataforma soporte vs. admin y dos organizaciones con roles distintos. |
| RF-005–RF-010, RF-012, RF-016; RNF-001–RNF-003 | Login local y callback 013, Google solo y vinculado, proveedor simulado, retorno sin secretos, 401/429/503 y Redis real en integración, vínculo sin sesión, reset/change 039, invitaciones y 053. Probar login válido sin factor, reto ausente/ajeno/expirado/repetido, reintento tras fallo, carrera de dos pruebas y expiración en bordes de ventana. |
| RF-015, finales 1–5; RNF-004 | Tests frontend y E2E en la pila con el proyecto existente que corresponda: teclado, foco, QR/manual, ES/EN, temas claro/oscuro y 1440/390 px con axe; no copiar secretos a trazas, capturas, HAR o artefactos. Flujos local, pérdida, código agotado y acceso privado denegado; OAuth externo real solo si se puede comprobar y declarar explícitamente el alcance efectivamente probado. |

Actualizar preparación de Playwright (`frontend/e2e/session.setup.ts`) para titular sintético con MFA cuando el proyecto necesita Workspace owner: aprovisionar por el flujo normal y calcular el código en el arnés con reloj controlado o esperar el siguiente intervalo después de activar; sin relajar política, sin fixtures/semillas sensibles en producción ni códigos en artefactos. Mantener escenarios públicos independientes. Tests de migración como 071 con PostgreSQL, `bracket_app`, checksums 001–071 intactos; comparar volumen limpio 001→072, salto 071→072 y reejecución.

## 7. Despliegue y verificación constitucional

Preparar copia de seguridad probada y secreto aleatorio estable externo, solo para API, en `.env.example` (ejemplo local), `core/config.py`, perfiles Compose, entorno de CI y `infra/scripts/check_env_contract.py`; rechazar en producción ausencia, placeholder y claves reutilizadas. No exigir esa clave al worker ni al migrador (si `Settings` se comparte, validar el requisito de clave al inicializar la API, no al arrancar un proceso que no la usa). Sin backfill de secretos: todas las cuentas existentes empiezan sin factor. Cerrar tráfico y detener instancias previas antes del corte **072 → worker actualizado → API y frontend nuevos → smoke → reabrir tráfico**. Probar ingreso sin factor, cuenta obligada con acceso de configuración, activación/login con prueba y denegación de sesión anterior. No servir API anterior tras activar factores: no aplicaría la política. Si falla después del corte, mantener tráfico cerrado y reparar hacia delante; no reescribir 072 ni borrar factores para recuperar acceso. Guardar y respaldar la clave por separado; perderla no habilita una excepción de soporte.

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 RLS por tenant | Sí | Mantener RLS y roles de tenant; nuevas tablas de cuenta sin acceso directo. |
| §2.2 Sin privilegio para saltar RLS | Sí | No elevar `bracket_app`; verificar grants y SQL de propósito estrecho. |
| §2.3 Inmutabilidad publicada | No | No se tocan resultados, actas ni versiones. |
| §2.4 Esquema append-only | Sí | Solo 072; checksums preservados. |
| §2.5 Proyección pública mínima | Sí | No se añaden datos/campos públicos; UI de reto no revela información de cuenta. |
| §2.6 Secretos sin defaults productivos | Sí | Inyección externa de clave dedicada y rechazo de defaults conocidos. |
| §2.7 Plataforma separada y auditada | Sí | Guardas adicionales, permisos y auditoría de plataforma existentes intactos; sin acciones sobre factores ajenos. |
| §2.8 Nada sin verificar | Sí | Evidencia de cada RF, E2E y checks aplicables; no confundir CI documental con validación de F18. |
| §2.9 Demo fuera de producción | Sí | Aprovisionamiento E2E sintético solo en entorno de pruebas. |
| §4 CI aplicable | Sí | Backend, frontend, infrastructure, security y E2E de PR. |
| §4 Sin secretos/PII en git | Sí | Valores sintéticos; no incluir credenciales, claves ni artefactos sensibles. |
| §4 Docs de cambios observables | Sí | README, AGENTS, manual, informe y MEMORY. |
| §4 Pruebas nuevas | Sí | Pruebas puras, migración, API/BD/Redis, frontend y E2E (§6). |
| §4 BD: migración nueva | Sí | 072, no editar 001–071. |
| §4 BD: políticas para nuevas tablas tenant | No | Sin tablas de tenant nuevas; RLS y controles de acceso para tablas de cuenta. |
| §4 BD: limpio e incremental | Sí | PostgreSQL, checksums y reejecución (§6). |
| §4 BD: sintaxis migrador | Sí | `sh -n infra/postgres/migrate.sh`. |
| §4 Backend: contexto RLS transaccional | Sí | Antes de consulta tenant y contexto de titular para operaciones de cuenta. |
| §4 Backend: público sin campos sensibles | Sí | Suite pública sin cambios; secreto solo al iniciar configuración autorizada. |
| §4 Backend: router registrado | Sí | `main.py` bajo `/api/v1`. |
| §4 Backend: pytest y compileall | Sí | `pytest -q` con BD y Redis, `python -m compileall -q app`, Ruff y Bandit. |
| §4 Frontend: llamadas por useApi | Sí | Composable y store, sin vías directas. |
| §4 Frontend: test, typecheck y build | Sí | Lint, test, typecheck, typecheck:e2e y build. |
| §4 Infra: Compose válido | Sí | `docker compose config -q` para desarrollo y producción y validar contrato. |
| §4 Infra: sin defaults dev en prod | Sí | Overlay exige clave; probar arranque sin ella y con placeholder. |
| §4 Dependencias: inventario y auditoría | Sí | Pines en `backend/requirements.txt`, `pip-audit`, Trivy y auditoría frontend constitucional; lockfile frontend sin cambios. |
