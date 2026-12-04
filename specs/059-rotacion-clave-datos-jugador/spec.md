# Spec 059 — Rotación de la clave de datos de jugador

Estado: implementada y aceptada el 2026-12-04 («Acepto 059»). Spec, plan y tareas aprobados el 2026-12-03.

## Decisiones del usuario (2026-12-03)

El usuario respondió «Todas (a)» a DA-1–DA-5. Las decisiones se incorporan en RF-002 (alcance), RF-005 (ventana de mantenimiento), RF-006 (convivencia y retirada), RF-001 (ejecución) y RNF-004 (copias), respectivamente.

## Contexto y objetivo

La [spec 002](../002-cifrado-fecha-nacimiento/spec.md) protegió la fecha de nacimiento y dejó fuera la rotación de `PLAYER_DATA_KEY`, el recifrado masivo y el tratamiento de las copias anteriores. El [informe de funciones adicionales](../../docs/informe-funciones-adicionales.md) mantiene esta deuda y la considera necesaria antes de operar en producción con datos reales. El [README](../../README.md#cifrado-de-la-fecha-de-nacimiento-y-runbook-de-despliegue) advierte que los snapshots anteriores a la migración 017 pueden contener la fecha completa en claro y que, después de la 018, no se debe reintroducir esa columna como reversión.

**Objetivo:** sustituir una clave de protección sin perder los datos que deben seguir disponibles, duplicar jugadores, alterar resultados ni ampliar el acceso a información privada. La operación debe dejar evidencia de qué se verificó antes de retirar la clave anterior.

### Punto de partida verificado en `main`

- **Algoritmo y formato.** El [alta de jugadores](../../backend/app/modules/tournaments/routes/rosters.py) cifra el número de documento como texto y la fecha como texto ISO con `pgp_sym_encrypt(text, clave)` de PostgreSQL `pgcrypto`. La llamada no pasa opciones: usa OpenPGP simétrico con el cifrado predeterminado AES-128. Guarda el mensaje OpenPGP binario en `BYTEA`, sin armadura ASCII ni codificación textual de la aplicación. El mensaje tiene metadatos criptográficos de OpenPGP, pero **no** contiene un identificador o una versión de `PLAYER_DATA_KEY` que permita elegir entre claves. Tampoco hay una columna de versión ni un conjunto de claves en la [configuración actual](../../backend/app/core/config.py): el servicio pasa una única clave. El cifrado se hace en PostgreSQL, no en `backend/app/core`.
- **Columnas del jugador.** En `public.players`, `national_id_encrypted` es el número cifrado y `birth_date_encrypted` la fecha cifrada. La [migración 017](../../infra/postgres/migrations/017_player_birth_date_encryption.sql) añadió la fecha cifrada y revocó el acceso de la aplicación a la fecha en claro; el [backfill administrativo](../../backend/scripts/encrypt_birth_dates.py) cifró las fechas existentes y la [018](../../infra/postgres/migrations/018_player_birth_date_plaintext_removal.sql) eliminó `birth_date`. La edad derivada y su año de referencia (`age_at_reference`, `age_reference_year`), el tipo de documento y el país emisor no están cifrados con esa clave. La [migración 019](../../infra/postgres/migrations/019_remove_tournament_roles_and_stage_edges.sql) no cambia ese almacenamiento.
- **La clave también afecta a la deduplicación.** `players.national_id_hmac` guarda HMAC-SHA-256 en hexadecimal, calculado con `PLAYER_DATA_KEY` sobre el mismo texto del número. No es cifrado ni puede descifrarse. La [migración 015](../../infra/postgres/migrations/015_player_catalog_tenant_isolation.sql) fija la unicidad por organización, tipo, país emisor y HMAC; el alta busca esa combinación y reutiliza el jugador. Cambiar solo la variable rompería la lectura del cifrado anterior y la coincidencia de documentos existentes. El backfill histórico de fechas comprueba la clave con un documento cifrado y su HMAC, pero no rota ninguno de los dos.
- **Quién puede descifrar.** `bracket_app` puede insertar los dos campos cifrados pero no leerlos directamente ni actualizarlos; sí puede consultar el HMAC sujeto al aislamiento por organización. Una operación administrativa con permiso de lectura y la clave correspondiente puede descifrar, como hace el backfill. Desde la [055](../055-datos-personales/spec.md) hay una excepción estrecha al patrón *write-only*: `privacy_export_player` de la [073](../../infra/postgres/migrations/073_personal_data.sql) es `SECURITY DEFINER`, no ejecutable por `PUBLIC`. `bracket_app` puede invocarla con la clave; la función solo devuelve los campos en claro para una entrega privada vigente y autorizada, y vincula el expediente a su jugador y organización. No concede lectura general al Workspace ni a la administración de plataforma. La 073 también pone a nulo los datos protegidos al anonimizar un jugador.
- **Correo de entrega de la 055.** `public.player_privacy_requests.recipient_email` es `BYTEA` y `privacy_open_player` lo cifra con el mismo OpenPGP y la misma `PLAYER_DATA_KEY`. La tabla no es de lectura directa para `bracket_app`; el [flujo actual](../../backend/app/modules/personal_data/router.py) usa el correo recibido para el envío inicial y no descifra la copia guardada. La migración 073 la limpia al revocar el expediente, al anonimizar al jugador o en la purga posterior al vencimiento, según corresponda. Los resúmenes del código y de la sesión de entrega no se cifran con esa clave.
- **Otros secretos.** La [054](../054-segundo-factor/spec.md) usa el mismo formato OpenPGP binario en `account_totp_factors.secret_encrypted` y `account_totp_setups.secret_encrypted`, pero con `TOTP_SECRET_KEY` separada; las funciones restringidas de la [072](../../infra/postgres/migrations/072_account_totp.sql) descifran para las verificaciones de TOTP. La [047](../047-webhooks/spec.md) también usa OpenPGP binario en `organization_webhooks.secret_encrypted`, con `WEBHOOK_SECRET_KEY` separada; la [068](../../infra/postgres/migrations/068_webhooks.sql) descifra en una función restringida para una entrega del worker. Ninguno de estos campos tiene un identificador de clave de la aplicación. Rotar el secreto de firma de un webhook individual no es rotar su clave de cifrado.
- **Límites existentes.** Las specs [017](../017-cierre-de-actas-y-segmentos/spec.md) y [018](../018-sancion-doble-amarilla/spec.md), distintas de las migraciones del mismo número, preservan identificadores deportivos sin incorporar documentos o fechas a actas, avisos o auditoría. La [spec 019](../019-endurecimiento-de-esquemas/spec.md) no devuelve los valores rechazados en los errores de validación. Esta rotación no modifica esos contratos ni convierte en seguras las copias ya creadas.

## Usuarios

- Operación de infraestructura, responsable de los secretos y de la recuperación de copias.
- Organizaciones que registran o importan jugadores; titulares y representantes que reciben exportaciones privadas.

## Roles y visibilidad

- **Operación de infraestructura:** solo el personal autorizado ejecuta y comprueba la rotación mediante una CLI restringida, siguiendo un runbook. El resultado operativo no incluye datos personales ni secretos.
- **Miembros y administradores de organización:** conservan sus permisos actuales, solo para su organización. No pueden ejecutar la rotación ni consultar fechas o documentos de forma general.
- **Administración de plataforma:** su rol no concede acceso a claves, exportaciones de jugadores ni facultad para rotar.
- **Titular o representante:** conserva la entrega privada autorizada de la 055. **Público:** sin nuevos campos ni acciones.

## Historias de usuario

- **HU-1.** Como responsable de infraestructura, quiero sustituir una clave y saber si puedo retirarla sin perder acceso a los datos que debo conservar.
- **HU-2.** Como responsable de plantillas, quiero que un documento ya registrado siga identificando al mismo jugador después del cambio de clave.
- **HU-3.** Como titular o representante autorizado, quiero que la rotación no altere los datos de mi exportación ni los permisos para recibirla.

## Definiciones

- **Recifrado:** volver a proteger el mismo valor con la clave nueva. Para los documentos incluye mantener la deduplicación al cambiar el HMAC.
- **Retirada de una clave:** dejar de necesitarla en el servicio activo. No implica eliminar de inmediato la clave custodiada para restaurar copias sujetas a retención.

## Requisitos funcionales

- **RF-001.** CUANDO el personal autorizado de infraestructura inicie la rotación mediante la CLI restringida y siguiendo el runbook, EL SISTEMA comprobará que dispone de la clave actual y de su sustituta y rechazará el inicio si no puede verificarlo con los datos conservados, sin alterar esos datos. Una base sin valores que recifrar no se presentará como prueba de que la clave anterior sea correcta.
- **RF-002.** CUANDO se complete la rotación de `PLAYER_DATA_KEY`, EL SISTEMA conservará los valores originales de los documentos y fechas no nulos bajo la nueva clave y preservará los nulos, los identificadores de jugador, la edad derivada y el historial deportivo. Recalculará el HMAC del documento con la nueva clave y recifrará el correo de entrega aún conservado de la 055 en la misma operación. No rotará las claves de TOTP ni de webhooks.
- **RF-003.** CUANDO se registre o importe un documento ya existente para la misma organización, tipo y país emisor, EL SISTEMA conservará la unicidad y reutilizará al mismo jugador cuando el flujo esté disponible. La rotación no permitirá que una organización deduzca o cambie registros de otra.
- **RF-004.** MIENTRAS se permita la entrega privada de un expediente de jugador, EL SISTEMA conservará las comprobaciones de autorización, vigencia y organización de la 055, y devolverá los mismos datos protegidos al destinatario autorizado. La rotación no ampliará el acceso por ninguna otra vía.
- **RF-005.** MIENTRAS dure la ventana de mantenimiento, EL SISTEMA mantendrá cerrados los flujos que leen o escriben los datos afectados. SI la rotación se interrumpe, falla la verificación o hay valores que no se pueden descifrar, ENTONCES EL SISTEMA no declarará la operación completada ni reabrirá esos flujos hasta verificar un estado consistente. Permitirá recuperar o continuar sin introducir duplicados ni reponer datos borrados.
- **RF-006.** EL SISTEMA usará una sola clave en el servicio activo. Ambas claves estarán disponibles conjuntamente solo para la intervención autorizada. CUANDO se solicite retirar la clave anterior del servicio activo, EL SISTEMA exigirá evidencia de que ningún dato ni operación activa depende de ella antes de reabrir los flujos afectados. La custodia para restaurar copias se rige por RNF-004.

## Requisitos no funcionales

- **RNF-001 (mínimo privilegio).** La rotación no concede lectura directa a `bracket_app`, no añade privilegios para saltarse RLS al rol de aplicación y no cambia los permisos de usuarios, organizaciones ni plataforma.
- **RNF-002 (confidencialidad).** Las claves y los datos en claro no salen en logs operativos, errores, auditoría, métricas ni ficheros intermedios. El registro operativo identifica la ejecución, su resultado y los recuentos de comprobación sin datos de jugadores ni material de clave.
- **RNF-003 (integridad y compatibilidad).** No se modifica ninguna migración aplicada ni el historial deportivo. No cambian los contratos públicos ni se amplían las proyecciones; cualquier cambio de esquema respeta la constitución y se verifica sobre volúmenes nuevos y ya migrados.
- **RNF-004 (verificación).** El corte se comprueba con datos ficticios, incluidas interrupciones. Se catalogan y aíslan las copias anteriores a la 017 y las copias cifradas que necesitan claves antiguas. Las copias y el acceso a las claves necesarias para restaurarlas se conservan solo por la retención aplicable. Se prueba la restauración en aislamiento antes de darla por viable, sin reintroducir fechas en claro en el servicio activo.

## Datos personales y privacidad

Intervienen la fecha completa, el número de documento y el correo de entrega aún conservado de la 055. Los valores se usan en claro solo dentro de la operación protegida que los necesita. No se amplía la entrega privada, no se altera la caducidad de expedientes ni se publica ningún campo adicional. Se mantienen la minimización de la proyección pública, las reglas de consentimiento de fotos y los efectos de anonimización. Las copias anteriores a la 017 se tratan como potencialmente portadoras de fechas en claro aunque la base activa ya no tenga esa columna.

## Casos límite

- Base vacía, jugador anonimizado o correo ya purgado: no se crean nuevos valores ni se intenta completar datos borrados.
- Clave incorrecta, texto cifrado no válido o HMAC que no coincide con un documento: el resultado distingue el fallo de una rotación completa sin mostrar los datos afectados.
- Mismo documento en dos organizaciones, o alta intentada durante la ventana: no se cruzan organizaciones; el alta no se ejecuta durante el corte y, tras reabrir, no duplica al jugador de la misma organización.
- Expediente que vence o se revoca durante la operación: no se prolonga ni se reactiva. Una descarga autorizada que esté disponible no devuelve un documento incompleto por el cambio de clave.
- Reinicio a mitad del cambio y copia posterior al cifrado que requiere una clave anterior: se comprueba la recuperación sin reabrir los flujos afectados antes de verificar el estado, y toda restauración de copia se comprueba en aislamiento; no se asume que basta con cambiar la configuración.

## Fuera de alcance

- Editar datos personales, modificar el cálculo de edad, ampliar el acceso ordinario a datos o corregir actas.
- Cambiar JWT, CSRF, contraseñas, secretos de firma individuales de webhooks o credenciales de infraestructura.
- Rotar `TOTP_SECRET_KEY` o `WEBHOOK_SECRET_KEY`, ni fijar plazos nuevos de retención para las copias.

## Criterios de finalización

1. Los datos no nulos de jugador en alcance se recuperan con la protección nueva y mantienen exactamente sus valores; los nulos quedan nulos. El correo conservado de la 055 también se recupera con la clave nueva y mantiene su valor; el HMAC nuevo conserva la deduplicación.
2. El alta y la importación de un documento previo reutilizan su jugador; la prueba cruza dos organizaciones sin fuga y confirma que siguen sin poder leer las columnas cifradas directamente.
3. La 055 entrega los datos correctos en un expediente vigente y rechaza los casos vencidos, revocados o ajenos. No hay secretos o datos en salidas operativas.
4. Una interrupción controlada y una clave incorrecta no se notifican como éxito; se acredita la recuperación y la verificación previa a la retirada. Se verifica que los flujos afectados no abren antes de comprobar la clave activa, y que el inventario, aislamiento, retención y prueba de restauración cumplen RNF-004.

## Dudas abiertas

Ninguna.
