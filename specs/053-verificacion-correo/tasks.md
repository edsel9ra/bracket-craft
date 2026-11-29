# Tareas — Spec 053: Verificación del correo (F20)

Estado: aprobadas el 2026-11-29 («Apruebo el plan y las tareas. Empieza por T1»). Spec aprobada el 2026-11-29 («Apruebo la spec 053.»).

Orden: bloque A (migración y backend), después bloque B (cliente, E2E y documentación). No iniciar implementación sin aprobación expresa del plan y las tareas. Una tarea por vez; pruebas en rojo antes del cambio y en verde para cerrarla. Aplicar 071 en producción solo con ambos bloques listos y con el orden de despliegue del plan.

## Bloque A — backend y migración

- [x] **T1. Añadir estado de cuenta, enlaces privados y cola en la 071.** RF-002, RF-005, RF-011, RF-014; RNF-001, RNF-003
- Hecho cuando: `sh -n infra/postgres/migrate.sh` y `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_071.py tests/test_migration_062.py` verifican esquemas limpio y 070→071, permisos/RLS, backfill sin inferencias, integridad y compatibilidad de la cola. Bases aisladas PostgreSQL 17, con URLs admin/aplicación al mismo destino.
- Evidencia: 19 pruebas de migración aprobadas; PostgreSQL 17.12, volumen limpio 001→071 e incremental 070→071 con checksums anteriores intactos y reejecución sin cambios. Sintaxis del migrador, `MIGRATION_TARGET`, Ruff y Bandit sin fallos.

- [x] **T2. Implementar estado, primer encolado y cuota de reenvío.** RF-001, RF-004, RF-005, RF-009; RNF-002
- Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_email_verification.py tests/test_email_verification_db.py tests/test_auth_login.py` demuestra registro atómico y 409 sin encolado, lectura propia, reenvío sin destino seleccionable, intervalo/ventana/cupo concurrente, 429 con espera y 503 sin encolar.
- Evidencia: 407 pruebas focalizadas y de regresión aprobadas (4 omitidas); Ruff y Bandit sin fallos. La 071 del bloque se verificó con el migrador desde un volumen limpio y desde 070, sin cambios en checksums previos.

- [x] **T3. Emitir enlaces en el worker y conservar la purga acotada.** RF-005, RF-006, RF-010, RF-011; RNF-001, RNF-002
- Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_email_verification_db.py tests/test_retention.py tests/test_password_recovery.py` verifica captura de correo con URL oficial, hash y caducidad e invalidación correctos, reintentos acotados, trabajos sustituidos o cuentas desactivadas/verificadas sin envío, purga y flujo inalterado de la 039.
- Evidencia: 218 pruebas focalizadas y de regresión aprobadas (4 omitidas); Ruff y Bandit sin fallos. La 071 se verificó desde un volumen limpio y desde 070, con reejecución sin cambios en el registro.

- [x] **T4. Confirmar el enlace con sesión, sin cambiarla.** RF-007, RF-008, RF-009, RF-011, RF-014; RNF-001, RNF-003
- Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_email_verification.py tests/test_email_verification_db.py` comprueba POST protegido con CSRF, prueba ausente/caducada/reusada/ajena, concurrencia, límite por IP y enlace, y actualización atómica sin cambios de sesión, contraseña, membresía ni fuga de datos.
- Evidencia: 223 pruebas focalizadas y de regresión aprobadas (4 omitidas); dos confirmaciones concurrentes producen un solo 204 y conservan sesión, contraseña y membresías. Ruff, Bandit y migrador limpio e incremental 070→071 sin fallos.

- [x] **T5. Registrar la prueba vigente de Google sin afectar a invitaciones.** RF-002, RF-003, RF-011, RF-014
- Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_google_auth.py tests/test_email_verification_db.py tests/test_invitations.py` prueba alta, acceso vinculado y vinculación explícita aceptados, correo distinto, no inferencia histórica ni vinculación por coincidencia, y alta por invitación pendiente.
- Evidencia: 424 pruebas focalizadas y de regresión aprobadas (4 omitidas), incluida la concurrencia de Google con la 071. Ruff, Bandit y migrador limpio e incremental 070→071 sin fallos.

- [x] **T6. Filtrar solo el correo opcional de la 046 y verificar el bloque A.** RF-004, RF-012; RNF-003
- Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q` cubre aviso pendiente retenido, habilitación después de confirmar, preferencia desactivada, bandeja sin cambios y ningún replay. Pasan `ruff check .`, `bandit -q -r app -ll`, `python -m compileall -q app` y CI del bloque A; no hay cambios en otros correos.
- Evidencia: 34 pruebas focalizadas aprobadas; suite completa con PostgreSQL y Redis: 5370 aprobadas (4 omitidas). Ruff, Bandit, compilación, migrador limpio e incremental 070→071 y lint, typecheck y tests de frontend sin fallos.

## Bloque B — frontend, E2E y documentación

- [x] **T7. Mostrar estado y solicitud de enlace en la cuenta.** RF-004, RF-005, RF-009, RF-013; RNF-004
- Ajuste aprobado: exponer `Retry-After` mediante CORS con credenciales para mostrar la espera real del 429 entre orígenes; probar con `Origin` sin cambiar el contrato anónimo de la 051.
- Hecho cuando: `cd frontend && pnpm test && pnpm run typecheck && pnpm run lint` cubre cuenta pendiente/verificada, acceso sin organización, envío único, acuse, límite, error y mensajes ES/EN en ambos temas.
- Evidencia: 1319 pruebas de frontend aprobadas (1 omitida), lint, typecheck y build sin fallos; 70 pruebas focalizadas de verificación, CORS y API pública aprobadas con PostgreSQL. Referencia OpenAPI 051 intacta.

- [x] **T8. Ofrecer confirmación explícita desde el enlace.** RF-006–RF-009, RF-013; RNF-004
- Hecho cuando: `cd frontend && pnpm test && pnpm run typecheck && pnpm run lint` cubre fragmento retirado y solo en memoria, sin POST al abrir; sin sesión, cuenta incorrecta, expiración, éxito y error recuperable sin cerrar la sesión.
- Evidencia: 1321 pruebas de frontend aprobadas (1 omitida), lint, typecheck y build sin fallos. La prueba de navegador por tema y tamaño se verifica en T9.

- [x] **T9. Verificar teclado, accesibilidad y contrato de navegador.** RF-004–RF-009, RF-013; RNF-004
- Hecho cuando: `cd frontend && pnpm run typecheck:e2e && pnpm exec playwright test e2e/email-verification.spec.ts --project public --no-deps` en pila local pasa con fixtures ficticios, ES/EN, claro/oscuro, escritorio/390 px y axe. El proyecto se ejecuta también con `pnpm run e2e:test` en el arnés existente.
- Evidencia: typecheck E2E y 6 pruebas Chromium aprobadas contra el build local, con teclado, ES/EN y 8 auditorías axe sin infracciones (dos rutas × dos temas × dos tamaños). El arnés compartido selecciona el spec en el proyecto `public`.

- [x] **T10. Documentar el flujo y verificar el despliegue.** RF-001–RF-014
- Hecho cuando: README, manual, AGENTS, informe F20 y MEMORY documentan el acceso sin bloqueo, la prueba de Google, límites, canales de correo y orden 071/worker/API/frontend; `docker compose config -q` y `docker compose -f docker-compose.production.yml config -q` con su configuración, `cd frontend && pnpm run build` y los checks de CI aplicables quedan registrados junto con la evidencia por criterio.
- Evidencia de despliegue: Compose de desarrollo y merge de producción validados con configuración ficticia, incluido el contrato de variables. El build de las rutas de T7–T8 y la ejecución Chromium de T9 pasaron. No se ha realizado un despliegue ni se han usado OAuth o SMTP reales.
- Aceptación (2026-11-29): el usuario aceptó la 053 («Acepto la 053»). Spec, plan y tareas en #146; bloque A en #147 y bloque B en #148, con CI 7/7 en `a76b735a`. La [E2E local con la pila real y SMTP de captura](https://github.com/edsel9ra/bracket-craft/pull/148#issuecomment-7257887834) no detectó defectos; no se probó Google real.

| Criterio de la spec | Evidencia |
|---|---|
| 1 — alta local, conflicto, cuentas previas, invitación y Google | `test_email_verification_db.py`, `test_migration_071.py`, `test_invitations.py`, `test_google_auth.py` (T1–T6). |
| 2 — solo se retiene el correo opcional | `test_notification_delivery.py` y `test_notifications_migration.py` (T6), regresiones de acceso y bandeja en la suite completa. |
| 3 — prueba, límites, errores, privacidad y sesión | `test_email_verification_db.py` (T2–T5), regresión CORS real con `Origin` (T7), `email-verification.spec.ts` (T9). |
| 4 — privacidad, auditoría y accesibilidad | `test_migration_071.py` (privilegios y estado de cuenta); `email-verification.spec.ts` (pantallas sin cambio de dirección, ES/EN, teclado y axe en ambos temas). |
| 5 — documentación y verificación | README, manual, AGENTS, informe F20, MEMORY y checks de Compose (T10); suites y build (T6–T9). |
