# Tareas — Spec 055: Datos personales y desvinculación de Google (F19)

Estado: aprobadas el 2026-11-30 junto con el [plan](plan.md) («Apruebo el plan y las tareas, empieza por T1»).

Orden: T1–T6 (bloque A), T7–T10 (bloque B). Empezar cada tarea con la prueba o comprobación esperada en rojo, terminar en verde y registrar ambos resultados. Los nombres de suites nuevas son previstos. Usar PostgreSQL, Redis y las URLs de prueba de AGENTS (opt-in con `RUN_DATABASE_TESTS=1`); no probar con cuentas ni datos reales.

## Bloque A — backend y migración

- [x] **T1. Crear la migración 073 y los contratos de persistencia privada.** RF-001–RF-004, RF-007, RF-010, RF-014; RNF-001–RNF-003.
  - Rojo → verde: faltan los expedientes, el permiso o las restricciones → cadena limpia e incremental con RLS y grants mínimos, restricciones de estado, auditoría mínima y checksums antiguos intactos.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_migration_073.py` en backend; `sh -n infra/postgres/migrate.sh` y migrador desde limpio y 072 con reejecución.
  - Evidencia: `3 failed` (tablas inexistentes, 073 ausente) → `7 passed` con la regresión 072 incluida. PostgreSQL 17: 001→073 y 072→073, 73 checksums, reejecución sin cambios y conexión real como `bracket_app` sin acceso directo a expedientes.
- [x] **T2. Autorizar expedientes y pruebas de propósito único.** RF-001–RF-004, RF-006, RF-014; RNF-001–RNF-002.
  - Rojo → verde: no hay gestión privada de la solicitud o se acepta prueba ajena, vieja o reutilizada → cuenta sin organización, dos tenants, acreditación y permisos vigentes, descarga del jugador sin cuenta con sesión acotada; prueba reciente consume el factor sin alterar la 054.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_personal_data_authorization.py tests/test_totp_role_gates.py` en backend.
  - Evidencia: `2 failed` (funciones de apertura ausentes) → `16 passed` con 073 y guardas TOTP. La confirmación local de exportación verifica y consume la prueba en una sola operación, sin conservar una prueba reutilizable; las operaciones de Google, exportación material y borrado corresponden a T3–T6.
- [x] **T3. Establecer la contraseña local y desvincular Google sin perder acceso.** RF-003, RF-011–RF-014; RNF-001–RNF-002.
  - Rojo → verde: falta la desvinculación o acepta otra identidad o solo-Google sin contraseña comprobada → prueba Google de propósito específico, verificación local, revocación atómica y sin reasociación por correo.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_personal_data_google.py tests/test_google_accounts_db.py tests/test_migration_062.py tests/test_totp_google.py tests/test_email_verification_db.py` en backend.
  - Evidencia: `1 failed` (desvinculación ausente) → `157 passed` con regresiones Google, 039, 053, 054 y autorización F19. El callback de vinculación revalida en la transacción la misma sesión que inició el intento, de modo que uno anterior no pueda volver a asociar la identidad después de revocarla.
- [x] **T4. Exportar JSON privado de cuenta y jugador.** RF-004–RF-006, RF-014; RNF-001–RNF-002.
  - Rojo → verde: falta copia autorizada o se filtran datos ajenos/secretos → campos cerrados, archivos autorizados, JSON sin archivos cuando proceda, caducidad, rechazo al perder permiso y descargas no cacheables.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_personal_data_export.py` en backend con almacenamiento aislado o simulado; probar archivo ausente e indisponibilidad sin publicar una copia.
  - Evidencia: `1 failed` (exportación ausente) → `10 passed` con autorización y Google. La descarga genera JSON sin persistir una copia y ZIP solo con fotos propias disponibles; almacenamiento simulado para objeto presente, ausente e indisponibilidad.
- [x] **T5. Borrar cuenta sin dejar organizaciones sin responsable.** RF-003–RF-004, RF-007–RF-008, RF-010, RF-014; RNF-001–RNF-003.
  - Rojo → verde: borrado ausente, confirmación duplicada o último responsable desprotegido → resumen actualizado, bloqueo concurrente, supresión efectiva y cierre de toda vía de acceso sin tocar datos de jugador.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_personal_data_account_erasure.py tests/test_migration_072.py` en backend; comprobar dos organizaciones, acceso simultáneo y revocación.
  - Evidencia: `2 failed` (previsualización ausente) → `7 passed` en PostgreSQL con la regresión de 072. Dos propietarios intentan borrar al mismo tiempo tras previsualizar dos organizaciones: solo uno completa y ambas conservan responsable. La cuenta borrada queda sin identidad de acceso y conserva un identificador inerte para las referencias.
- [x] **T6. Borrar datos de jugador, minimizar las proyecciones y limpiar fotos.** RF-002, RF-004, RF-007, RF-009–RF-010, RF-014; RNF-001–RNF-003.
  - Rojo → verde: siguen visibles identidad/foto o cambian actas o cifras → suprimir datos prescindibles y nuevas firmas, mantener originales idénticos y ejecutar limpieza idempotente con reintento sin Redis público; probar otra organización, archivo compartido y permiso perdido.
  - Hecho cuando: `RUN_DATABASE_TESTS=1 pytest -q tests/test_personal_data_player_erasure.py tests/test_personal_data_worker.py tests/test_public_player_profile_endpoint.py` en backend, más suite con BD, `python -m compileall -q app`, Ruff y Bandit.
  - Evidencia focalizada: `1 failed` (función de borrado ausente) → `76 passed` con PostgreSQL, ficha pública, catálogo y contrato de entorno. La prueba conserva la versión publicada y la referencia deportiva, comprueba la foto compartida, la pérdida de permiso y el reintento privado.
  - Suite con BD por tramos: primer tramo `2516 passed, 4 skipped` antes de interrumpir el bucle privado sin aislar en una prueba del worker; resto `2982 passed, 20 failed` antes de actualizar los inventarios de cuerpos JSON y claves foráneas y el contrato de edad. Los archivos afectados quedaron verdes con `46 passed` (worker) y `291 passed` (contratos). No fue una única corrida verde de principio a fin.

## Bloque B — frontend, E2E y documentación

- [x] **T7. Añadir gestión de privacidad de cuenta y desvinculación.** RF-001, RF-003–RF-008, RF-010–RF-014; RNF-004.
  - Rojo → verde: no hay acciones de privacidad o no se explica el bloqueo → flujo Cuenta y Google con resumen, estados vacío/error/caducidad, confirmación de borrado y retorno al login.
  - Hecho cuando: `node --test --experimental-strip-types tests/personal-data-account.test.ts` y `pnpm run typecheck` en frontend.
  - Evidencia: `ENOENT … /account/privacy.vue`, `2 fail` → `2 pass, 0 fail`; typecheck sin errores.
- [x] **T8. Añadir trámite de jugador en Workspace y entrega al destinatario.** RF-002, RF-004–RF-007, RF-009–RF-010, RF-014; RNF-004.
  - Rojo → verde: falta expediente o se muestra acción sin permiso → cola acotada, confirmación, denegación, estado de conservación y descarga privada del destinatario sin permiso de Workspace.
  - Hecho cuando: `node --test --experimental-strip-types tests/personal-data-workspace.test.ts` en frontend, con escenarios normal, vacío, error y pérdida de acceso; lint y typecheck.
  - Evidencia: `UndefinedFunctionError: privacy_list_player_requests` y `3 fail` (frontend) → `348 passed` con PostgreSQL (autorización focalizada `4 passed`) y `1340 pass, 0 fail, 1 skipped` en frontend; lint y typecheck `0`. La segunda comprobación de autorización también cubre JSON sin fotos.
- [x] **T9. Verificar navegador, teclado, axe y presupuesto E2E.** RF-001–RF-014; RNF-001–RNF-004.
  - Rojo → verde: recorrido no cubierto o accesibilidad incorrecta → recorrido sintético breve integrado en `workspace`, más verificaciones focalizadas de Cuenta y Workspace ES/EN, claro/oscuro, escritorio/390 px y teclado. Reutilizar sesión preparada; no añadir logins repetidos a `public` ni capturar datos.
  - Hecho cuando: `pnpm run typecheck:e2e`, Playwright focalizado de F19 y `pnpm run e2e:test` con override realtime, registrando cada proyecto, TOTAL y veredicto contra 360 s/vista y 900 s/corrida.
  - Evidencia: `No tests found` → un solo test nuevo en `workspace`, reutilizando `setup`; `2 passed (28.1s)` con el recorrido de F19 en `2.0s`. Axe: cero violaciones en Workspace (ES/oscuro/390 px) y Cuenta (EN/claro/escritorio). Typecheck E2E y lint: `0`. Sin cambios en los topes de 360/900 s.
- [x] **T10. Documentar y verificar despliegue y cierre constitucional.** RF-001–RF-014; RNF-001–RNF-004.
  - Rojo → verde: falta guía de conservación/entrega o reversión segura → README, AGENTS, manual, informe, MEMORY y runbook coherentes con paso 073→worker→API→frontend, limpieza y restauración sin resucitar datos.
  - Hecho cuando: validan Compose base y producción y el contrato; frontend lint/test/typecheck/build y gates aplicables de CI con evidencia por RF. Separar simulación OAuth de prueba real y no declarar aceptación ni despliegue sin evidencia.
  - Evidencia: faltaban las cinco referencias de documentación → `OK: 5 referencias, orden, rollback, límites y riesgo fuera de alcance`. Compose base y producción: `7 servicios, 56 variables documentadas` en ambos; aserciones de producción y self-test del contrato conformes. Véase [guía de despliegue](../../docs/despliegue-datos-personales.md) y la matriz de cobertura del plan. No acredita CI remoto, OAuth/SMTP reales ni despliegue.
  - Aceptación (2026-11-30): el usuario aceptó la 055 («Acepto la 055»). Spec, plan y tareas en #153; bloque A en #154 y bloque B en #156. E2E local con API, PostgreSQL y SMTP de captura: canje y descarga del destinatario, rechazo al reutilizar el código, revocación de la descarga ya canjeada, borrado de jugador y exportación de cuenta. Escape devuelve el foco en ambas confirmaciones sin peticiones de escritura. CI de `4605a498`: `pull_request` y `push` en verde; 6 checks aprobados y GitGuardian omitido; E2E integral en CI: `185 passed (12.4m)`, total `742.6 s`. La aceptación no acredita OAuth de Google real, SMTP externo, fusión ni despliegue productivo.
