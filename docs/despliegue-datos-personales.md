# Despliegue y rollback de F19 (spec 055)

El orden es **073 → worker con almacenamiento → API → frontend**. No es evidencia de que se haya desplegado ni de aceptación de F19.

## Antes de habilitar el flujo

1. Verifica copia de seguridad y recuperación en un entorno aislado, sin publicar datos ni usar cuentas reales en smoke tests. Valida Compose base y producción y el contrato de entorno como indica [AGENTS](../AGENTS.md#verificación-mismos-checks-que-ci). Comprueba que el worker puede borrar en el mismo almacenamiento que usa la API. Mantén `PLAYER_DATA_KEY` y credenciales bajo gestión externa; no vuelques variables ni cuerpos de privacidad.
2. Cierra el tráfico y detén los workers anteriores. Aplica `073_personal_data.sql` con el job `db-migrate`; comprueba el checksum y que la reejecución no reaplica SQL. No cambies migraciones anteriores ni concedas `BYPASSRLS` a `bracket_app`.
3. Actualiza el **worker** antes de exponer el borrado. Usa la configuración de almacenamiento del servicio de API; comprueba disponibilidad del bucket, permisos y que un trabajo sintético se consume. Un fallo de almacenamiento aplaza cinco minutos el intento. Si otra inscripción conserva el objeto, no se elimina mientras esté referenciado. La cola privada no publica al outbox, Redis, Socket.IO ni webhooks. Los secretos caducados se purgan por lotes en el worker.
4. Actualiza la **API** y comprueba salud, RLS y permiso por tenant. Con expedientes sintéticos, prueba entrega sin Workspace, revocación antes y después del canje y confirmación negativa para un actor no autorizado. Valida SMTP de entrega y, por separado, OAuth real en preproducción si se ofrece Google: una prueba con proveedor simulado no acredita el callback del proveedor real.
5. Actualiza el **frontend** y comprueba las rutas `/account/privacy`, `/workspace/personal-data` y `/privacy/delivery` en ES/EN con los roles esperados. Comprueba que retirar una foto no cambia el acta ni los resultados antes de reabrir el tráfico. No captures contraseñas, códigos, sesiones ni exportaciones.

El expediente dura 24 h y el canje abre una sesión limitada de hasta 15 min. El tramitador puede denegar o revocar: se invalidan código, sesión y respuestas aún no entregadas. La API prepara la copia en memoria y revalida antes de responder. El ZIP solo incluye fotos autorizadas y se limita a 50 MiB; si excede ese tamaño, entrega JSON sin fotos. Un fallo real de almacenamiento se notifica como error, no como exportación completa.

## Rollback seguro

- Si falla el despliegue, retira la interfaz y bloquea las rutas de privacidad en el ingreso para evitar nuevas mutaciones o entregas. Conserva el esquema 073 y el worker compatible para drenar la limpieza pendiente. Mantén las guardas de consentimiento y no sirvas una API anterior que no tolere jugadores anonimizados. Corrige hacia delante antes de reabrir.
- No desapliques la 073 ni restaures sobre producción una copia anterior que pueda resucitar datos, credenciales, permisos, fotos o expedientes revocados. Si una recuperación es inevitable, mantenla aislada y sin tráfico; reaplica y verifica las supresiones y revocaciones posteriores al backup, incluida la limpieza del almacenamiento, antes de abrir. No vuelvas a habilitar un autor o sesión eliminados para probar.
- La revocación no recupera exportaciones ya entregadas. Una URL de foto ya firmada puede seguir sirviendo hasta que caduque o se retire el objeto; el producto deja de emitir firmas nuevas al retirar el consentimiento.

## Riesgo fuera de alcance

`infra/postgres/migrate.sh` concede o reactiva `platform_admin` al usuario con el correo de `PLATFORM_ADMIN_EMAIL` sin comprobar control del buzón. El bloqueo de borrado para cuentas registradas en plataforma reduce el riesgo de reutilización de ese correo a través de F19, pero no endurece el bootstrap. No reutilices ese ajuste para aprovisionar por coincidencia de correo sin verificar la cuenta por un canal de confianza. El cambio del migrador queda fuera de la 055.
