# Tareas — Spec 056: Crear y cambiar entre organizaciones (F21)

Estado: aprobadas el 2026-12-01 («Apruebo el plan y las tareas.»). Registrar por tarea el comando y la salida literal en rojo antes del cambio y en verde después; no marcarla sin evidencia. Ejecutar las tareas por orden, una cada vez.

## Bloque A — migración y backend

- [x] **T1. Añadir la sobrecarga SQL de alta adicional en la 074.** RF-001–RF-004; RNF-001.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_074.py` con `DATABASE_ADMIN_URL` comprueba cadena limpia, salto 073→074 y reejecución sin cambiar checksums previos. Con `bracket_app`, comprueba grants, identidad/sesión, elegibilidad, creación atómica, colisión concurrente y no alterar el origen; `sh -n infra/postgres/migrate.sh` desde la raíz.
  - Evidencia rojo → verde: `RUN_DATABASE_TESTS=1 pytest -xq tests/test_migration_074.py`: `FileNotFoundError: No existe la migración 074`, `1 failed in 1.35s` → con `pytest -q`, `13 passed in 18.25s`. Migrador real en PostgreSQL 17: `073 → 074: 73 checksums y fechas previas intactos`, `Reejecución: 74 filas sin cambios`, `Limpia: 74 checksums idénticos a la incremental`; `sh -n: exit 0`.
- [x] **T2. Exponer el alta adicional privada y preservar el alta inicial.** RF-001–RF-004, RF-008; RNF-001–RNF-002.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_organizations_additional.py tests/test_organizations_additional_db.py tests/test_organizations_create.py tests/test_organizations_create_db.py` verifica 201, 401, 403, 409 y 422, CSRF, respuesta privada, titular sin rol privilegiado ni correo confirmado y ausencia de altas parciales. La ruta original conserva su 409.
  - Evidencia rojo → verde: `RUN_DATABASE_TESTS=1 pytest -xq tests/test_organizations_additional_db.py`: `assert 404 == 201`, `1 failed in 2.45s` → con las cuatro suites del criterio, `25 passed in 11.08s`.
- [x] **T3. Limitar el alta por cuenta e IP con el limitador existente.** RF-002; RNF-002.
  - Hecho cuando: `cd backend && pytest -q tests/test_organizations_additional_rate_limit.py tests/test_anonymous_rate_limits.py` verifica ambos límites, ventana, independencia del tenant, 429 con `Retry-After` y 503 sin escritura si Redis no responde.
  - Evidencia rojo → verde: `pytest -xq tests/test_organizations_additional_rate_limit.py`: `assert 201 == 429`, `1 failed in 1.13s` → con `tests/test_anonymous_rate_limits.py` además, `24 passed in 1.13s`.
- [x] **T4. Verificar compatibilidad de identidad, permisos y auditoría.** RF-003, RF-006–RF-008; RNF-001–RNF-002, RNF-004.
  - Hecho cuando: con PostgreSQL y datos demo, `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_organizations_additional_db.py tests/test_organizations_order.py tests/test_invitations.py tests/test_totp_role_gates.py tests/test_totp_google.py tests/test_google_accounts_db.py tests/test_organization_audit_catalog.py` verifica los contratos anteriores y que la titularidad nueva no concede acceso ajeno ni produce eventos de auditoría nuevos. Ejecutar `ruff check app tests`, `bandit -r app -ll`, `python -m compileall -q app` y el pytest general con y sin opt-in de BD.
  - Evidencia rojo → verde: `RUN_DATABASE_TESTS=1 pytest -q tests/test_organizations_additional_db.py -k new_owner`: con una mutación revertida de la guarda TOTP solo en la base desechable, `assert (200 == 403)`, `1 failed, 6 deselected in 3.32s` → sin la mutación, la regresión pasó en las suites focalizadas. El inventario del esquema pasó de `sobran: [('POST', '/api/v1/organizations/additional', 'organizations.schemas.OrganizationCreateRequest')]` a 70 operaciones y los mismos 61 modelos de nivel superior.
  - Regresión focalizada con demo: `2 failed, 185 passed in 55.40s`; ambos HTTP 401 de invitaciones se reprodujeron en `origin/main` (`2 failed, 36 deselected in 1.60s`), porque el cliente de esos tests no provee sesión al resolver el contexto. Sin demo, esas dos pruebas se omiten como en CI. No se alteraron invitaciones.

## Bloque B — frontend, E2E y documentación

- [x] **T5. Añadir formulario y entrada al alta adicional sin requerir Workspace.** RF-001, RF-004; RNF-002–RNF-003.
  - Hecho cuando: `cd frontend && pnpm test` cubre alta inicial sin cambios, entrada para cuenta elegible, ausencia de membresías, acceso sin TOTP, error localizado, foco y bloqueo de doble envío.
  - Evidencia rojo → verde: `node --test tests/additional-organization.test.ts`: `Error: ENOENT: no such file or directory` para la página nueva → con los tests de alta inicial, cuenta y temas, `ℹ pass 12`, `ℹ fail 0`.
- [x] **T6. Seleccionar la organización creada y continuar a Workspace o TOTP.** RF-004–RF-008; RNF-001, RNF-003–RNF-004.
  - Hecho cuando: `cd frontend && pnpm test` cubre nueva organización seleccionada y recordada, alta rechazada sin cambio de destino, recuperación tras alta confirmada con fallo de navegación, redirección TOTP de la 054 y vuelta a la organización anterior.
  - Evidencia rojo → verde: `node --test --test-reporter=spec tests/additional-organization.test.ts`: `actual: undefined`, `ℹ fail 2` → con los tests de selección y gestión TOTP, `ℹ pass 20`, `ℹ fail 0`. Se reintenta abrir el destino, no el POST, si el alta ya está confirmada.
- [x] **T7. Verificar el corte de datos y tiempo real al cambiar o restaurar.** RF-006–RF-007; RNF-001, RNF-004.
  - Hecho cuando: `cd frontend && pnpm test` comprueba selección estable, pérdida de acceso, peticiones y eventos tardíos descartados y renovación del ámbito privado; `pnpm run lint`, `pnpm run typecheck` y `pnpm run build` pasan.
  - Evidencia rojo → verde: `node --test --test-reporter=spec --test-name-pattern='late access' tests/additional-organization.test.ts`: seguían presentes los permisos `['PRIVATE']` del origen, `ERR_ASSERTION` → junto con selección, TOTP y contexto privado de tiempo real, `ℹ pass 40`, `ℹ fail 0`. No se modificó el observador de Socket.IO.
- [ ] **T8. Añadir un solo recorrido en el proyecto Workspace existente.** RF-001, RF-003, RF-005–RF-006; RNF-003–RNF-004.
  - Hecho cuando: con la pila del override realtime, `cd frontend && pnpm exec playwright test e2e/additional-organization.spec.ts --project workspace`, `pnpm run typecheck:e2e` y `pnpm run e2e:test` pasan. Registrar cada vista, TOTAL y veredicto (360 s/vista y 900 s/corrida); comprobar teclado, foco y axe, y cubrir ES/EN, claro/oscuro y 390 px/escritorio con comprobaciones focalizadas, sin otro recorrido de CI.
  - Evidencia rojo → verde pendiente: recorrido falla sin alta/selección o control de sensibilidad revertido → un nuevo recorrido verde y arnés integral dentro de presupuesto.
- [ ] **T9. Documentar uso, despliegue y rollback, y cerrar la matriz de checks.** RF-008; RNF-004.
  - Hecho cuando: README, AGENTS, manual y MEMORY reflejan los contratos, límites, correo no exigido, TOTP, el orden 074 → API → frontend y el rollback sin borrar altas. `git diff --check` y los checks aplicables de Backend, Frontend, Infraestructura, Seguridad y E2E pasan.
  - Evidencia rojo → verde pendiente: comprobación documental no encuentra recorrido u orden → referencias y checks registrados; sin declarar despliegue productivo.
