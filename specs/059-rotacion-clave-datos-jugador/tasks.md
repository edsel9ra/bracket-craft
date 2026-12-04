# Tareas — Spec 059: Rotación de la clave de datos de jugador

Estado: aprobadas el 2026-12-03 («Apruebo el plan y las tareas»), junto con el [plan](plan.md). Ejecutar en orden, una tarea cada vez, en tramos de 20–30 min; registrar la evidencia antes de marcar. Los archivos de prueba nuevos se introducen en la tarea indicada. Usar PostgreSQL 17 y datos ficticios bajo control local; no ejecutar pruebas de escritura contra producción ni bases compartidas.

## Bloque A — CLI, BD y verificación

- [x] **T1. Crear la entrada restringida de la CLI y su contrato de salida.** RF-001, RF-005–RF-006; RNF-001–RNF-002.
  - Hecho cuando: `cd backend && pytest -q tests/test_player_data_key_rotation.py -k cli` comprueba modos `rotate` y `verify`, rechazo sin URL administrativa explícita, sin secretos o con claves iguales, salida saneada, sin fuga de argumentos o DSN y sin uso de la sesión de runtime; `python -m compileall -q app scripts` termina sin errores.
  - Evidencia: `ImportError: cannot import name 'rotate_player_data_key' from 'scripts'` → `9 passed in 0.06s`; `compileall: exit=0`.
- [x] **T2. Validar y recifrar atómicamente los datos de ambas tablas.** RF-001–RF-003, RF-005; RNF-001–RNF-003.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_player_data_key_rotation.py -k rotation_transaction` prueba valores y nulos de las cuatro columnas, HMAC y unicidad por organización, anonimización, metadatos e historial intactos, bloqueo acotado y rollback al fallar entre tablas. Clave incorrecta, datos corruptos, HMAC divergente, conflictos y ausencia de datos no producen cambios ni un éxito acreditado.
  - Evidencia PostgreSQL 17: `NotImplementedError` (`4 failed, 5 passed, 9 deselected`) → `9 passed, 9 deselected in 21.28s`.
- [x] **T3. Verificar el estado confirmado con una sola clave.** RF-001, RF-005–RF-006; RNF-002, RNF-004.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_player_data_key_rotation.py -k verify` coteja los recuentos tras el commit desde otra conexión, acepta solo la clave que verifica todos los datos de la base no vacía, no escribe, distingue base vacía de éxito y no reintenta a ciegas al simular pérdida de confirmación del commit.
  - Evidencia PostgreSQL 17: `NotImplementedError` (`4 failed, 2 passed, 17 deselected`) → `6 passed, 17 deselected in 8.13s`.
- [x] **T4. Probar permisos, aislamiento y flujos reales tras el cambio de clave.** RF-003–RF-004; RNF-001, RNF-003.
  - Hecho cuando: `cd backend && RUN_DATABASE_TESTS=1 pytest -q tests/test_player_data_key_rotation.py tests/test_birth_date_encryption_migration.py tests/test_roster_import.py tests/test_personal_data_export.py tests/test_personal_data_authorization.py tests/test_personal_data_player_erasure.py` verifica con `bracket_app` que no se puede ejecutar la rotación ni leer/modificar directamente los cifrados, que la RLS sigue aislando dos organizaciones y que las altas/importaciones reutilizan al mismo jugador en la organización correcta. Una descarga privada válida devuelve los mismos datos y las ajenas, revocadas o vencidas siguen denegadas.
  - Evidencia PostgreSQL 17 y rol real `bracket_app`: al omitir la rotación en un control negativo, se crea otro jugador y la exportación falla con `Wrong key or corrupt data` (`2 failed`). Con rotación, `88 passed in 50.56s` en la suite focalizada.

## Bloque B — Operación, recuperación y documentación

- [ ] **T5. Inventariar copias y demostrar restauración en aislamiento.** RF-005–RF-006; RNF-004.
  - Hecho cuando: el runbook de `docs/rotacion-clave-datos-jugador.md` recoge clasificación, custodia, acceso, retención y retirada; se restaura una copia ficticia previa a 017 sin exponerla al servicio activo y una cifrada con su clave anterior custodiada. Se comprueba cómo proteger fechas en claro y reconciliar supresiones y revocaciones antes de que una recuperación pueda volver a prestar servicio, sin reponer borrados.
- [ ] **T6. Documentar y ensayar cierre, corte, reapertura y reversión.** RF-005–RF-006; RNF-002, RNF-004.
  - Hecho cuando: con la restauración de T5 validada, el ensayo en una pila aislada sigue el runbook con `python -m scripts.rotate_player_data_key rotate` y `verify` en un one-off. Con evidencia saneada, demuestra el cierre y drenaje, fallo sin reapertura, reversión antes de abrir, sustitución por una sola clave, cotejo de recuentos y reapertura con configuración y salud verificadas. Registra duración, espacio temporal y WAL del ensayo sin alterar límites del CI.
- [ ] **T7. Completar regresiones y registrar evidencia de entrega.** RF-001–RF-006; RNF-001–RNF-004.
  - Hecho cuando: se enlaza el runbook desde README y AGENTS y se registra el estado en MEMORY. Pasan `pytest -q` (con y sin `RUN_DATABASE_TESTS=1`), `python -m compileall -q app scripts`, `sh -n infra/postgres/migrate.sh`, `infra/scripts/test_migrate_target.sh` según AGENTS, Compose dev/prod y los gates de CI. En la pila de pruebas, `cd frontend && pnpm exec playwright test e2e/personal-data.spec.ts --project workspace` y `pnpm run e2e:test` conservan los flujos existentes, con evidencia de 360 s por vista y 900 s por corrida como máximos. Registrar SHA, entorno, resultados y limitaciones; el ensayo y el CI no acreditan despliegue productivo.
