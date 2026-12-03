# Spec 059 — Rotación de la clave de datos de jugador

Estado: borrador. Pendiente de aclaraciones y aprobación del usuario.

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

- **Operación autorizada:** ejecuta y comprueba la rotación según DA-4. El resultado operativo no incluye datos personales ni secretos.
- **Miembros y administradores de organización:** conservan sus permisos actuales, solo para su organización. No pueden ejecutar la rotación ni consultar fechas o documentos de forma general.
- **Administración de plataforma:** su rol no concede acceso a claves, exportaciones de jugadores ni facultad para rotar.
- **Titular o representante:** conserva la entrega privada autorizada de la 055. **Público:** sin nuevos campos ni acciones.

## Historias de usuario

- **HU-1.** Como responsable de infraestructura, quiero sustituir una clave y saber si puedo retirarla sin perder acceso a los datos que debo conservar.
- **HU-2.** Como responsable de plantillas, quiero que un documento ya registrado siga identificando al mismo jugador después del cambio de clave.
- **HU-3.** Como titular o representante autorizado, quiero que la rotación no altere los datos de mi exportación ni los permisos para recibirla.

## Definiciones

- **Recifrado:** volver a proteger el mismo valor con la clave nueva. Para los documentos incluye mantener la deduplicación al cambiar el HMAC.
- **Retirada de una clave:** dejar de necesitarla en el servicio activo. El acceso excepcional para restaurar copias y el momento de su eliminación definitiva se deciden por separado (DA-3 y DA-5).

## Requisitos funcionales

- **RF-001.** CUANDO una persona autorizada inicie una rotación, EL SISTEMA comprobará que dispone del material de clave requerido para el alcance aprobado y rechazará el inicio si no puede verificarlo con los datos conservados, sin alterar esos datos. Una base sin valores que recifrar no se presentará como prueba de que la clave anterior sea correcta.
- **RF-002.** CUANDO se complete la rotación de `PLAYER_DATA_KEY`, EL SISTEMA conservará los valores originales de los documentos y fechas no nulos bajo la nueva clave y preservará los nulos, los identificadores de jugador, la edad derivada y el historial deportivo. Los otros datos cifrados se tratarán según DA-1.
- **RF-003.** CUANDO se registre o importe un documento ya existente para la misma organización, tipo y país emisor, EL SISTEMA conservará la unicidad y reutilizará al mismo jugador cuando el flujo esté disponible. La rotación no permitirá que una organización deduzca o cambie registros de otra.
- **RF-004.** MIENTRAS se permita la entrega privada de un expediente de jugador, EL SISTEMA conservará las comprobaciones de autorización, vigencia y organización de la 055, y devolverá los mismos datos protegidos al destinatario autorizado. La rotación no ampliará el acceso por ninguna otra vía.
- **RF-005.** SI la rotación se interrumpe, falla la verificación o hay valores que no se pueden descifrar, ENTONCES EL SISTEMA no declarará completada la operación ni habilitará la retirada de la clave de la que aún dependan esos valores. Permitirá recuperar o continuar la operación de acuerdo con DA-2 y DA-3, sin introducir duplicados ni reponer datos borrados.
- **RF-006.** CUANDO se solicite retirar la clave anterior del servicio activo, EL SISTEMA exigirá evidencia de que ningún dato ni operación en el alcance activo depende de ella y distinguirá esa retirada de la disposición de copias y claves custodiadas para recuperación (DA-5).

## Requisitos no funcionales

- **RNF-001 (mínimo privilegio).** La rotación no concede lectura directa a `bracket_app`, no añade privilegios para saltarse RLS al rol de aplicación y no cambia los permisos de usuarios, organizaciones ni plataforma.
- **RNF-002 (confidencialidad).** Las claves y los datos en claro no salen en logs operativos, errores, auditoría, métricas ni ficheros intermedios. El registro operativo identifica la ejecución, su resultado y los recuentos de comprobación sin datos de jugadores ni material de clave.
- **RNF-003 (integridad y compatibilidad).** No se modifica ninguna migración aplicada ni el historial deportivo. No cambian los contratos públicos ni se amplían las proyecciones; cualquier cambio de esquema respeta la constitución y se verifica sobre volúmenes nuevos y ya migrados.
- **RNF-004 (verificación).** El corte se comprueba con datos ficticios, incluidas interrupciones y una restauración aislada de las copias que se decida conservar. Una copia que no se puede restaurar no cuenta como evidencia de recuperación. El alcance de la interrupción permitida se decide en DA-2.

## Datos personales y privacidad

Intervienen la fecha completa y el número de documento; también el correo de entrega si corresponde según DA-1. Los valores se usan en claro solo dentro de la operación protegida que los necesita. No se amplía la entrega privada, no se altera la caducidad de expedientes ni se publica ningún campo adicional. Se mantienen la minimización de la proyección pública, las reglas de consentimiento de fotos y los efectos de anonimización. Las copias anteriores a la 017 se tratan como potencialmente portadoras de fechas en claro aunque la base activa ya no tenga esa columna.

## Casos límite

- Base vacía, jugador anonimizado o correo ya purgado: no se crean nuevos valores ni se intenta completar datos borrados.
- Clave incorrecta, texto cifrado no válido o HMAC que no coincide con un documento: el resultado distingue el fallo de una rotación completa sin mostrar los datos afectados.
- Mismo documento en dos organizaciones, o alta simultánea con el cambio de clave: no se cruzan organizaciones ni se crea un jugador duplicado en la misma organización.
- Expediente que vence o se revoca durante la operación: no se prolonga ni se reactiva. Una descarga autorizada que esté disponible no devuelve un documento incompleto por el cambio de clave.
- Reinicio a mitad del cambio y copia posterior al cifrado que requiere una clave anterior: se comprueba la recuperación según DA-2, DA-3 y DA-5; no se asume que basta con cambiar la configuración.

## Fuera de alcance

- Editar datos personales, modificar el cálculo de edad, ampliar el acceso ordinario a datos o corregir actas.
- Cambiar JWT, CSRF, contraseñas, secretos de firma individuales de webhooks o credenciales de infraestructura.
- Dar por aprobados un mecanismo, una ventana, una política de retirada o un plazo de retención. La compatibilidad con TOTP y webhooks como claves de cifrado separadas se decide en DA-1.

## Criterios de finalización

1. Los datos no nulos de jugador en alcance se recuperan con la protección nueva y mantienen exactamente sus valores; los nulos quedan nulos. Se acredita el tratamiento aprobado del correo de la 055 y, si corresponde, de otras claves.
2. El alta y la importación de un documento previo reutilizan su jugador; la prueba cruza dos organizaciones sin fuga y confirma que siguen sin poder leer las columnas cifradas directamente.
3. La 055 entrega los datos correctos en un expediente vigente y rechaza los casos vencidos, revocados o ajenos. No hay secretos o datos en salidas operativas.
4. Una interrupción controlada y una clave incorrecta no se notifican como éxito; se acredita la recuperación y la verificación previa a la retirada. Se valida aisladamente la recuperación de las copias conservadas según DA-5.

## Dudas abiertas

- **DA-1. [NECESITA ACLARACIÓN] Alcance de las claves.** (a) Rotar solo `PLAYER_DATA_KEY`: recifrar documentos y fechas, actualizar HMAC y tratar el correo conservado de la 055 en la misma operación; (b) rotar primero documentos, fechas y HMAC, y tratar el correo de la 055 en una fase separada manteniendo la dependencia de la clave anterior hasta resolverlo; (c) incluir también `TOTP_SECRET_KEY` y `WEBHOOK_SECRET_KEY` en la entrega, cada una con su propia rotación. **Recomendación: (a)**, porque cubre todos los usos de la clave afectada sin acoplar secretos independientes.
- **DA-2. [NECESITA ACLARACIÓN] Disponibilidad durante el corte.** (a) Ventana de mantenimiento para los flujos que leen o escriben los datos afectados; (b) rotación en caliente con lecturas y escrituras disponibles durante todo el proceso; (c) recifrado en segundo plano con una pausa breve de escrituras durante el corte final. **Recomendación: (a)**, porque reduce el riesgo de cambiar el HMAC mientras se registran jugadores.
- **DA-3. [NECESITA ACLARACIÓN] Convivencia y retirada en el servicio activo.** (a) Una sola clave activa; ambas disponibles solo durante la intervención autorizada, sin reabrir los flujos afectados hasta la verificación; (b) clave nueva para escrituras y clave anterior admitida temporalmente para valores históricos, con retirada tras verificar el recifrado; (c) mantener varias generaciones habilitadas en el servicio hasta un retiro programado, incluso después del primer recifrado. **Recomendación: (a)** junto con DA-2(a), para minimizar la exposición de la clave anterior. DA-2(b) necesita una convivencia compatible, no DA-3(a).
- **DA-4. [NECESITA ACLARACIÓN] Quién opera y cómo.** (a) Operación de infraestructura inicia una CLI restringida y sigue un runbook; (b) operación ejecuta pasos manuales revisados en un runbook, sin CLI específica; (c) operación aprueba y ejecuta mediante una tarea de infraestructura controlada, sin acceso desde Workspace ni Administración. **Recomendación: (a)**, para repetir las mismas comprobaciones sin convertir la rotación en una facultad de producto.
- **DA-5. [NECESITA ACLARACIÓN] Backups y snapshots.** (a) Inventariar y aislar copias previas a la 017 y copias cifradas que requieran claves antiguas, conservarlas solo por la retención aplicable y probar la restauración en aislamiento; (b) sustituir copias antiguas cuando esté permitido por copias nuevas verificadas y retirar las anteriores de forma controlada; (c) conservar las copias existentes sin modificarlas hasta su vencimiento, con controles reforzados, segregación y comprobación aislada previa a cualquier recuperación. Ninguna opción reintroduce la fecha en claro en el servicio ni autoriza borrar copias sujetas a retención obligatoria. **Recomendación: (a)**, porque distingue qué copia puede contener texto claro de cuál necesita una clave antigua, sin asumir que se puede eliminar de inmediato.
