# Despliegue y rollback de F22 (spec 057)

El orden es **075 → 076 → 077 → worker → API → frontend**. Este procedimiento no acredita despliegue productivo.

## Configuración y activación

1. Registra en Microsoft Entra una aplicación que admita cuentas de trabajo, educativas y personales. Registra la URL de tipo **Web** exacta `{API pública}/api/v1/auth/microsoft/callback`, con HTTPS fuera de desarrollo y sin query ni fragmento.
2. Configura solo en la API `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` y `MICROSOFT_REDIRECT_URI`, bajo gestión de secretos. Si falta cualquiera, la API no ofrece Microsoft y el botón no aparece. Conserva `MICROSOFT_ONBOARDING_ENABLED=false` inicialmente. No habilites el arnés E2E en este entorno.
3. Comprueba el backup en un entorno aislado, valida Compose base/producción y su contrato según [AGENTS](../AGENTS.md#verificación-mismos-checks-que-ci). Detén workers anteriores y aplica 075, 076 y 077 con `db-migrate`; valida los checksums y comprueba que una reejecución no reaplica SQL. Conserva RLS y el rol `bracket_app` sin `BYPASSRLS`.
4. Actualiza primero el **worker** con SMTP de entrega configurado, después la **API** y finalmente el **frontend**. Comprueba salud, acceso local y Google; con cuentas de prueba ya vinculadas, comprueba acceso, TOTP y recuperación. No vuelques cookies, enlaces, tokens ni credenciales.
5. Habilita `MICROSOFT_ONBOARDING_ENABLED=true` solo después de comprobar worker y API. En preproducción comprueba un alta y una vinculación: no hay cuenta ni vínculo antes de confirmar el enlace; la reentrada conserva la misma cuenta. El E2E usa un proveedor simulado y no valida el registro de Entra ni la entrega SMTP externa.

## Rollback sin bloquear cuentas existentes

- Desactiva `MICROSOFT_ONBOARDING_ENABLED` en todas las réplicas de API. Esto bloquea altas, vínculos y confirmaciones nuevas; no retires las credenciales ni el callback si hay cuentas que dependen de Microsoft. Conserva versiones compatibles del frontend y la API para acceso, TOTP y recuperación.
- Detén el worker antes de cancelar trabajos pendientes: con el rol de aplicación autorizado, ejecuta `SELECT public.purge_microsoft_mail(1000, TRUE);` por lotes hasta eliminar las operaciones pendientes. Sus enlaces ya no podrán consumirse. Reanuda el worker compatible con el esquema y mantén el onboarding apagado hasta verificar el motivo del rollback.
- No reviertas 075–077, ni borres vínculos o auditoría, ni restaures datos previos que puedan revivir pruebas consumidas o sesiones revocadas. Corrige hacia delante.
