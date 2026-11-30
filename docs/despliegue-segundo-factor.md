# Despliegue y reversión del segundo factor (054)

## Antes de abrir el tráfico

1. Verifica la copia de seguridad y su restauración, la hora de las instancias de API y la disponibilidad de PostgreSQL y Redis. No cambies la duración del intervalo ni amplíes la ventana para corregir relojes desincronizados.
2. Inyecta en la API `TOTP_SECRET_KEY`, una clave externa de al menos 32 caracteres, distinta de las demás claves de la aplicación y del ejemplo de desarrollo. Custodia la versión de la clave con el backup: los factores no son recuperables con otra clave. No inyectes esta clave en frontend ni worker.
3. Detén el tráfico autenticado y aplica la migración **072** antes de reiniciar API y worker con el código nuevo. Comprueba el checksum y que `bracket_app` no puede leer ni escribir directamente las tablas de factores, intentos, configuraciones y códigos. Publica API, worker y frontend de la misma versión antes de reabrir el tráfico. No despliegues el bloque A por separado: las cuentas que requieren factor quedarían sin ruta de configuración.
4. Haz smoke con una cuenta autorizada de cada ámbito: sesión sin factor recibe `403 TOTP_REQUIRED` solo en el acceso protegido; se puede abrir `/account/totp`. Con el factor activo, comprueba que contraseña y Google devuelven un reto sin nueva sesión y que tras validarlo funcionan HTTP y sockets privados. Comprueba que un código usado se rechaza, Redis caído no habilita acceso y que las páginas/respuestas del factor no se cachean.

## Demo y E2E (solo desarrollo)

Con `APP_ENV` en `development`, `dev` o `local` y el ejemplo de `TOTP_SECRET_KEY` de desarrollo configurado, levanta la pila con `docker compose -f docker-compose.yml -f frontend/e2e/docker-compose.realtime.yml up -d --build --wait`, ejecuta `docker compose exec -T api python -m scripts.seed_demo` y desde `frontend` ejecuta `pnpm run typecheck:e2e` y `pnpm run e2e:test`.

`AUTH_TOTP_RATE_LIMIT` vale 5 por defecto. Fuera de desarrollo admite de 1 a 5 intentos por IP y cuenta cada 60 s; un valor superior impide arrancar. El arnés realtime sube la cuota a 1000 por 60 s durante el E2E de desarrollo, como la del login, sin cambiar el anti-replay ni la exigencia por rol.

El seed aprovisiona el owner y el administrador demo mediante el flujo normal de configuración. El secreto sintético Base32, **público y distinto de la clave de cifrado**, es `IJZGCY3LMV2EG4TBMZ2EIZLWKRHVIUBB` (SHA-1, 6 dígitos, 30 s). El seed y los códigos de ese secreto se rechazan fuera de desarrollo. Reejecutar no rota factores ni reinicia el intervalo usado; si el factor existente difiere, se conserva y se avisa de que el E2E determinista requiere una base demo limpia. Nunca reutilices una base productiva para la demo.

El setup de Playwright genera el código y completa `/auth/totp`. Como la confirmación del enrolamiento ya consume su intervalo, la primera prueba espera al siguiente; las ejecuciones sobre una misma cuenta reservan intervalos separados en `frontend/.auth/totp-steps/`. El arnés de tiempo real aprovisiona cuentas distintas por escenario y confirma su enrolamiento con el intervalo anterior, dentro de la ventana normal, para poder iniciar sesión en el actual sin repetirlo ni omitir la guarda de rol. No adjuntes secretos, recuperación, cookies, cabeceras ni trazas o capturas de material sensible. Las pruebas de integración de Google usan un proveedor simulado; no acreditan el servicio real.

## Reversión

Antes de abrir el tráfico y antes de que haya factores enrolados, es posible volver a los artefactos anteriores dejando la 072 aplicada, tras confirmar que no se ha aceptado ningún segundo factor. Respeta el historial de migraciones y conserva el backup. Una vez activado un factor, **no** reviertas a un binario que no lo exija: mantén el acceso protegido cerrado si hay que intervenir y aplica una corrección hacia delante. No borres factores, no elimines la 072 y no sustituyas la clave para desbloquear cuentas.
