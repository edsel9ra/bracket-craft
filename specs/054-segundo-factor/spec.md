# Spec 054 — Segundo factor TOTP (F18)

Estado: implementada y aceptada el 2026-11-29 («Acepto tu propuesta, por lo tanto acepto la 054»). Aprobada el 2026-11-29 («Apruebo la spec 054»). Plan y tareas aprobados el 2026-11-29 («Apruebo el plan y las tareas, empieza por T1»). DA-1–DA-4 resueltas el 2026-11-29 («Todas (a)»). Retomada el 2026-11-29 («Sigue con la siguiente función de la P4»). F18 continúa el bloque P4 de `docs/informe-funciones-adicionales.md` después de F20 (spec 053).

## Decisiones del usuario (2026-11-29)

- **DA-1 = (a).** TOTP es obligatorio para administración y soporte de plataforma y para propietarios y administradores de organización antes de ejercer esos accesos; es opcional para el resto.
- **DA-2 = (a).** Se entregan diez códigos aleatorios de un solo uso al activar el factor o regenerar el conjunto.
- **DA-3 = (a).** Google acredita solo el primer paso. Si el factor está activo, se exige el segundo paso antes de emitir sesión, tanto para cuentas vinculadas como solo-Google.
- **DA-4 = (a).** Activar, desactivar o reemplazar el factor cierra todas las sesiones, incluida la actual. Ante la pérdida del dispositivo, la primera credencial y un código de recuperación permiten iniciar el reemplazo. Sin código no hay desbloqueo automático ni recuperación asistida.

## Contexto y objetivo

Hoy se puede entrar con correo y contraseña o con Google (013); una cuenta creada solo con Google no tiene contraseña. Ambas vías dan una sesión revocable. Recuperar la contraseña (039) no inicia sesión y revoca todas las sesiones; cambiarla conserva la sesión actual y revoca las demás. La verificación del correo (053) acredita el buzón, no concede una sesión y, mientras está pendiente, solo afecta a avisos opcionales por correo. Los roles de propietario y administrador se conceden por organización; el acceso de plataforma es independiente y se audita por separado.

**Objetivo:** exigir una segunda prueba, independiente de la credencial de entrada, para proteger las cuentas con acceso administrativo. La persona configura una aplicación autenticadora y puede recuperar el acceso con su primera credencial y un código de recuperación si pierde el dispositivo. No cambian las membresías, los permisos ni lo que se publica.

## Usuarios

- Propietarios y administradores de organizaciones.
- Personal con acceso a la administración de plataforma, incluido soporte con acceso de solo lectura.
- Otros titulares de cuenta, para quienes la activación es opcional.

## Roles y visibilidad

- **Público (sin sesión):** puede iniciar sesión como hoy, pero no consultar si una cuenta existe, tiene segundo factor o tiene acceso administrativo.
- **Titular de la cuenta:** ve y gestiona únicamente el estado de su propio segundo factor. El factor pertenece a la cuenta, no a la organización activa.
- **Propietario y administrador de organización:** deben activar el factor antes de ejercer sus permisos. Ninguna organización ve ni modifica el factor o los códigos de sus miembros, ni los datos de autenticación de otra organización.
- **Administración y soporte de plataforma:** deben activar el factor antes de ejercer su acceso. El factor no concede acceso de plataforma ni permisos de escritura a soporte. La administración y su auditoría siguen separadas de las organizaciones; no se concede acceso a secretos de otras cuentas.

## Historias de usuario

- HU-1. Como administrador, quiero confirmar un código de mi aplicación al entrar para que robar mi contraseña no baste para acceder a mis funciones administrativas.
- HU-2. Como titular que entra con Google, quiero saber cómo completar la verificación sin crear una contraseña si mi cuenta no la tiene.
- HU-3. Como titular que perdió el dispositivo, quiero saber cómo recuperar el acceso sin que el correo de recuperación de contraseña se convierta en una forma de saltar el segundo factor.
- HU-4. Como titular, quiero reemplazar un dispositivo o desactivar el factor cuando esté permitido, sin dejar otras sesiones con acceso que ya no corresponda.

## Definiciones

- **TOTP:** código temporal de una sola aceptación, generado por una aplicación autenticadora a partir de un secreto de la cuenta y la hora.
- **Verificación pendiente:** prueba de la primera credencial aceptada, de vigencia limitada y ligada a la cuenta y al intento que la obtuvo. No es una sesión autenticada.
- **Código de recuperación:** credencial de reserva de un solo uso que puede acreditar el segundo factor, pero nunca sustituye la primera credencial.

## Requisitos funcionales

### Activación y gestión

- **RF-001.** CUANDO un titular elegible inicie la configuración después de volver a acreditar su primera credencial, EL SISTEMA le mostrará un QR y una clave para configurar manualmente la aplicación, solo durante esa configuración. No activará el factor hasta validar un TOTP generado con la clave nueva.
- **RF-002.** SI la configuración caduca, se cancela o recibe un código incorrecto, ENTONCES EL SISTEMA no activará el factor pendiente; si se estaba reemplazando uno activo, ese factor seguirá vigente.
- **RF-003.** MIENTRAS una cuenta de administración o soporte de plataforma, o de propietario o administrador de organización, no haya activado TOTP, EL SISTEMA le permitirá configurarlo sin concederle el acceso sujeto a esa exigencia. Esto se aplica a las cuentas existentes y al adquirir uno de esos roles, incluso en una sesión ya abierta. Para el resto de titulares la activación es opcional.
- **RF-004.** CUANDO el titular pida desactivar o reemplazar el factor, EL SISTEMA exigirá una primera credencial recién acreditada y un TOTP vigente o un código de recuperación sin usar. Para las cuentas sujetas a RF-003 permitirá reemplazar el factor, pero no desactivarlo. Al confirmar el reemplazo, invalidará el factor anterior y sus códigos de recuperación.

### Inicio de sesión

- **RF-005.** CUANDO una cuenta con factor activo presente su contraseña válida o complete una entrada válida con Google, EL SISTEMA pedirá el segundo paso sin emitir una sesión autenticada, también para cuentas solo-Google. No admitirá la verificación pendiente para leer o modificar datos privados, operar en el Workspace, entrar a la administración de plataforma ni abrir una conexión privada de tiempo real.
- **RF-006.** CUANDO se presente un TOTP válido y aún no aceptado o un código de recuperación válido sin usar para una verificación pendiente vigente, EL SISTEMA revalidará la cuenta y la prueba inicial, consumirá el intento y emitirá la sesión habitual con los permisos ya concedidos. El consumo del código de recuperación y el uso exitoso del intento serán indivisibles.
- **RF-007.** SI el código es incorrecto, caducado o ya aceptado, o si la verificación pendiente falta, caducó, ya se usó o se presenta fuera del intento de origen, ENTONCES EL SISTEMA rechazará el acceso sin emitir sesión ni distinguir la causa en el mensaje.
- **RF-008.** EL SISTEMA conservará el límite y el 401 genérico del acceso local inválido. Verificará la contraseña incluso cuando la cuenta no exista, esté desactivada o no tenga contraseña, sin revelar el estado del factor antes de validar la primera credencial.
- **RF-009.** EL SISTEMA limitará por IP y por cuenta los intentos de comprobar el segundo factor, incluso al iniciar verificaciones nuevas. Al agotar el límite responderá 429 con tiempo de espera; si no puede aplicar el límite o comprobar el factor, fallará cerrado y no emitirá sesión.
- **RF-010.** EL SISTEMA conservará la asociación explícita de cuentas de la 013: no vinculará por coincidencia de correo, no creará una contraseña para cuentas solo-Google y no emitirá una sesión al vincular una identidad. Google acredita solo el primer paso si el factor está activo, sin eludir la exigencia de activación ni alterar el destino de retorno permitido de la 013.

### Recuperación, sesiones y avisos

- **RF-011.** CUANDO se active el factor o se regenere el conjunto, EL SISTEMA generará diez códigos de recuperación aleatorios de un solo uso, los mostrará al titular solo en ese momento e invalidará el conjunto anterior, si existe. Para regenerarlo exigirá las mismas pruebas de identidad que para reemplazar el factor.
- **RF-012.** CUANDO se complete la recuperación o el cambio de contraseña (039), EL SISTEMA conservará la configuración TOTP y sus reglas de acceso y aplicará la revocación de sesiones ya establecida por la 039. Las verificaciones pendientes basadas en la contraseña anterior dejarán de servir.
- **RF-013.** CUANDO se active, desactive o sustituya un factor, EL SISTEMA cerrará todas las sesiones, incluida la actual, y denegará las conexiones privadas de esas sesiones en su siguiente revalidación. Ningún intento pendiente podrá acreditar un factor que ya no esté vigente.
- **RF-014.** CUANDO se active, desactive, sustituya o recupere un factor, o se utilice un código de recuperación, EL SISTEMA registrará fecha, identificador de cuenta y clase de acción, sin credenciales. Los eventos de autenticación de la cuenta no serán visibles en la auditoría organizacional (041).
- **RF-015.** EL SISTEMA mostrará en ES/EN, en tema claro y oscuro, el estado del factor, la configuración pendiente, los rechazos y cómo recuperar el acceso con la primera credencial y un código de recuperación. La configuración manual y la entrada del código serán utilizables solo con teclado y sin depender del QR.

- **RF-016.** EL SISTEMA mantendrá independiente la verificación de correo de la 053: la prueba del buzón no acredita TOTP ni lo recupera, y configurar o usar TOTP no cambia el estado del correo. Una dirección pendiente no añade restricciones a la configuración, al inicio de sesión o a la recuperación del segundo factor; se conserva el filtro de correo opcional de la 053.
- **RF-017.** SI el titular pierde el dispositivo, ENTONCES EL SISTEMA permitirá iniciar el reemplazo del factor tras acreditar la primera credencial y consumir un código de recuperación válido. Sin código de recuperación no permitirá desbloquear la cuenta ni desactivar el factor por esa vía, ni de forma automática ni por intervención de soporte o plataforma.

## Requisitos no funcionales

- **RNF-001 (custodia).** El secreto TOTP se protege cifrado en reposo; los códigos de recuperación se conservan solo en una forma no reversible. No se guardan secretos en el repositorio ni se aceptan valores de desarrollo por defecto fuera de desarrollo.
- **RNF-002 (concurrencia).** Dos envíos concurrentes del mismo TOTP para la misma cuenta y el mismo intervalo, del mismo código de recuperación o del mismo intento pendiente no pueden completar dos verificaciones. La activación o sustitución nunca deja dos factores vigentes.
- **RNF-003 (aislamiento).** El estado y las credenciales del factor son privados de la cuenta. Se mantienen el aislamiento por organización y RLS, la separación de plataforma y las protecciones vigentes de sesión; no se añade ningún dato al acceso público.
- **RNF-004 (accesibilidad).** Las pantallas nuevas se comprueban con teclado y axe en ambos temas, tanto en escritorio como a 390 px.

## Datos personales y privacidad

- **Datos involucrados:** identificador de cuenta, estado del factor, secreto TOTP, verificadores de códigos de recuperación y metadatos mínimos de auditoría.
- **Quién los ve:** el titular ve el estado y recibe el material de configuración o recuperación solo cuando se genera. Ni las organizaciones ni el personal de plataforma obtienen los secretos de otra cuenta.
- **Lo que no se expone:** secretos, QR, códigos de entrada y recuperación y credenciales de intentos pendientes no van en direcciones, logs, auditoría ni mensajes de error. No se exponen datos de autenticación en las vistas públicas ni en la auditoría organizacional.

## Casos límite

- **CL-1.** Correo inexistente, cuenta desactivada, solo-Google o contraseña errónea: el mismo 401 del login local, sin reto (RF-008).
- **CL-2.** Código fuera de su ventana de aceptación o presentado con una verificación pendiente ajena: no se completa el acceso. Código repetido o simultáneo: no se completa una segunda sesión (RF-007, RNF-002).
- **CL-3.** Cuenta desactivada, contraseña cambiada o factor reemplazado entre el primer paso y el segundo: el intento anterior no da acceso (RF-006, RF-012, RF-013).
- **CL-4.** Alta solo-Google o acceso con Google vinculado: Google no sustituye el segundo paso si el factor está activo ni exime de activarlo si es obligatorio. No se vincula por correo ni se pierde el destino de retorno válido de la 013 (RF-003, RF-005, RF-010).
- **CL-5.** Propietario de una organización y miembro sin privilegios de otra, o miembro de plataforma sin organización: cambiar de organización o volver a iniciar sesión por otra vía no elimina la exigencia aplicable (RF-003, RF-010).
- **CL-6.** Dispositivo perdido: se indica cómo iniciar el reemplazo con la primera credencial y un código; si se agotaron los códigos no hay desbloqueo asistido. Abandonar el reemplazo mantiene el factor vigente (RF-002, RF-011, RF-017).
- **CL-7.** Sesión anterior a una promoción, activación o sustitución: no conserva acceso que la política ya no permite (RF-003, RF-013).
- **CL-8.** Cuenta con correo pendiente o verificado: confirmar el buzón, incluso con una prueba vigente de Google admitida por la 053, no satisface el segundo paso; activar TOTP no habilita el correo opcional si el buzón sigue pendiente (RF-010, RF-016).

## Fuera de alcance

- SMS, correo como segundo factor, llaves de seguridad, passkeys y «recordar este dispositivo».
- Múltiples factores TOTP activos por cuenta y políticas configurables por organización.
- Cambios al flujo de verificación de correo de la 053 (F20), gestión de varias organizaciones (F21), nuevos proveedores de identidad (F22) y cambios en la asociación o desvinculación de Google (F19).
- Cambios a los roles, al contenido público o a la auditoría organizacional de la 041.

## Criterios de finalización

1. El titular activa el factor con un código válido; un QR no confirmado, una cancelación o un código erróneo no lo activa. Administración y soporte de plataforma y los roles de propietario y administrador de organización no ejercen esos accesos sin activación, tampoco al adquirir el rol con sesión abierta; para el resto es opcional (RF-001–RF-004).
2. El login local y el de Google, incluido solo-Google, requieren el segundo paso antes de emitir sesión cuando el factor está activo. Se prueban código válido, inválido, caducado, reutilizado y simultáneo, y el rechazo de intentos pendientes en HTTP privado y tiempo real (RF-005–RF-010, RNF-002).
3. Se comprueba la emisión de diez códigos, su uso único y la invalidación del conjunto anterior. Activar, desactivar o reemplazar cierra todas las sesiones, incluida la actual. Se prueba el reemplazo con primera credencial y código, y el rechazo sin código, sin recuperación asistida. Recuperar o cambiar la contraseña no permite eludir TOTP ni cambia la revocación de la 039. Confirmar el correo no sustituye TOTP, y TOTP no habilita avisos de correo pendientes (RF-011–RF-013, RF-016–RF-017).
4. Se verifica que el acceso público y la auditoría de otra organización no muestran datos del factor, que los secretos no aparecen en registros y que los roles de plataforma conservan sus permisos distintos (RF-014, RNF-001, RNF-003).
5. Las pantallas se prueban en ES/EN, con teclado y axe, en ambos temas. Se actualizan README, manual, AGENTS, informe y MEMORY al implementar; pasan los checks de CI aplicables, incluido E2E (RF-015, RNF-004).

## Dudas abiertas

Ninguna. DA-1–DA-4 están resueltas (ver «Decisiones del usuario»).
