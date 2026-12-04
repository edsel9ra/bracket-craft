# Tareas — Spec 060: Observabilidad de la plataforma y el worker

Estado: aprobadas el 2026-12-04 («Apruebo el plan y las tareas»), junto con el [plan](plan.md). Ejecutar en orden, una tarea cada vez, en tramos de 20–30 min; registrar evidencia rojo→verde antes de marcar. Los archivos nuevos de pruebas se introducen en su tarea. Usar datos y destinos sintéticos en una pila aislada, no escribir en sistemas compartidos ni en producción.

## Bloque A — API, tiempo real y acceso privado

- [x] **T1. Crear el catálogo y medir HTTP y readiness.** RF-001, RF-005, RNF-001, RNF-003.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_http.py` cubre plantillas sin IDs, ruta desconocida, errores y los contratos de salud actuales; separa PostgreSQL, Redis y saturación del pool. La dependencia exacta pasa `pip-audit -r requirements.txt`.
  - Evidencia: rojo `ModuleNotFoundError: No module named 'app.modules.observability'`; verde con regresiones de BD/Redis `19 passed, 1 skipped in 1.45s`. Auditoría de dependencias de ejecución y prueba: `No known vulnerabilities found`.
- [x] **T2. Medir sesiones Socket.IO, lectura del stream y RESYNC.** RF-004, RNF-001.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_relay.py tests/test_outbox_relay.py` cubre rechazo/cierre, sesiones activas, stream sin eventos, errores y recuperación, JOIN frente a huecos y envíos públicos/privados sin datos prohibidos.
  - Evidencia: rojo `3 failed, 1 passed in 1.63s`; verde con las regresiones de relay, RESYNC, revalidación y entrega privada `148 passed in 1.81s`.
- [x] **T3. Servir métricas privadas y validar la agregación de API.** RF-006, RNF-001–004.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_endpoint.py` confirma rechazo de anónimos, cookies, credenciales erróneas y acceso público, y comprueba dos procesos de API, reinicio de un hijo, counters sin picos y gauges sin residuos. Validar también el bloqueo en el ingreso público de la pila de ensayo.
  - Evidencia: rojo `ModuleNotFoundError: No module named 'app.modules.observability.server'`; verde `2 passed in 8.04s`. Con Nginx de ensayo, el origen privado devolvió 200 con bearer y 404 sin él; el ingreso público devolvió 404 aun con bearer válido en la ruta y tres variantes. `/health` siguió en 200.
  - Regresión de orden con PostgreSQL: tras invalidar la caché de configuración, el endpoint usaba una instancia distinta de la de la API (404 con token válido en la prueba). Rojo `1 failed, 1 passed in 3.24s`; verde con la configuración compartida y el ensayo multiproceso `3 passed in 7.74s`.

## Bloque B — Worker y colas

- [x] **T4. Añadir la fotografía SQL agregada y los resultados de transición necesarios.** RF-002–003, RF-006, RNF-002.
  - Hecho cuando: desde raíz, `sh -n infra/postgres/migrate.sh`; desde backend, `RUN_DATABASE_TESTS=1 pytest -q tests/test_observability_queue_snapshot.py` con PostgreSQL 17 y URLs locales acredita instalación limpia e incremental, dos tenants, cero acceso a filas o funciones no autorizadas, códigos acotados sin cambios en la reclamación y distinción entre atraso, diferidos y leases.
  - Evidencia: rojo `3 failed in 4.39s` (no existían la función ni el rol); verde `4 passed in 6.40s`, incluidos los códigos de transición contrastados con los estados de BD. Revalidación conjunta T4/T7: `8 passed in 5.92s`, con objeto aún referenciado excluido. `MIGRATION_TARGET`: 078 → 079 → 078 conserva la 079.
- [x] **T5. Medir intentos y efectos de outbox, correo de notificación y webhooks.** RF-003, RNF-001, RNF-003.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_outbox.py tests/test_outbox_worker.py tests/test_webhook_delivery.py` cubre éxito, reintentos, terminal, commit incierto y webhook procesado sin entregar. La clasificación separa los envíos de correo en el bucle de outbox de lo publicado al stream.
  - Evidencia: rojo `ModuleNotFoundError: No module named 'app.modules.observability.worker'`; verde con las regresiones PostgreSQL `46 passed in 45.80s`.
- [x] **T6. Instrumentar correo de cuenta, limpieza privada y latido.** RF-002–003, RF-006, RNF-001, RNF-003.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_worker.py tests/test_account_email_worker.py tests/test_personal_data_worker.py tests/test_worker_heartbeat.py tests/test_worker_shutdown.py` distingue envío de finalización técnica, aplazamiento de limpieza, latido vigente/vencido/ausente y cierre sin nuevos trabajos. Listener privado sin acceso desde el ingreso público.
  - Evidencia: rojo `ModuleNotFoundError: No module named 'app.modules.observability.listener'`; verde con regresiones del worker, cuenta, webhooks y endpoint: `101 passed, 4 warnings in 48.89s`. Listeners en loopback, bearer 200, anónimo y query 404; falta comprobar el ingreso público real.
- [x] **T7. Publicar la fotografía acotada sin duplicar colas.** RF-002, RF-006, RNF-003–004.
  - Hecho cuando: `cd backend && pytest -q tests/test_observability_sampler.py` cubre cero válido, timeout, dato caducado y recuperación; un ensayo con dos workers y un muestreador muestra el mismo total compartido sin sumarlo dos veces y mantiene el trabajo activo de limpieza separado de su foto SQL.
  - Evidencia: rojo `ModuleNotFoundError: No module named 'app.modules.observability.sampler'`; verde con T4: `8 passed in 5.92s`. PostgreSQL real confirmó transacción de lectura y cancelación SQLSTATE 57014 a 250 ms. En el ensayo de listeners con dos workers (trabajos simulados) y un muestreador PostgreSQL real, solo el muestreador expuso las 15 series de cola; los tres procesos salieron con código 0 tras SIGTERM.

## Bloque C — Monitorización y validación

- [ ] **T8. Montar el overlay local con imágenes fijadas y paneles.** RF-006, RNF-001–002, RNF-004.
  - Hecho cuando: `docker compose -f docker-compose.yml -f docker-compose.observability.yml config -q` valida el overlay; Prometheus y Grafana muestran series sintéticas, incluidas edad, cola vacía y falta de señal. Los puertos de métricas y el receptor no quedan publicados; documentar los digests y el escaneo de las imágenes.
  - Evidencia parcial: `config -q`, aserciones de red y perfiles, rechazo con `APP_ENV=production`, cuatro scrapes correctos y cinco clases de cola vacía. Con las referencias actualizadas, Prometheus, Alertmanager y blackbox respondieron 200; el receptor HTTPS autenticado devolvió la lista vacía y Grafana provisionó los siete paneles. Trivy no detectó CRITICAL; quedan HIGH corregibles en las cinco imágenes (ver [runbook](../../docs/despliegue-observabilidad.md#overlay-local-opcional)). Falta validación visual de las series.
- [x] **T9. Probar las reglas y el receptor de incidencias ficticio.** RF-007–008, RNF-001, RNF-004.
  - Hecho cuando: `promtool check rules`, `promtool test rules` y `amtool check-config` (en sus imágenes fijadas, sobre los archivos versionados) pasan; el receptor de ensayo ve una apertura sin duplicados y una resolución con datos válidos; perder muestras, colector o transporte no cierra la incidencia.
  - Evidencia: `SUCCESS: 22 rules found`; `promtool test rules` y `amtool check-config`: `SUCCESS`. Con el latido sintético, el receptor HTTPS mantuvo una apertura tras repeticiones, muestra ausente, parada del colector y caída del canal. Al volver ambos con el fallo activo siguió abierta; el primer aviso de recuperación válida la cerró (`opens=1, closes=1`).
- [ ] **T10. Ensayar el despliegue y rollback y registrar las regresiones.** RF-001–008, RNF-001–004.
  - Hecho cuando: runbook, README y AGENTS describen acceso, tabla de umbrales por entorno, entrega, respuesta y reversión; se registra evidencia de coste según el plan, validación de los tres Compose, suites y auditorías aplicables de AGENTS, incluyendo `cd backend && RUN_DATABASE_TESTS=1 pytest -q` y `cd frontend && pnpm run e2e:test` con la pila E2E prevista (360 s/vista y 900 s/corrida intactos). Anotar resultados de CI y todo lo no probado; sin declarar despliegue productivo ni cerrar deuda antes de aceptación.
  - Evidencia parcial: 078 → 079 → worker → API; rollback al Compose base con tres salidas 0, readiness 200, métricas 404, 079 y un trabajo diferido conservados. Foto SQL p95 20,050 ms vacía / 32,452 ms con 10 000 elegibles; scrape API p95 36,27–54,78 ms. Regresiones: 54 pruebas focalizadas con PostgreSQL y 3894 pruebas sin BD. Faltan la comparativa completa del plan, la suite PostgreSQL integral y el E2E del plan. [Detalle y regresiones del ensayo](../../docs/despliegue-observabilidad.md#evidencia-del-ensayo-local). No acredita producción.
