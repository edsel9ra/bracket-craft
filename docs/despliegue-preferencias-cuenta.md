# Despliegue y rollback de preferencias de cuenta (F23, spec 058)

El orden es **078 → API → frontend**. Este procedimiento no acredita despliegue productivo. No hay cambios de configuración, dependencias ni worker.

1. Verifica el backup en una pila aislada y valida los contratos Compose de desarrollo y producción siguiendo [AGENTS](../AGENTS.md#verificación-mismos-checks-que-ci).
2. Aplica `078_account_preferences.sql` con `db-migrate`. Comprueba que la reejecución no cambia checksums ni reaplica SQL. No cambies RLS ni los privilegios de `bracket_app`.
3. Actualiza la **API**. Comprueba que GET/PATCH `/api/v1/account/preferences` necesitan la sesión propia, no una organización, y responden con `Cache-Control: no-store`. El PATCH usa CSRF y rechaza una identidad de cuenta obsoleta sin guardar.
4. Actualiza el **frontend**. Prueba una cuenta con y otra sin organización: antes de leer se muestran los ajustes locales, y después el valor de cuenta tiene prioridad por ajuste fuera de vistas públicas. Verifica el guardado explícito y parcial, la recuperación al iniciar sesión o recargar y la separación de la consulta pública, que no lee ni guarda ajustes privados. Si falla la API, la lectura no bloquea el acceso y las escrituras fallidas mantienen el último valor confirmado con opción de reintentar.

## Rollback

1. Vuelve primero al **frontend anterior** para que deje de llamar a la API de preferencias. La presentación vuelve a depender de las cookies de cada navegador.
2. Vuelve después a la **API anterior**. Mantén aplicada la **078** y conserva las preferencias guardadas; el frontend anterior no las utiliza. No restaures datos antiguos ni reviertas la migración.
3. Comprueba exportación y borrado de la 055 sobre 078 con la API anterior: el JSON privado conserva `schema_version: 1` y añade en `account.preferences` solo los campos guardados. El borrado elimina la fila de preferencias junto con la cuenta sin alterar cookies del navegador ni hechos deportivos. No elimines la tabla ni reemplaces las funciones de privacidad de la 078 durante el rollback.
