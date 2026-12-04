# Manual de despliegue de Bracket Craft

Ejecuta los comandos desde la raíz del repositorio salvo donde se indique. El [README](../README.md) describe el producto y [AGENTS.md](../AGENTS.md) detalla los checks y los procedimientos de migraciones anteriores. Este manual no certifica ningún despliegue productivo.

- [1. Desarrollo](#1-desarrollo): requisitos, arranque, datos demo, frontend fuera de Docker y verificación.
- [2. Producción](#2-producción): configuración, proxy, corte, migraciones, comprobaciones, reversión y copias.

## 1. Desarrollo

### Requisitos y arranque

Instala Docker con Compose v2 (2.24.4 o superior para validar también el overlay de producción). Para ejecutar herramientas fuera de Docker usa Python 3.14, Node 24 y pnpm 12.12.1. Si ya existe `.env`, revisa los cambios de [`.env.example`](../.env.example) sin sobrescribir tu configuración.

```sh
cp .env.example .env
docker compose up -d --build --wait --wait-timeout 300
docker compose ps -a
curl -fsS http://localhost:8000/health/ready
```

Abre el [frontend](http://localhost:3000) y la [documentación de la API](http://localhost:8000/docs). La API se publica solo en la interfaz local; SeaweedFS ofrece S3 en el puerto 9000 y la interfaz del filer en 9001, también locales.

[Compose base](../docker-compose.yml) inicia PostgreSQL 17, Redis y SeaweedFS. PostgreSQL ejecuta la [inicialización](../infra/postgres/init/) solo con un volumen nuevo. El job `db-migrate` aplica las [migraciones numeradas](../infra/postgres/migrations/) y registra versión y checksum en `schema_migrations`; la API y el worker esperan que termine correctamente. Un job de migración en estado `Exited (0)` es normal. Ante un fallo, consulta `docker compose logs db-migrate`; no edites una migración aplicada. En una base histórica con fechas en claro, no hagas un salto directo: sigue [017 → backfill → 018](../README.md#cifrado-de-la-fecha-de-nacimiento-y-runbook-de-despliegue) y los procedimientos del esquema de origen.

### Datos demo y frontend fuera de Docker

```sh
docker compose exec -T api python -m scripts.seed_demo
```

El seed se ejecuta explícitamente después del arranque, es idempotente y solo se admite con `APP_ENV` en `development`, `dev` o `local`. Requiere la `TOTP_SECRET_KEY` de desarrollo configurada. Usa las [cuentas demo](../AGENTS.md#datos-demo-solo-desarrollo) y el [procedimiento de TOTP](despliegue-segundo-factor.md#demo-y-e2e-solo-desarrollo), nunca una base o cuentas productivas.

Si prefieres ejecutar Nuxt en el host, deja en Compose el backend y sus dependencias. Si el servicio `web` está activo, deténlo antes de ocupar el puerto 3000:

```sh
docker compose stop web
docker compose up -d --build --wait --wait-timeout 300 api worker storage
(
  cd frontend
  pnpm install --frozen-lockfile
  pnpm dev
)
```

En el host, Nuxt usa por defecto la API local para el navegador y para SSR, y Socket.IO en el puerto 8000. Si defines `NUXT_API_INTERNAL_BASE` al lanzar Nuxt fuera de Docker, usa la URL accesible desde el host, no el nombre `api` de la red de Compose.

### Verificación local y E2E

Usa los mismos pasos que correspondan en el [workflow de CI](../.github/workflows/ci.yml) y la [guía de verificación](../AGENTS.md#verificación-mismos-checks-que-ci):

| Job | Comprobaciones |
| --- | --- |
| Backend | Instala `backend/requirements.txt` y `backend/requirements-dev.txt`. Desde `backend`: `ruff check .`, `pytest -q` y `python -m compileall -q app`. En PostgreSQL 17 desechable, inicializa el esquema y aplica migraciones con el administrador; ejecuta [la prueba del runner](../infra/scripts/test_migrate_target.sh) y `RUN_DATABASE_TESTS=1 pytest -q`, con `DATABASE_URL` de `bracket_app` y `DATABASE_ADMIN_URL` administrativo de prueba. |
| Frontend | Desde `frontend`: `pnpm install --frozen-lockfile`, `pnpm run lint`, `pnpm test`, `pnpm run typecheck` y `pnpm run build`. |
| Infraestructura | Comprueba versiones y sintaxis de `migrate.sh`; valida Compose base y el merge de producción con variables ficticias, el contrato de entorno y las aserciones de red y montajes. |
| Seguridad | Ejecuta `pip-audit -r backend/requirements.txt -r backend/requirements-dev.txt`, `bandit -r app -ll` desde `backend`, y la auditoría filtrada de pnpm, Trivy y Gitleaks según el workflow. No sustituyas el filtro de pnpm por una lista de exclusiones. |
| E2E | Desde `frontend`: `pnpm run typecheck:e2e` y la suite de Playwright con el overlay realtime, como se indica abajo. |

Para una corrida E2E local, usa una pila desechable (no una pila de trabajo que debas conservar), instala Chromium una vez y ejecuta el arnés:

```sh
(
  cd frontend
  pnpm exec playwright install --with-deps chromium
  pnpm run typecheck:e2e
  pnpm run e2e
)
```

`e2e` levanta Compose con [`docker-compose.realtime.yml`](../frontend/e2e/docker-compose.realtime.yml), siembra los datos y baja la pila que arrancó. Para probar contra una pila **ya levantada con ese overlay y sembrada**, usa `pnpm run e2e:test`. CI usa ese modo con la imagen oficial de Playwright fijada en el workflow. El presupuesto es de 360 s por vista y 900 s por corrida, con el arranque contabilizado aparte. Solo el código 0 abre el gate (1: fallo de comportamiento, 2: infraestructura, 3: corrida inválida). El overlay y sus proveedores simulados son solo de desarrollo: no acreditan OAuth, SMTP ni un proxy reales.

## 2. Producción

### Configuración y diferencias con desarrollo

Usa [`docker-compose.production.yml`](../docker-compose.production.yml) **sobre** el Compose base, nunca el overlay solo. El merge no publica puertos al host ni monta el código de `api`, `worker` o `web`. Uvicorn ejecuta la API sin recarga automática; Nuxt sirve el artefacto compilado como usuario `node`. Se conservan los volúmenes de PostgreSQL, Redis y SeaweedFS. No uses datos demo ni el overlay realtime.

Inyecta la configuración del entorno desde Operación, no desde los valores de desarrollo. El overlay exige nombres con `:?`:

| Ámbito | Variables obligatorias |
| --- | --- |
| PostgreSQL | `POSTGRES_PASSWORD` (administración), `BRACKET_DB_PASSWORD` (rol de aplicación al inicializar), `DATABASE_URL` (DSN de aplicación para API y worker) y `PLATFORM_ADMIN_EMAIL` (solo `db-migrate`). |
| Claves | `JWT_SECRET`, `PLAYER_DATA_KEY`, `WEBHOOK_SECRET_KEY` y `TOTP_SECRET_KEY`. Las tres primeras llegan a API y worker; TOTP solo a la API, con al menos 32 caracteres y distinta de las demás. No reutilices claves de desarrollo ni compartas la de webhooks con la de jugadores. |
| Almacenamiento | `STORAGE_PROVIDER`, `STORAGE_BUCKET` y `STORAGE_PUBLIC_BASE_URL`. Define `STORAGE_REGION`, `STORAGE_ENDPOINT_URL` y las credenciales `STORAGE_ACCESS_KEY` / `STORAGE_SECRET_KEY` según el proveedor. Verifica que el worker accede al mismo almacenamiento que la API. |
| Correo | `SMTP_HOST` y `SMTP_FROM`. Ajusta `SMTP_PORT`, `SMTP_USE_TLS`, `SMTP_TIMEOUT_SECONDS`, `SMTP_USERNAME` y `SMTP_PASSWORD` según el servidor. |
| URLs, CORS y proxy | `FRONTEND_BASE_URL`, `CORS_ALLOWED_ORIGINS`, `FORWARDED_ALLOW_IPS`, `NUXT_PUBLIC_API_BASE`, `NUXT_PUBLIC_SOCKET_BASE` y `NUXT_API_INTERNAL_BASE`. Compose deriva `NUXT_PUBLIC_SITE_URL` de `FRONTEND_BASE_URL` y activa las cookies seguras. Configura orígenes explícitos, sin comodín CORS con credenciales. |

Google y Microsoft son opcionales. Si se ofrecen, configura las credenciales y los callbacks exactos solo en la API: [Google](../README.md#acceso-con-google) y [Microsoft](despliegue-identidad-microsoft.md). No guardes claves o DSN en el repositorio, historiales de consola ni capturas; usa `config -q` para revisar el entorno real sin volcar la configuración. Las comprobaciones que renderizan JSON se ensayan con variables ficticias.

### TLS y proxy

Operación provee DNS, certificados, HTTPS y un proxy unido a la red externa indicada por `PROXY_NETWORK` (por defecto `edge`). Crea la red antes de levantar Compose si aún no existe (`docker network create "${PROXY_NETWORK:-edge}"`, con el mismo nombre configurado para el despliegue). Todos los servicios quedan en la red `internal`; solo `web`, `api` y `storage` entran también en la del proxy.

- Enruta el sitio a `web:3000`; la API pública (`/api/v1`) y Socket.IO (`/socket.io/`) a `api:8000`. Habilita el upgrade WebSocket: no hay fallback a polling. Para SSR, `NUXT_API_INTERNAL_BASE` apunta a `http://api:8000/api/v1`.
- Enruta el origen público de fotos al endpoint S3 configurado (`storage:9000` si usas el incluido). No publiques el filer, PostgreSQL ni Redis.
- Configura `FORWARDED_ALLOW_IPS` con las IP o redes confiables que realmente ve Uvicorn, nunca `*` ni una red `/0`. El proxy debe sanear `X-Forwarded-For` y `X-Forwarded-Proto` y aplicar los límites de las lecturas públicas según el [runbook de proxy](despliegue-proxy-tiempo-real.md). El sitio público usa HTTPS y las cabeceras de producción activan HSTS; valida también los subdominios alcanzados.

### Preparación, parada del worker y migraciones

1. Identifica la versión y el esquema de origen, valida la versión destino en un entorno aislado, conserva los artefactos compatibles y comprueba recuperación del respaldo. Revisa la [tabla por spec](#orden-por-spec) para fijar la ventana y el orden. Si un runbook requiere parar tráfico, cierra el ingreso HTTP y WebSocket afectado, espera peticiones en curso y detén los escritores correspondientes antes de aplicar cambios. No ejecutes un `up` global para un corte por fases.
2. Cuando toque retirar workers, conserva Redis y las colas. El worker de la 059 atiende `SIGTERM`: termina el trabajo en curso sin reclamar otro lote ni iniciar nuevas purgas periódicas. Para el corte de la 059, verifica el drenaje y usa `stop -t 60 worker` con el merge de producción; comprueba que todas las réplicas salen con código 0 sin `SIGKILL`. El plazo no es una garantía; una parada forzada no acredita drenaje. Sigue el [runbook de rotación](rotacion-clave-datos-jugador.md#3-cierre-y-corte) para comprobar pendientes, leases, conexiones y otros escritores antes de tocar los datos.
3. Aplica las migraciones con `db-migrate`. En el Compose del repositorio, [el runner](../infra/postgres/migrate.sh) usa `POSTGRES_USER`, `POSTGRES_DB` y `PGPASSWORD` (inyectado desde `POSTGRES_PASSWORD`) para conectarse a `db` como administrador. La API y el worker usan `bracket_app`; no les des la DSN administrativa ni `BYPASSRLS`. `PLATFORM_ADMIN_EMAIL` no es un rol de PostgreSQL: el runner concede o reactiva administración de plataforma a la cuenta existente cuyo correo coincide, **sin comprobar control del buzón**. Operación debe verificar la cuenta antes de usarla.

Para una instalación o ventana en la que corresponda desplegar los tres servicios, después de preparar el entorno y detener los componentes incompatibles:

```sh
compose_prod() { docker compose -f docker-compose.yml -f docker-compose.production.yml "$@"; }

compose_prod config -q
compose_prod build api worker web
compose_prod up -d --wait --wait-timeout 300 db redis storage
compose_prod up --no-deps --force-recreate --exit-code-from db-migrate db-migrate
```

No continúes si el job falla. Comprueba en sus logs las migraciones previstas y verifica versión y checksum en `schema_migrations`. `MIGRATION_TARGET` vacío aplica todo lo pendiente; para un procedimiento por fases, fija el número de tres dígitos indicado por su runbook. Es un tope de aplicación, no un downgrade. No edites migraciones desplegadas ni apliques SQL fuera del runner para saltar una guarda.

Tras verificar la migración, ejecuta solo las etapas que indique el runbook, en orden general **migraciones → worker → API → frontend**. `--no-deps` mantiene el orden manual: úsalo solo tras comprobar sus dependencias.

```sh
compose_prod up -d --wait --no-deps worker
compose_prod up -d --wait --no-deps api
compose_prod up -d --wait --no-deps web
compose_prod ps -a
```

### Comprobaciones posteriores

```sh
compose_prod exec -T api python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/health').status)"
compose_prod exec -T api python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
compose_prod exec -T web node -e "fetch('http://127.0.0.1:3000/health.txt').then(r => process.exit(r.ok ? 0 : 1)).catch(() => process.exit(1))"
```

`/health` mide vida del proceso; `/health/ready` comprueba PostgreSQL y Redis y devuelve 503 si falla alguno. El recurso estático de Nuxt solo confirma que sirve HTTP. Comprueba el estado del worker y la evolución de las colas: el latido se publica cada 10 s y caduca a los 90 s, pero no prueba entrega ni salud de dependencias. No uses la sonda de desarrollo que congela el worker en producción.

Desde el proxy, valida HTTPS, el sitio, una lectura de la API y la conexión WebSocket. Con cuentas y datos de prueba autorizados, verifica login, aislamiento por organización y los flujos del runbook afectado (por ejemplo, TOTP, SMTP o almacenamiento). Reabre el tráfico solo después de los checks; revisa errores y colas tras reabrir.

### Reversión y copias

- Si falla un control, mantén cerrado el flujo afectado y aplica la reversión del runbook. Cuando sea compatible, retira primero el frontend y después la API, conservando el esquema y los workers que puedan procesar los trabajos nuevos. Si volver al binario anterior omitiría TOTP enrolado o ignoraría datos anonimizados, corrige hacia delante. No borres volúmenes con `down -v`, no deshagas migraciones aplicadas ni restaures sobre el servicio vivo como primera respuesta.
- Antes del corte, verifica una copia consistente y su restauración aislada, no solo el listado del archivo. Incluye el almacenamiento asociado en el plan de recuperación e inventaría esquema, origen, punto recuperable y referencia de generación de clave. Las copias anteriores a la 017 (o intermedias 017–018) pueden contener fechas en claro. Las cifradas requieren la clave correspondiente, custodiada aparte mientras la retención lo exija.
- Mantén las restauraciones sin acceso al servicio, correo, colas o almacenamiento activos. Antes de considerar una reapertura, reconcilia supresiones y revocaciones posteriores para no restaurar datos eliminados ni reemitir entregas. Consulta [inventario y restauración aislada](rotacion-clave-datos-jugador.md#1-inventario-y-custodia-de-copias) y [privacidad](despliegue-datos-personales.md#rollback-seguro).

### Orden por spec

Cada fila indica el orden para ese cambio. En un despliegue acumulado respeta el orden numérico y todas las precondiciones aplicables.

| Spec | Migraciones | Orden y procedimiento |
| --- | --- | --- |
| 053 · Verificación de correo (F20) | 071 | Detener workers anteriores → 071 → worker compatible (SMTP y URL del sitio) → API → frontend. [Procedimiento en README](../README.md#migración-071-y-orden-de-despliegue). |
| 054 · TOTP (F18) | 072 | Configurar la clave de TOTP y cerrar tráfico autenticado → 072 → API, worker y frontend de la misma versión antes de reabrir. [Runbook TOTP](despliegue-segundo-factor.md). |
| 055 · Datos personales (F19) | 073 | Cerrar tráfico y detener workers anteriores → 073 → worker con almacenamiento → API → frontend. [Runbook de privacidad](despliegue-datos-personales.md). |
| 056 · Varias organizaciones (F21) | 074 | 074 → API → frontend; sin cambio de worker. [Plan y reversión](../specs/056-varias-organizaciones/plan.md#4-decisiones-del-plan-que-la-spec-no-fija). |
| 057 · Microsoft (F22) | 075, 076, 077 | Detener workers anteriores → 075 → 076 → 077 → worker → API → frontend; comprobar el acceso antes de habilitar altas y vínculos. [Runbook Microsoft](despliegue-identidad-microsoft.md). |
| 058 · Preferencias (F23) | 078 | 078 → API → frontend; sin cambio de worker. [Runbook de preferencias](despliegue-preferencias-cuenta.md). |
| 059 · Rotación de datos de jugador | Ninguna | Cerrar ingreso y drenar → respaldar → rotar y verificar en la ventana → iniciar servicios con una sola clave activa → reabrir. [Runbook de rotación y reversión](rotacion-clave-datos-jugador.md). |

Operación decide el hosting, la distribución de artefactos, el proxy concreto y la automatización, retención y objetivos de recuperación de las copias. El repositorio da los contratos y procedimientos, no esas decisiones ni evidencia de una instalación real. Las deudas pendientes, incluida la validación de carga con proxy real, siguen en el [informe de funciones adicionales](informe-funciones-adicionales.md#4-deuda-técnica-que-conviene-programar-junto-a-estas-funciones).
