# Despliegue de observabilidad — spec 060

Este procedimiento cubre los bloques A y B. No instala Prometheus, Grafana ni
alertas. La monitorización de producción, la red privada y TLS son responsabilidad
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

## Rollback

Si falla solo la observación, desactívala y detén el muestreador; no alteres
las colas. Para revertir código, vuelve a la API y luego al worker anteriores,
respetando SIGTERM, sin borrar ni editar la 079 ni purgar trabajo pendiente.
Retira el acceso del colector y revoca la credencial dedicada si ya no se usa.
Corrige defectos de esquema con una nueva migración. No habilites alertas
productivas hasta ensayar el bloque C y calibrar umbrales.
