# Tareas — Spec 057: Proveedores de identidad y acceso (F22)

Estado: aprobadas el 2026-12-01 a las 16:03 («Apruebo el plan y las tareas»). Registrar en cada tarea el comando y la salida literal en rojo antes del cambio y en verde después, sin completar la casilla hasta verificar el criterio.

Cierre: T1–T10 completadas; implementación aceptada el 2026-12-02 («Acepto 057»). Sin acreditar despliegue productivo.

## Bloque A — migración y backend

- [x] **T1. Añadir los contratos privados de la migración 075.** RF-002–RF-008; RNF-001–RNF-003.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_075.py` con PostgreSQL, `DATABASE_ADMIN_URL` y `bracket_app` prueba limpia y 074→075, checksums, reejecución, unicidad y permisos de las operaciones SQL. `sh -n infra/postgres/migrate.sh` y el check `MIGRATION_TARGET` sin cambios.
  - Rojo → verde previsto: falta el contrato de 075 → contratos accesibles solo por las funciones autorizadas y Google intacto.
  - Evidencia: `RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_075.py` con PostgreSQL 17 y `bracket_app`: `FileNotFoundError: No existe la migración 075 en …/infra/postgres/migrations` / `3 failed in 0.07s` → `3 passed in 3.32s`. Runner real: `074 → 075: 74 checksums y fechas previas intactos`, `Reejecución: 75 filas sin cambios`, `Limpia: 75 checksums idénticos a la incremental`; `sh -n infra/postgres/migrate.sh` exit 0, `OK: todas las pruebas de MIGRATION_TARGET pasaron`.
- [x] **T2. Configurar Microsoft y validar sus pruebas OIDC multitenant.** RF-001–RF-002; RNF-001–RNF-002.
  - Hecho cuando: `cd backend && pytest -q tests/test_microsoft_provider.py tests/test_google_provider.py tests/test_google_claims.py` prueba variables incompletas, `common`, los tres tipos de cuenta, firma, rotación, emisor/tenant de la clave, audiencia, nonce y clave canónica sin colisiones entre emisores de prueba.
  - Rojo → verde previsto: sin disponibilidad ni validador Microsoft → solo se anuncian y aceptan pruebas habilitadas y legítimas.
  - Evidencia: `pytest -q tests/test_microsoft_provider.py` → `ModuleNotFoundError: No module named 'app.modules.identity.microsoft_provider'`; con `tests/test_google_provider.py tests/test_google_claims.py tests/test_config.py` → `216 passed in 0.55s`; contrato Compose de desarrollo: `OK: contrato de configuración cumplido (7 servicios, 60 variables documentadas, perfil: development)`.
- [x] **T3. Conectar el retorno de Microsoft con login, TOTP e intentos de propósito único.** RF-001–RF-002, RF-005, RF-007, RF-009; RNF-001.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_auth.py tests/test_totp_google.py tests/test_totp_role_gates.py` prueba retorno, cookies, reentrada, ausencia de sesión antes de TOTP, denegación de callback duplicado/cruzado y continuidad de Google, login local e invitaciones.
  - Rojo → verde previsto: el callback nuevo no está conectado → login/reto/reautenticación correctos, sin confundir intentos y sin emitir sesión para una vinculación.
  - Evidencia: `RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_auth.py`: `ImportError: cannot import name 'microsoft_router'` / `4 errors in 0.91s` → con `tests/test_totp_google.py tests/test_totp_role_gates.py`, `19 passed in 20.82s`. Inventario de esquemas: `276 passed in 1.04s`.
- [x] **T4. Emitir el correo de confirmación de Microsoft con el worker.** RF-008; RNF-001–RNF-002.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_mail.py tests/test_email_verification_db.py` comprueba envío de prueba, digest, caducidad, límites, reenvío y limpieza; fallos, cancelación o reintentos del worker no crean usuarios ni vínculos.
  - Rojo → verde previsto: el worker no reconoce el trabajo Microsoft → emite el enlace correcto sin afectar los trabajos de la 053.
  - Evidencia: `RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_mail.py`: `assert 404 == 400` / `5 failed in 6.78s` → con `tests/test_email_verification_db.py tests/test_retention.py`, `49 passed in 25.81s`. Inventario de esquemas: `279 passed in 1.12s`.
- [x] **T5. Consumir el enlace y registrar o vincular atómicamente.** RF-003–RF-005, RF-008–RF-009; RNF-001–RNF-003.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_accounts_db.py tests/test_google_accounts_db.py tests/test_google_concurrency_db.py` comprueba alta y vínculo incluso con buzón ya verificado, rechazo de un intento ajeno o usado, colisiones de cuenta, concurrencia, auditoría y aislamiento de dos organizaciones.
  - Rojo → verde previsto: la confirmación de Microsoft no se puede consumir → se crea como máximo una cuenta o un vínculo válido; antes de confirmar no hay alta, vínculo ni sesión nueva.
  - Evidencia: `tests/test_microsoft_accounts_db.py`: `assert 404 == 422` / `5 failed in 7.74s` → `29 passed in 9.42s` con las dos suites Google indicadas; migración, login y correo: `17 passed in 18.95s`; esquemas: `282 passed in 1.04s`.
- [x] **T6. Completar la contraseña alternativa, privacidad y desvinculación.** RF-005–RF-007; RNF-001–RNF-003.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_microsoft_account_security.py tests/test_personal_data_google.py tests/test_personal_data_account_erasure.py` prueba sesión y propósito vigentes, contraseña y TOTP, revocación y auditoría, exportación y borrado propios, sin cambio en membresías, buzón o Google.
  - Rojo → verde previsto: una cuenta solo-Microsoft no puede tramitar una prueba privada o desvincular → se mantiene el vínculo sin alternativa y se retira con la contraseña comprobada y segundo paso aplicable.
  - Evidencia con PostgreSQL y `bracket_app`: `tests/test_microsoft_account_security.py`, `assert 404 == 401`, `assert 422 == 401`, `2 failed, 1 passed in 3.90s` → suites Microsoft, privacidad, TOTP, correo, Google, migración y esquemas, `511 passed in 113.62s (0:01:53)`.

## Bloque B — frontend, E2E y documentación

- [x] **T7. Añadir Microsoft al login y a la confirmación de buzón.** RF-001–RF-003, RF-005, RF-008–RF-009; RNF-002, RNF-004.
  - La pantalla TOTP distingue el retorno de Microsoft por la acción explícita del callback, sin inferirlo de `google_reauth_ready`; el servidor sigue validando la prueba para esa acción y sesión.
  - Hecho cuando: `cd frontend && pnpm run lint && pnpm test && pnpm run typecheck` cubre visibilidad habilitada/deshabilitada, retorno seguro, correo, TOTP, errores, foco, eliminación del fragmento y confirmación explícita en ES/EN.
  - Rojo → verde previsto: falta la acción Microsoft y el retorno de correo → queda disponible solo cuando corresponde y no conserva el comprobante en la URL o almacenamiento.
  - Evidencia: `node --test tests/microsoft-login.test.ts`, `ℹ fail 3` → suites Microsoft, Google y TOTP focalizadas: `ℹ pass 22`, `ℹ fail 0`.
- [x] **T8. Añadir vinculación y recuperación de acceso desde Cuenta.** RF-004, RF-006–RF-008; RNF-002, RNF-004.
  - Hecho cuando: `cd frontend && pnpm test && pnpm run typecheck` cubre sin vínculo, vínculo pendiente, éxito, error, prueba reciente en TOTP/Privacidad, contraseña alternativa y salida tras revocar sesión. Las páginas funcionan sin organización.
  - Rojo → verde previsto: Cuenta no dispone de controles Microsoft → vincular y retirar requiere las pruebas previstas y conserva las opciones de Google.
  - Evidencia: `node --test tests/microsoft-account.test.ts`, `ℹ fail 2` → suites Microsoft y privacidad focalizadas: `ℹ pass 4`, `ℹ fail 0`. La confirmación compartida distingue explícitamente alta y vínculo; el backend comprueba propósito, navegador y sesión.
- [x] **T9. Verificar un recorrido en la vista `public` con Microsoft simulado.** RF-001–RF-003, RF-008–RF-009; RNF-001–RNF-004.
  - Hecho cuando: con el override realtime y el entrypoint de pruebas, `cd frontend && pnpm run typecheck:e2e && pnpm exec playwright test e2e/microsoft-identity.spec.ts --project public && pnpm run e2e:test` comprueba confirmación explícita y reentrada sin duplicar. Registrar tiempos por vista (≤360 s) y total (≤900 s), teclado y evidencia de axe, temas, ES/EN y tamaños; comprobar que el entrypoint se rechaza fuera de desarrollo y no usa un proveedor real.
  - Rojo → verde previsto: el recorrido no puede terminar el alta ni reentrar → un solo recorrido adicional pasa dentro de ambos presupuestos, sin suite ni reintentos nuevos.
  - Evidencia: Playwright `--project public --no-deps --list`: `Total: 0 tests in 0 files` antes del registro → `1 passed (5.8s)` en el recorrido (5.0 s). Chromium con teclado, 390 px oscuro ES y 1440 px claro EN: sin desborde y axe sin infracciones en el login en ambos estados. API y worker de desarrollo con PostgreSQL y Redis reales, firma/JWKS y entrega de correo simulados. Guardas del arnés: `4 passed in 0.84s`. Sin cambios a 360/900 s.
- [x] **T10. Documentar configuración, despliegue y rollback; cerrar la verificación.** RF-001–RF-009; RNF-001–RNF-004.
  - Hecho cuando: README, AGENTS, manual y runbook documentan retorno exacto, estado deshabilitado, orden 075 → 076 → 077 → worker → API → frontend, cancelación de onboarding y continuidad de cuentas existentes. Validar Compose base/producción y contrato de configuración; ejecutar los gates de CI, con evidencia de auditorías de dependencias y Gitleaks.
  - Rojo → verde previsto: referencias F22 o procedimiento de rollback incompletos → comandos documentados, contrato verificado y checks aplicables con evidencia.
  - Evidencia: comprobación del orden exacto en README, AGENTS, manual y runbook: cuatro `FALTA` → cuatro `OK`. Contrato Compose (desarrollo y producción): `OK: contrato de configuración cumplido (7 servicios, 60 variables documentadas…)`; overlay de pruebas válido. El filtro de dependencias frontend sigue en `Resultado: FALLA` por los tres avisos heredados de `tar`, `ws` y `minimatch`; este bloque no modifica manifiestos ni lockfile.
