# Despliegue de observabilidad — spec 060

Este procedimiento incluye un ensayo local opcional. La monitorización de
producción, la red privada y TLS son responsabilidad
de Operación. No publiques los listeners ni permitas `/internal/` en el proxy
público, aunque reciba un bearer válido.

## Desarrollo y producción

1. Aplica **079 → worker → API**. Usa el rol de migraciones existente, no
   `bracket_app`. En desarrollo:
   `MIGRATION_TARGET=079 docker compose run --rm db-migrate`.
   En producción, usa el mismo comando con
   `docker compose -f docker-compose.yml -f docker-compose.production.yml`.
2. Actualiza el worker. Si lo reemplazas, envíale SIGTERM y espera a que termine
   el trabajo en curso. Actualiza después la API; no hay cambio de frontend.
   Los procesos pueden funcionar con la telemetría deshabilitada.
3. Para activar una superficie, inyecta en **ese proceso** `OBSERVABILITY_ENABLED=true`
   y monta como solo lectura el archivo `OBSERVABILITY_TOKEN_FILE` con un bearer
   dedicado (32–512 caracteres ASCII alfanuméricos, guion o guion bajo). No
   reutilices sesiones ni secretos del producto. La API conserva su origen y
   su lanzador multiproceso. El worker y el muestreador escuchan en
   `OBSERVABILITY_LISTEN_HOST` y `OBSERVABILITY_LISTEN_PORT` (por defecto
   `127.0.0.1:9100`). Para un colector remoto, configura la dirección y el
   acceso de la red privada en el despliegue de Operación; no añadas puertos
   publicados a Compose. En producción, el colector debe usar HTTPS. Si el
   listener del worker no puede abrir el socket (por ejemplo, un puerto
   ocupado), el worker registra el fallo y sigue procesando sin servir sus
   métricas. Corrige la configuración y reinicia el worker para recuperarlas.
4. Arranca **un solo muestreador por despliegue** con la imagen del backend y el
   comando `python -m app.modules.observability.sampler`. No lo ejecutes en las
   réplicas del worker ni de la API. Tras la 079, aprovisiona la credencial de
   `bracket_observability_sampler` desde el gestor de secretos (la migración no
   crea contraseña). Inyecta solo en el muestreador `OBSERVABILITY_DATABASE_URL`:
   DSN `postgresql+asyncpg` del rol dedicado; acepta la opción `ssl` para la
   conexión. No concedas membresías, privilegios de producto ni acceso de
   lectura a las tablas. Estas variables son del proceso, no de la
   interpolación de los Compose base/producción. En desarrollo se puede
   iniciar el módulo desde `backend/` con su entorno Python y una base local
   migrada; usa puertos de escucha distintos para ambos procesos si comparten
   el host.

## Comprobaciones y diagnóstico

- Comprueba `/health`, `/health/ready` y el healthcheck habitual del worker.
  Para cada origen privado, verifica `GET /internal/metrics` con bearer (200)
  y sin él (404); verifica que el proxy público responde 404 incluso con el
  bearer válido. No pongas el token en URLs, comandos registrados ni logs.
- El latido es un timestamp Unix del fichero existente; leerlo no lo renueva.
  No significa que el worker entregue trabajos o que sus dependencias estén
  sanas. Lee cada réplica directamente, no a través del balanceador.
- `worker_attempts_total` cuenta intentos y `worker_attempt_duration_seconds`
  mide su duración. `worker_deliveries_total` distingue aceptación por SMTP o
  HTTP, fallo terminal y efectos no aplicables. Ni completar la fila ni
  publicar en Redis confirma recepción. Un commit incierto no acredita una
  transición aunque un proveedor ya haya aceptado el envío.
- `queue_jobs` cuenta elegibles, diferidos y leases vigentes por clase;
  `queue_oldest_eligible_age_seconds` mide el atraso elegible (cero si no hay
  elegibles). El muestreador usa una sola consulta de lectura cada 30 s, con
  `statement_timeout=250ms` y plazo total de 1 s. Tras un fallo o con más de
  60 s de antigüedad se omiten las tres series de cola, incluido
  `queue_sample_timestamp_seconds`: ausencia de datos no significa cero.
- La foto SQL de limpieza cuenta candidatos sin referencias visibles, no
  ejecuciones en curso. Usa `worker_privacy_jobs_in_progress` por worker para
  estas últimas; no sumes ambas señales como si fueran disjuntas ni sumes la
  foto SQL por réplica.

## Overlay local opcional

Usa una pila desechable, sin datos ni credenciales de producción. El perfil
`observability` inicia Prometheus, Grafana, Alertmanager, la sonda readiness
de blackbox, el muestreador y el receptor ficticio. No combines el archivo con
`docker-compose.production.yml`. El arranque de API, worker y muestreador
rechaza entornos que no sean `development`, `dev` o `local`, al igual que
cada servicio del perfil.

```sh
export OBS_LOCAL_DIR="$PWD/.local-observability"
sh infra/observability/prepare-local.sh
monitor() { docker compose -f docker-compose.yml -f docker-compose.observability.yml --profile observability "$@"; }
monitor config -q
MIGRATION_TARGET=079 monitor run --rm db-migrate
printf "ALTER ROLE bracket_observability_sampler PASSWORD '%s';\n" "$(cat "$OBS_LOCAL_DIR/sampler-password")" |
  monitor exec -T db sh -c 'psql -Xq -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
monitor up -d --build --wait worker
monitor up -d --build --wait api
monitor up -d --build --wait sampler blackbox alertmanager receiver grafana
```

Si el proyecto de desarrollo cambia `POSTGRES_DB`, expórtala antes de
preparar los archivos. El directorio de ensayo debe ser nuevo y privado.
Grafana escucha solo en [loopback](http://127.0.0.1:3101) (usuario `admin`,
contraseña en `grafana-password`, panel «Bracket Craft — Observabilidad local»).
Prometheus, Alertmanager, el receptor y los listeners del worker y muestreador
no publican puertos. En esta pila el origen API de desarrollo ya se publica
solo en loopback y el endpoint de métricas exige bearer. No redirijas estos
puertos ni reenvíes el bearer desde un proxy público.

| Imagen | Release | SHA-256 del manifiesto |
|---|---|---|
| `quay.io/prometheus/prometheus` | v3.16.0 | `9332054523223e2ddc18d8101799d54a4a8d823b030c53216f063a6c117773cd` |
| `quay.io/prometheus/alertmanager` | v0.35.1 | `03d4e362b9948eee910802ddac55f9175b320862a2de1fdef5206c3213875a09` |
| `quay.io/prometheus/blackbox-exporter` | v0.29.1 | `ea1c7aa3ef3f307cd03e85f34abb604478ccb90b567fc690da0cd9776da76b13` |
| `grafana/grafana` | 13.3.2-ubuntu | `968928c8bc1fa005af703eb608676b5942241a7139848d981086ea83ed96e3c1` |
| `mirror.gcr.io/library/python` | 3.14.10-alpine3.24 | `5862d971d1f0ae26b258cefa4e893556b1d3aba81bd2ff30888704ad378bab67` |

Trivy 0.69.3 (Linux/amd64, base del 2026-12-04) no detectó CRITICAL
ni hallazgos HIGH/CRITICAL sin una versión corregida del componente.
No obstante, estas imágenes estables todavía no incorporan todas las
correcciones publicadas. Python 3.14.10 sigue siendo la última versión estable
de la serie 3.14; las variantes oficiales Alpine 3.23 y 3.24 dieron los
mismos hallazgos. Se eligió Grafana Ubuntu porque registró 16 HIGH, frente
a 23 de la imagen Alpine de la misma versión.

| Imagen | HIGH corregibles (por paquete o binario) | Identificadores pendientes |
|---|---:|---|
| Prometheus | 2 | CVE-2026-78661 |
| Alertmanager | 2 | CVE-2026-78661 |
| Blackbox exporter | 1 | CVE-2026-78661 |
| Grafana | 16 | CVE-2026-111943, CVE-2026-137181, CVE-2026-21728, CVE-2026-28377, CVE-2026-78661, CVE-2026-78667, CVE-2026-78669, CVE-2026-97031 |
| Python (receptor) | 12 | CVE-2025-47273, CVE-2026-107494, CVE-2026-114613, CVE-2026-124709, CVE-2026-140044, CVE-2026-97687, CVE-2026-97689, GHSA-6v7p-g79w-8964 |

**El objetivo de cero HIGH/CRITICAL corregibles sigue pendiente.**
No promuevas las imágenes: vuelve a escanear las publicaciones de los
proveedores antes de reutilizarlas fuera del ensayo aislado.

## Respuesta a alertas

Las condiciones se generan una sola vez desde `infra/observability/rules.py`.
El perfil local se usa de forma predeterminada; para otro entorno pasa
`--profile` con un JSON con `env`, `thresholds` (todas las claves de
`PROFILE`) y `targets` (instancias esperadas de API, worker, sampler y
readiness). Usa `--output` para generar el archivo de reglas y configura
las mismas etiquetas de inventario en el colector. No hay umbrales
productivos aprobados ni envío productivo por defecto.

| Condición | Local | Otros entornos |
|---|---|---|
| Latido | >90 s por 30 s | Calibrar sin cambiar el healthcheck |
| Atraso | Elegibles >0 y edad >120 s por 2 min | Calibrar por carga esperada |
| Terminal | ≥1/5 min por 30 s | Calibrar por volumen |
| Dependencias y pool | Errores PostgreSQL/Redis continuos 1 min; ≥3 timeouts/2 min por 1 min | Calibrar con readiness y carga |
| HTTP | >5 % de 5xx o p95 >500 ms por 2 min con ≥20 peticiones/2 min | Calibrar sin incluir health/readiness |
| Relay | ≥3 errores de lectura o RESYNC por hueco/reinicio en 2 min, por 1 min | Calibrar excluyendo JOIN |
| Ausencia de señal | Objetivo esperado o latido ausente, o foto >60 s, por 1 min | Verificar también colector y transporte desde fuera |

Alertmanager agrupa repeticiones por entorno, componente y condición,
separando la clase, dependencia o instancia cuando corresponde. El receptor
ficticio usa TLS verificado y bearer independiente, guarda una sola incidencia
por clave y no guarda el cuerpo del mensaje. Un `resolved` de Alertmanager no
cierra por sí solo: el cierre exige el aviso positivo de recuperación de la
misma condición. Si falta señal, revisa primero colector, ruta de aviso,
targets, credenciales y frescura. Si son válidos, diagnostica el componente
afectado (incluido el estado de dependencias, backlog o errores de entrega).
Ante pérdida de colector o canal, usa el watchdog externo de Operación; no
interpretes el silencio como recuperación. Antes de activar notificaciones
reales, Operación debe acreditar su inventario, línea base, ventanas y
transporte corporativo independiente del SMTP del producto.

Para reproducir la validación de las reglas con las imágenes del overlay:

```sh
monitor run --rm --no-deps --entrypoint /bin/promtool prometheus check rules /run/local-observability/rules.json
monitor run --rm --no-deps -v "$OBS_LOCAL_DIR/rules.json:/tests/rules.json:ro" \
  -v "$PWD/infra/observability/rules.test.yml:/tests/rules.test.yml:ro" \
  --entrypoint /bin/promtool prometheus test rules /tests/rules.test.yml
monitor run --rm --no-deps --entrypoint /bin/amtool alertmanager check-config /etc/observability/alertmanager.yml
```

## Rollback

Si falla solo la observación, desactívala y detén el muestreador; no alteres
las colas. Para revertir código, vuelve a la API y luego al worker anteriores,
respetando SIGTERM, sin borrar ni editar la 079 ni purgar trabajo pendiente.
Retira el acceso del colector y revoca la credencial dedicada si ya no se usa.
Corrige defectos de esquema con una nueva migración. No habilites alertas
productivas hasta validar el transporte real, calibrar umbrales y aprobar
artefactos. Para retirar el overlay, detén y elimina sus seis servicios con
`monitor rm --stop --force sampler prometheus blackbox alertmanager receiver grafana`,
y vuelve a crear API y worker con el Compose base (sin el overlay). No uses
`down -v` ni reinicialices PostgreSQL si deben conservarse trabajos.

## Evidencia del ensayo local

El proyecto aislado aplicó 078 → 079 y arrancó worker → API. En la reversión,
muestreador, API y worker salieron con código 0 tras SIGTERM, sin OOM; con el
Compose base, readiness devolvió 200, métricas devolvió 404 y permanecieron
la 079 y una fila sintética diferida en estado pendiente.

Medición exploratoria (Linux/amd64, PostgreSQL 17, datos ficticios):

| Camino | Muestra | p95 |
|---|---|---|
| Función SQL de muestreo | 20 consultas por caso con `EXPLAIN ANALYZE`, rol dedicado y timeout de 250 ms | 20,050 ms con cola vacía; 32,452 ms con 10 000 elegibles insertados en la transacción y descartados al terminar |
| HTTP sin instrumentación | 3 tandas de 400 peticiones al OpenAPI público; concurrencia 8 | 29,53 / 45,39 / 41,60 ms |
| HTTP instrumentado | Mismas tandas, en la misma máquina | 26,82 / 24,08 / 31,67 ms |
| Scrape API | 80 peticiones autenticadas tras cada tanda, concurrencia 8, unos 11,1 kB por respuesta | 54,78 / 36,27 / 43,60 ms |

No es una prueba de no regresión: no se hicieron tres ventanas de dos
minutos por variante con CPU, carga SQL y p95 de actividad del worker ni se
validó volumen representativo. La compilación de ensayo usó un espejo
de Python por un 429 de Docker Hub. FastAPI 0.162.6 solicita
`opentelemetry-api>=1.44.0`; una instalación limpia resolvió 1.46.0 y
reprodujo el `TypeError` en `GET /health`: FastAPI pasa la versión y el
proveedor del logger como argumentos posicionales, pero 1.46.0 exige
pasarlos por nombre. Los requirements fijan 1.45.3, compatible con esa
llamada, hasta que se valide una actualización de FastAPI.

La suite completa del backend con PostgreSQL 17 y Redis dedicados,
sin reinicios durante la ejecución, terminó con
`5698 passed, 4 skipped, 5 warnings in 2496.53s (0:41:36)`.

Este ensayo **no acredita producción**.
