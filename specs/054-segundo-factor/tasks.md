# Tareas — Spec 054: Segundo factor TOTP (F18)

Estado: aprobadas el 2026-11-29 («Apruebo el plan y las tareas, empieza por T1»), junto con el [plan](plan.md).

Orden: T1–T6 (bloque A), T7–T10 (bloque B). Cada tarea comienza con las pruebas o comprobaciones en rojo por el comportamiento aún ausente, termina en verde y registra la evidencia. Los nombres de suites nuevas son previstos; para integración usar la BD de pruebas y Redis de `AGENTS.md` (`RUN_DATABASE_TESTS=1`, `REDIS_URL=redis://localhost:6379/0`; `DATABASE_ADMIN_URL` para la prueba de migración).

## Bloque A — backend y migración

- [x] **T1. Añadir persistencia privada, auditoría, cifrado y configuración de la 072.** RF-001–RF-002, RF-011–RF-014; RNF-001, RNF-003.
  - Rojo → verde: 072 ausente, esquema/roles incompletos o arranque productivo sin clave aceptado → migración limpia e incremental con checksums, grants mínimos, cifrado y rechazo de clave ausente o insegura; la purga descarta solo pendientes caducados.
  - Hecho cuando: `sh -n infra/postgres/migrate.sh` y, en `backend`, `RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_072.py tests/test_totp_config.py`. Validar Compose de desarrollo y overlay de producción con el contrato de entorno de AGENTS.
  - Evidencia: rojo `10 failed` sin 072 ni validación de clave; verde `135 passed` con las regresiones de 039, 053, configuración y retención. PostgreSQL 17.12: limpio 001→072 con 72 checksums, salto 071→072 y reejecución sin cambios en el historial previo. Conexión `bracket_app` restaurada. Ruff, Bandit, compilación, migrador y contrato Compose de ambos perfiles correctos. Sin dependencias nuevas.
- [x] **T2. Implementar motor TOTP, activación y configuración de cuenta.** RF-001–RF-002, RF-009, RF-011, RF-013–RF-014, RF-016; RNF-001–RNF-003.
  - Rojo → verde: vectores, 429/503, activación o revocación ausentes → QR y clave manual tras primera prueba, confirmación única, diez códigos, cancelación/caducidad sin activar y revocación de todas las sesiones. Validar que no se puede usar de nuevo el intervalo de confirmación ni obtener material en GET.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_totp_policy.py tests/test_totp_management.py tests/test_email_verification_db.py tests/test_request_schema_strictness.py` en `backend`.
  - Evidencia: rojo `7 failed` sin motor ni rutas; verde `428 passed` con PostgreSQL 17.12 y regresiones de identidad, 039, 053, 072, CSRF, CORS y OpenAPI público. La 072 se amplió antes de integrar en main: limpio 001→072, incremental 071→072 y reejecución sin cambios; conexión `bracket_app` restaurada. Ruff, Bandit y compilación correctos. `pyotp==2.9.0` y `qrcode==8.2`: pip-audit y Trivy sin hallazgos. Login y verificación Google siguen pendientes.
- [x] **T3. Dividir el login local y completar el segundo paso.** RF-005–RF-009, RF-012, RF-014; RNF-001–RNF-003.
  - Rojo → verde: una contraseña sola aún da sesión con factor activo → 202 y cookie separada, 200 solo tras prueba válida; un solo éxito en carreras de intento/TOTP/recuperación; 401 genérico y 429/503, sin usar el reto como sesión; probar cambios de password concurrentes y los dos emisores de alta.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_totp_login.py tests/test_auth_login.py tests/test_password_recovery_endpoints.py tests/test_invitations.py` en `backend`.
  - Evidencia: rojo `4 failed, 1 passed` (200 en vez de 202 con factor activo); verde `75 passed` con las pruebas focalizadas y orden de organizaciones, más `413 passed` de regresión (schemas, TOTP, 072, F20, CORS, OpenAPI, Google y límites anónimos). PostgreSQL 17.12: limpio 001→072, incremental 071→072, reejecución sin cambios y conexión `bracket_app` restaurada. Ruff, Bandit, compilación, migrador y Trivy correctos; sin dependencias nuevas.
- [x] **T4. Integrar Google para login y primera prueba de gestión.** RF-001, RF-004–RF-005, RF-010, RF-016–RF-017; RNF-001–RNF-003.
  - Rojo → verde: callback aún emite sesión sin TOTP o no reconoce reverificación → retos en cuentas vinculadas y solo-Google, destino de la 013 intacto, rechazo de identidad distinta y callback repetido; vincular sigue sin crear sesión ni convertirse en reverificación.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_totp_google.py tests/test_google_auth.py tests/test_google_accounts_db.py tests/test_google_concurrency_db.py tests/test_email_verification_db.py` en `backend`.
  - Evidencia: rojo `3 failed` (callback directo al puente y ruta de reverificación ausente); verde `445 passed` con PostgreSQL 17.12, proveedor simulado y regresiones de login local, activación, organizaciones, esquemas, F20, CORS y OpenAPI. 072 limpia e incremental 071→072 con reejecución sin cambios y conexión `bracket_app` restaurada. Ruff, Bandit, compilación, migrador y Trivy correctos. Sin dependencias nuevas.
- [ ] **T5. Completar reemplazo, pérdida, regeneración y desactivación.** RF-002, RF-004, RF-009, RF-011, RF-013–RF-014, RF-017; RNF-001–RNF-003.
  - Rojo → verde: no hay reemplazo o se puede usar dos veces el mismo código → reemplazo sin sesión con un código, factor anterior vigente hasta confirmación, regeneración invalida solo el conjunto y desactivación nunca disponible con rol obligatorio. Auditar éxitos sin secretos y probar expiración, cancelación, ausencia de código y carreras.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_totp_management.py tests/test_totp_recovery.py tests/test_password_recovery_endpoints.py tests/test_organization_audit_routes.py` en `backend`.
  - En pérdida, comprobar 10 min desde el consumo del código para el intento de reemplazo, su cookie y la configuración pendiente, y comprobar que el intento solo permite confirmar o cancelar, nunca iniciar sesión.
- [ ] **T6. Exigir TOTP por rol en HTTP y sockets; cerrar el backend.** RF-003, RF-005–RF-010, RF-012–RF-014, RF-016; RNF-001–RNF-003.
  - Rojo → verde: una sesión vigente sin factor aún ejerce un rol protegido → solo puede configurar o actuar en ámbitos propios no protegidos; promoción con sesión abierta, sockets y revocación dejan de permitir acceso. Administración y soporte mantienen permisos distintos; público, invitaciones y 039/053 no cambian.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_totp_role_gates.py tests/test_socket_revalidation.py tests/test_socket_revalidation_db.py tests/test_public_access_matrix.py`, `RUN_DATABASE_TESTS=1 pytest -q`, `ruff check .`, `bandit -r app -ll` y `python -m compileall -q app` en `backend`.

## Bloque B — frontend, E2E y documentación

- [ ] **T7. Añadir segundo paso de login local/Google y navegación protegida.** RF-003, RF-005–RF-010, RF-015; RNF-003–RNF-004.
  - Rojo → verde: el store trata el 202 como sesión o la navegación cae en un bucle → reto recuperable por cookie, cancelación y errores genéricos, sin poblar sesión antes de éxito, respetando destino seguro y guardas.
  - Hecho cuando: `pnpm test`, `pnpm run lint`, `pnpm run typecheck` y `pnpm run build` en `frontend`; pruebas de store, redirecciones, reto ausente y 401/429/503.
- [ ] **T8. Añadir configuración de cuenta, pérdida y códigos de recuperación.** RF-001–RF-004, RF-011, RF-013, RF-015–RF-017; RNF-001, RNF-004.
  - Rojo → verde: no existe gestión ni alternativa al QR → formularios de configuración, sustitución y pérdida utilizables por teclado, códigos solo en la respuesta de emisión y limpieza de estado al cerrar sesión, con mensajes ES/EN y confirmaciones accesibles.
  - Hecho cuando: `pnpm test`, `pnpm run lint`, `pnpm run typecheck` y `pnpm run build` en `frontend`; incluir importaciones explícitas, tokens, error/caducidad y no persistencia.
- [ ] **T9. Verificar el flujo real de navegador, accesibilidad y regresiones.** RF-001–RF-017; RNF-001–RNF-004.
  - Rojo → verde: configuración Playwright no ejecuta los escenarios nuevos o fixture owner no pasa el gate → setup con factor sintético por la API/UI normal, flujos local y de pérdida, roles, verificación manual y axe en ambos temas a escritorio y 390 px, con teclado y ES/EN. Sin trazas sensibles.
  - Hecho cuando: `pnpm run typecheck:e2e` y `pnpm run e2e:test` en `frontend` contra pila preparada con `frontend/e2e/docker-compose.realtime.yml` y seed demo según AGENTS. Registrar resultado del job E2E del PR; distinguir OAuth simulado de cualquier prueba con proveedor real.
- [ ] **T10. Documentar y verificar despliegue y cierre constitucional.** RF-001–RF-017; RNF-001–RNF-004.
  - Rojo → verde: revisión contra el plan detecta ausencia de runbook, de condiciones de reversión o de evidencia → README, manual, AGENTS, informe F18 y MEMORY coherentes; verificación de configuración y criterios de finalización con evidencia y límites.
  - Hecho cuando: `docker compose config -q` y `docker compose -f docker-compose.yml -f docker-compose.production.yml config -q` pasan; ambos perfiles pasan `infra/scripts/check_env_contract.py` y las aserciones de producción de AGENTS. Pegar resultados de 072 limpia/incremental, `pip-audit -r backend/requirements.txt -r backend/requirements-dev.txt`, del filtro de auditoría frontend de la constitución y del CI aplicable. No declarar aceptación ni despliegue sin confirmación.
