# Plan — Spec 060: Observabilidad de la plataforma y el worker

Fecha: 2026-12-04. Estado: aprobado el 2026-12-04 («Apruebo el plan y las tareas»). La [spec](spec.md) se aprobó el 2026-12-04. Este plan no autoriza cambios en contratos públicos, reintentos, purgas ni despliegues productivos.

## 1. Alcance y bloques

- **A — API, tiempo real y acceso privado (T1–T3):** instrumentar HTTP, readiness y Socket.IO; validar la exposición y agregación con varios procesos.
- **B — Worker y colas (T4–T7):** medir intentos, entrega y latido; dar al muestreador un acceso de solo agregados que no dependa de las réplicas del worker.
- **C — Monitorización y validación (T8–T10):** overlay local, reglas y entrega de prueba; runbook, coste, regresiones y evidencia.

## 2. Archivos y responsabilidades

| Responsable | Archivos previstos | Cobertura |
|---|---|---|
| Instrumentación y acceso | `backend/app/modules/observability/`, `backend/app/main.py`, `backend/requirements.txt` | RF-001, RF-004–006; catálogo compartido, router interno, contador y reloj inyectable. |
| Intentos, entrega y latido | `backend/app/workers/outbox.py`, `account_email.py`, `personal_data.py` del mismo directorio, `backend/app/modules/webhooks/delivery.py` | RF-002–003; instrumentar los resultados reales, no el tamaño del lote. |
| Foto y resultados de cola en PostgreSQL | `infra/postgres/migrations/079_observability_queue_snapshot.sql` si 079 sigue libre al implementar; muestreador en `backend/app/modules/observability/` | RF-002–003, RF-006; foto sin escribir ni reclamar trabajos, y resultado sanitizado solo de las transiciones que ya ejecuta el worker. |
| Entorno y operación | `.env.example`, `docker-compose.observability.yml`, `infra/observability/`, `docs/despliegue-observabilidad.md`, `README.md`, `AGENTS.md` | RF-006–008, RNF-001–004; configuración, reglas, paneles, comprobación y reversión. En producción, integrar los endpoints con la red privada y el proxy de Operación; no desplegar el stack en Compose de producción. |

No hay pantallas, cambios de frontend ni eventos nuevos de dominio. El scrape de colas usa una sola función sin argumentos de negocio ni SQL dinámico, `SECURITY DEFINER` con objetos cualificados y `search_path` fijo, propiedad de un rol `NOLOGIN` sin superusuario ni `BYPASSRLS`. El propietario recibe solo lectura de las columnas usadas y políticas de lectura RLS específicas del rol en las tablas necesarias; ninguna política existente se relaja. El login del muestreador solo puede ejecutar la función y no pertenece al rol propietario. Revocar `PUBLIC`; comprobar que ni el login ni `bracket_app` pueden usar la vía de telemetría para leer filas, y que no se conceden permisos nuevos a `bracket_app`. Las consultas de producto conservan su contexto RLS. Validar la provisión administrativa de roles y migración en PostgreSQL limpio y actualizado desde 078; no incorporar credenciales en SQL.

## 3. Algoritmo y contratos

### Exposición y agregación (RF-001, RF-004–006)

- `prometheus_client==0.25.0` en `backend/requirements.txt` (PyPI declara Python 3.14); verificar en ese runtime y pasar `pip-audit` y el escaneo de CI antes de incorporarlo. Registro explícito sin etiquetas de PID ni collectors por defecto. No depender de un servicio remoto para incrementar un contador.
- `GET /internal/metrics` en el origen de la API, registrado en `main.py` y bloqueado por el proxy público. Worker y muestreador sirven la misma ruta en listeners privados propios, sin publicar puertos en el host. Solo la red de monitorización o su proxy privado puede alcanzarlos; además, bearer dedicado mediante `OBSERVABILITY_TOKEN_FILE`, comparación en tiempo constante y HTTPS en producción por canal privado. Off por defecto fuera del overlay (`OBSERVABILITY_ENABLED`); sin credencial válida, no servir métricas. No aceptar sesión de producto, query, cookies ni mostrar credenciales o detalle en respuestas de rechazo. El muestreador recibe `OBSERVABILITY_DATABASE_URL` de Operación, nunca API ni worker. Sin secretos productivos en `.env.example`.
- En API, modo multiproceso oficial: inicializar `PROMETHEUS_MULTIPROC_DIR` antes de importar, directorio efímero por contenedor, vacío solo al arrancar el supervisor; recoger contadores e histogramas con una sola lectura de registro por contenedor. El supervisor debe marcar un hijo muerto para retirar su gauge `livesum`, también cuando Uvicorn lo reemplace por fallo; el arranque actual no lo hace. Mantener el ciclo de vida y las señales del servicio. No aceptar el modo si la prueba con muerte de un hijo deja conexiones fantasma. Worker monoproceso por contenedor, sin directorio compartido con API. `instance` es un slot operativo acotado, asignado por el colector, no el PID, hostname libre ni un ID de producto.
- El endpoint lee memoria/registro local, no ejecuta consultas. Scrape directo de cada réplica, no a través de un balanceador de producto. Agregar tasas por serie antes de sumar para absorber reinicios; agregar buckets antes de cuantiles. Un solo exportador lógico para cada BD; no sumar profundidad entre workers ni tratar un scrape ausente como cero.
- HTTP: medir en ASGI incluidos errores finales; tomar solo la plantilla registrada tras el enrutado, con `unmatched` para URL sin plantilla y `socket_transport` para el transporte HTTP de Socket.IO. Normalizar métodos fuera del catálogo a `OTHER`; excluir métricas del propio scrape. Readiness reutiliza cada `SELECT 1` y `PING`, separa éxito, error y saturación del pool (incluido el handler existente de `PoolTimeoutError` para tráfico ordinario), y mantiene los mismos códigos y cuerpos de `/ready`, `/health/ready` y `/health`. Una sonda HTTP del stack de monitorización llama a readiness desde la red privada cada 30 s por réplica, con timeout; no añade consultas a peticiones ordinarias. Excluir health/readiness de la regla de degradación de tráfico HTTP.
- Socket.IO: observar resultados de conexión y altas/bajas efectivas, incluidos cierres iniciados por el servidor; instrumentar ciclos de lectura completos, aunque el stream esté vacío. Contar `RESYNC` en salidas públicas y privadas efectivas, no solo al detectar un hueco; motivos de catálogo: JOIN, STREAM_TRIMMED, REDIS_RESET, RELAY_START y otros motivos internos agrupados en `other`. JOIN no indica degradación. No registrar IDs, salas, scopes, secuencias del stream ni acuses ficticios.

### Catálogo mínimo de Prometheus

Prefijo `bracket_craft_`; `_total` es contador, `_seconds` es histograma si describe una duración individual y gauge si describe edad. Aplicar el mismo catálogo cerrado en todos los procesos; limitar etiquetas externas a `env`, `service` e `instance` cuando proceda.

| Serie sin prefijo | Tipo y etiquetas | Significado |
|---|---|---|
| `http_requests_total`, `http_request_duration_seconds` | contador, histograma; `method, route, result` | Peticiones por clase de estado (1xx–5xx o abortada). |
| `dependency_checks_total`, `dependency_check_duration_seconds` | contador, histograma; `dependency,result` | PostgreSQL o Redis; alertar a partir de incrementos recientes de las comprobaciones, incluidos los de la sonda periódica. Sin comprobaciones recientes, distinguir falta de señal de fallo. |
| `postgres_pool_timeouts_total` | contador | Saturación del pool, no sinónimo de caída de PostgreSQL. |
| `socket_connections_total`, `socket_active_connections` | contador por `result=accepted/rejected/closed`, gauge | Sesiones activas del servidor y transiciones locales. |
| `relay_cycles_total`, `relay_resync_total` | contadores; `result` (éxito, error de lectura u otro error) o `reason,result` (emisión o fallo) | Lectura y señal desde servidor; no mide recepción. |
| `worker_heartbeat_timestamp_seconds` | gauge | Instante del fichero vigente; calcular edad con reloj del colector, sin renovar la muestra si no se publica un latido válido. |
| `worker_attempts_total`, `worker_attempt_duration_seconds`, `worker_deliveries_total` | contadores, histograma; `work_class,result` | Intentos por éxito/reintento/fallo terminal; resultados de efecto por aceptado por proveedor, no entregado terminal o no aplicable. No prometer recepción final. |
| `queue_jobs`, `queue_oldest_eligible_age_seconds`, `queue_sample_timestamp_seconds` | gauges; `work_class` y, solo en recuento, `state=eligible/deferred/in_progress` | Recuento y edad del más antiguo según la fotografía agregada; timestamp del último muestreo válido. `worker_privacy_jobs_in_progress` es un gauge separado sumable por instancia para limpieza (sin lease persistente). |

Una observación válida de cola vacía da cero; si falla o vence la muestra no se publican recuentos ni edad viejos. Exponer disponibilidad del scrape con `up`, frescura con timestamp y etiquetas de destinos esperados del colector; la falta de muestras no es evidencia de normalidad.

### Trabajo, muestreo y presupuesto (RF-002–003; RNF-002–003)

Clasificar por el despacho real, no por el nombre de la función de reclamación. De `outbox_events`, el relay cubre solo los eventos que se publican al stream; correo de notificación incluye `NOTIFICATION_EMAIL`, avisos de sanción por correo y correo de decisión de rectificación. `WEBHOOK_DELIVERY` es independiente. Los eventos de bandeja interna que no salen al relay ni son correo quedan fuera de estas clases. Las otras dos fuentes son `account_email_jobs` y `player_privacy_object_jobs`. La taxonomía SQL y la de los puntos de instrumentación deben coincidir y tener una prueba de contrato.

1. En el borde del intento, tomar tiempo monotónico; observar duración y resultado después de la decisión efectiva de reintento o terminal. No inferir el resultado a partir de `processed`, del número de intentos lanzados o de una excepción intermedia: usar ramas de éxito y el resultado efectivo de la transición tras el commit. Si una rutina SQL no devuelve el resultado necesario, devolver un código de catálogo desde la misma transición interna (mantener firmas y permisos existentes para los demás callers; sin lectura adicional ni escritura de telemetría). No emitir éxito si el commit es incierto. Separar cancelaciones de un envío fallido y el efecto de entrega de un fallo posterior al envío. Limpieza registra éxito o reintento según su operación real, sin crear un estado terminal que hoy no existe.
2. El listener privado del worker consulta el fichero de latido existente fuera del loop de trabajo, en un hilo de servicio, sin renovarlo. El gauge de limpieza en curso sube después de reclamar y baja tras commit, rollback o cancelación; no precisa tocar el lease ni guardar claves de objetos.
3. El muestreador (un proceso por despliegue, independiente de API y worker) toma una foto cada 30 s, máximo una consulta simultánea, conexión dedicada de solo lectura, `statement_timeout` de 250 ms y plazo total de 1 s. Usa un único instante UTC de PostgreSQL y aplica las condiciones de las funciones de claim sin ejecutarlas: pendientes ya disponibles, diferidos e intentos con lease vigente. Si un lease vencido vuelve a ser reclamable, su edad empieza al vencer el lease, no al crear la fila. Para limpieza excluir objetos aún referenciados; distinguir los bloqueos transitorios de `SKIP LOCKED` de las condiciones persistentes: la foto MVCC cuenta candidatos según datos comprometidos y el gauge separado muestra trabajo en curso. No presentar ambos como partición exacta atómica ni tomar bloqueos de negocio para ajustar un recuento.
4. Publicar la foto solo tras recibir el agregado válido; omitirla al fallar o superar 60 s de antigüedad. Comparar entorno sintético con la misma carga, 3 corridas de 2 min por variante, indicando volumen, concurrencia, CPU, carga SQL y p95 HTTP/worker. Criterio propuesto: aumento de p95 de como máximo el mayor de 5 % o 2 ms por camino, sin consultas añadidas por petición/intento ni alteración del drenaje. Medir la consulta con colas vacías y atrasadas y revisar su plan con volumen representativo acordado; un timeout repetido falla la validación, no se eleva sin aprobación. Pasar instantes a las funciones de cálculo; no leer reloj detrás de una decisión pura.

### Reglas, agrupación y entrega (RF-007–008)

La primera línea base es local, con tráfico sintético normal y fallos forzados; los valores de la tabla son iniciales de ensayo, no SLA. Antes de activar el canal de producción, Operación registra por entorno el umbral, una ventana explícita, volumen de referencia y motivo de calibración; si no hay línea base ni perfil completo no se activa el envío a ese entorno. Mantener los 90 s de salud del worker; las ventanas de aviso no modifican Compose.

| Condición común | Perfil local inicial (umbral / ventana) |
|---|---|
| Latido vencido | >90 s durante 30 s; si el fichero o el target desaparecen, condición de falta de señal. |
| Atraso | Elegibles >0 y edad >120 s durante 2 min, por clase; no alertar por diferidos. |
| Fallo terminal de entrega | ≥1 en ventana móvil de 5 min durante 30 s; solo clases con entrega. |
| Dependencias | PostgreSQL/Redis fallan de forma continua 1 min; pool agotado separado si ≥3 timeouts en 2 min durante 1 min. |
| HTTP degradado | 5xx >5 % o p95 >500 ms durante 2 min con ≥20 peticiones en cada ventana móvil de 2 min. |
| Relay degradado | ≥3 errores de lectura o `RESYNC` por hueco/reinicio en 2 min durante 1 min; no contar JOIN ni ausencia de tráfico. |
| Pérdida de señal | Target esperado caído/ausente o foto >60 s durante 1 min. Watchdog externo al colector verifica también su latido y la ruta de aviso. |

Overlay opcional con Prometheus, Grafana, Alertmanager y la sonda HTTP de blackbox exporter, más receptor ficticio para ensayo. Por plataforma soportada fijar tag de release estable y digest oficial real para cada imagen externa antes de incorporar el overlay; validar procedencia y escaneo, sin `latest` ni tags flotantes. Conservar archivos de reglas y paneles versionados; validar `promtool` y `amtool` con las mismas imágenes. En producción, Operación aloja los equivalentes fuera de Compose, restringe los paneles y aplica retención.

Prometheus evalúa reglas y Alertmanager agrupa por entorno, componente y condición (más clase acotada si distingue una incidencia). Receptor HTTPS externo autenticado, sin SMTP del producto, con una única incidencia por clave, reintentos idempotentes y aviso explícito de resolución. No tratar un `resolved` por caducidad de Prometheus/Alertmanager como recuperación: el receptor mantiene la incidencia abierta hasta evidencia positiva de normalización con muestras válidas (señal explícita de recuperación derivada de reglas), y abre/incorpora pérdida de señal por separado. Ensayar pérdida del colector, del canal y retorno con condición aún activa. Operación debe validar que su canal y el receptor admiten estos contratos; el ensayo usa solo un destino ficticio. El mensaje contiene entorno, componente, condición y referencia al runbook, sin etiquetas libres ni cuerpo de error.

## 4. Decisiones del plan que la spec no fija

Aprobadas junto con el plan y las tareas el 2026-12-04:

1. Usar `prometheus_client` fijado y registros locales, con agregación multiproceso en API y retirada de gauges de hijos muertos; se descartan contadores propios y un solo scrape por detrás del balanceador.
2. Proteger `/internal/metrics` con red privada y bearer dedicado, además de HTTPS en producción; se descartan sesiones del producto y confiar solo en que se desconozca la ruta.
3. Dar a un muestreador independiente acceso a una única función agregada desde 079; se descartan lectura directa de filas, consultas al hacer scrape y sondear la misma cola en cada worker.
4. Usar la foto de candidatos comprometidos y, para limpieza, un medidor separado de trabajo en curso; se descarta observar tomando locks o modificar la reclamación para hacer exacta la foto durante carreras.
5. Aprobar el presupuesto de muestreo, el criterio de impacto y el perfil inicial de ensayo de §3; se descartan umbrales de producción sin calibrar y lanzar consultas sin plazo.
6. Usar Alertmanager con un receptor HTTPS idempotente externo y resolución solo con muestras válidas; se descartan el SMTP del producto y cerrar incidencias por caducidad del aviso.

## 5. Pruebas y cobertura

| Requisito | Evidencia prevista |
|---|---|
| RF-001, RF-004–005 | Tests HTTP, Socket.IO y readiness con éxito, rutas dinámicas/desconocidas, rechazos, relay vacío/error/recuperación, JOIN y otros RESYNC públicos/privados, saturación, timeouts y contratos existentes. |
| RF-002–003 | Tests de las cinco clases con cola vacía, diferidos, leases vencidos, objetos aún referenciados, resultados éxito/reintento/terminal, commit incierto y envío separado de cierre técnico. Comparación de clasificación SQL y despacho; prueba de drenaje por SIGTERM. |
| RF-006 y RNF-001–002 | Rechazo sin secreto, con credencial de producto o a través del proxy público; pruebas sobre todas las superficies nuevas con canarios sintéticos para valores prohibidos. PostgreSQL 17 con dos tenants, rol de app, rol de muestreo, `PUBLIC`, instalación limpia e incremental; dos procesos API y dos workers, muerte y reemplazo de un proceso, un solo agregado de cola. |
| RF-007–008 y RNF-003–004 | Reglas con series sintéticas normales, vacías, vencidas y reiniciadas; fallos aislados de dependencias, colector y receptor; una apertura, sin falsos cierres y una resolución comprobada en el canal ficticio. Comparativa del presupuesto y Compose de base/producción/overlay. |

Ejecutar checks de [AGENTS](../../AGENTS.md) y [README](../../README.md#verificación), incluido backend con PostgreSQL y regresión E2E de tiempo real sin alterar los límites de 360 s por vista y 900 s por corrida. Sin tests sintéticos de escritura sobre producción.

## 6. Despliegue y rollback

1. En ensayos, levantar el overlay solo de forma explícita. Validar imágenes, perfiles, secreto ficticio, rechazo en la entrada pública, pruebas del canal de ensayo y carga comparable antes de promover artefactos.
2. En producción, Operación prepara red privada, TLS, inventario de destinos esperados, receptor y secretos externos, con notificaciones desactivadas. Aplicar 079 con el rol de migración existente; arrancar muestreador, worker y API con instrumentación desactivada hasta que el acceso esté protegido. No requiere redesplegar frontend. Habilitar scrape, comprobar contratos, latido, foto, Socket.IO y dependencias; calibrar el perfil de ese entorno antes de activar notificaciones.
3. Para revertir, retirar la ruta del colector, silenciar reglas nuevas sin cerrar incidencias automáticamente, deshabilitar instrumentación y detener el muestreador. Volver a imágenes previas si es necesario; revocar acceso de muestreo y rotar/retirar credenciales, sin revertir ni editar 079 ni tocar colas. Si hay que retirar la función y sus políticas, hacerlo en una migración posterior. Comprobar readiness, latido, drenaje y tiempo real tras el rollback.

## 7. Verificación de constitución

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 Aislamiento tenant | Sí | Contextos de producto intactos; salida solo agregada; pruebas de RLS y dos tenants, sin filtros por organización en telemetría. |
| §2.2 Aplicación sin bypass | Sí | Ningún rol nuevo con superusuario ni `BYPASSRLS`; ni API ni worker tienen credenciales del muestreador. |
| §2.3 Inmutabilidad | Sí | No se toca información publicada, actas ni registros deportivos. |
| §2.4 Esquema append-only | Sí | Solo siguiente migración numerada, sin editar el historial. |
| §2.5 Proyección mínima | Sí | Sin campos ni rutas públicas nuevas; no se exponen datos sensibles. |
| §2.6 Secretos | Sí | Sin defaults productivos; secretos externos, excluidos de métricas y logs nuevos. |
| §2.7 Plataforma separada | Sí | Identidad operativa independiente de `/admin` y de roles del producto; no hay cambios de acciones de plataforma. |
| §2.8 Verificación | Sí | Regresiones, evidencias por tarea y CI antes de declarar la entrega verificada. |
| §2.9 Desarrollo fuera de producción | Sí | Overlay, receptor y datos ficticios solo locales, sin seed ni pruebas de escritura en producción. |
| §4 General | Sí | Checks aplicables, tests por cambio y documentación de acceso, despliegue y rollback; sin datos reales. |
| §4 BD y §3.1 | Sí | Nueva migración, sin tablas tenant nuevas ni relajación de RLS para el producto; migrador limpio e incremental y `sh -n infra/postgres/migrate.sh`. |
| §4 Backend y §3.2 | Sí | Router no público registrado; SQLAlchemy async en muestreo; contextos tenant existentes intactos; `pytest -q` y compilación. |
| §4 Frontend y §3.3 | Solo regresión | Sin UI ni llamadas nuevas; lint, tests, typechecks, build y E2E existentes. |
| §4 Infraestructura y §3.4–3.5 | Sí | Compose válido dev/prod/overlay, red privada y secretos de Operación, sin publicar métricas ni el stack productivo. |
| §4 Dependencias | Sí | Fijar dependencia e imágenes, actualizar manifiestos aplicables y exigir auditorías sin supresiones. |
