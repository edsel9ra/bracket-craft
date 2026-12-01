# Spec 057 — Proveedores de identidad y acceso (F22)

Estado: borrador — decisiones y aprobación pendientes.

## Contexto y objetivo

F22, del bloque P4, busca ampliar las opciones de acceso externo o restringir el uso de Google Workspace a dominios autorizados. La 013 ya permite continuar con Google, crear una cuenta sin contraseña ni organización obligatoria y vincular Google explícitamente a una cuenta local. Una identidad externa se reconoce por su identificador estable, no por el correo; una cuenta admite como máximo una identidad de cada proveedor.

Google es hoy el único proveedor externo y se habilita por despliegue. No hay acceso con Microsoft o Apple ni restricción de dominio de Google Workspace. La 053 distingue autenticar al titular de verificar su buzón, la 054 aplica TOTP antes de emitir sesión cuando está activo y la 055 protege la desvinculación de Google y la conservación de una vía de entrada. F22 debe mantener esas garantías. Los requisitos condicionales se aplican solo a las opciones aprobadas.

## Usuarios

- Persona sin cuenta o titular que quiere entrar con un proveedor habilitado.
- Titular que quiere añadir, cambiar o retirar una vía de acceso sin perder su cuenta.
- Responsable del acceso en la plataforma o en una organización, solo si se aprueba la restricción de dominio en ese ámbito.

## Roles y visibilidad

- **Público:** ve los métodos de acceso disponibles, nunca los vínculos de una cuenta, su membresía ni los dominios permitidos de una organización.
- **Titular autenticado:** ve y gestiona solo sus propios vínculos. Usar un proveedor o acreditar un dominio no concede membresía ni rol.
- **Propietario de organización:** solo si se elige una política por organización, gestiona la restricción de su propia organización.
- **Administración de plataforma:** solo si se elige una política global, la gestiona en el ámbito de plataforma, con auditoría; no obtiene acceso a credenciales ni datos privados de una organización.

## Historias de usuario

- **HU-1.** Como titular, quiero volver a la misma cuenta con un método admitido, sin duplicar cuenta ni perder mis organizaciones.
- **HU-2.** Como titular, quiero vincular y retirar métodos externos conscientemente, sin dejar mi cuenta sin acceso.
- **HU-3.** Como responsable de acceso, si se aprueba la restricción, quiero exigir una identidad de un dominio administrado solo en el ámbito que gestiono.

## Definiciones

- **Identidad externa:** identificador estable emitido por una autoridad admitida para un proveedor. Identificadores iguales en autoridades distintas no son la misma identidad; el correo, el nombre y sus cambios no son identificadores.
- **Prueba de buzón:** evidencia admitida por la 053 de que el titular controla la dirección. Que un proveedor informe un correo no significa que haya verificado el buzón.
- **Dominio de Google Workspace:** dominio administrado que Google acredita en la identidad validada. No se deduce del sufijo del correo, de una sugerencia de inicio ni de la declaración del usuario.

## Requisitos funcionales

- **RF-001.** MIENTRAS un proveedor y el tipo de cuenta correspondiente estén habilitados, EL SISTEMA ofrecerá su método de acceso según DA-1 y DA-4. SI no están habilitados, el proveedor no está disponible o la persona cancela, ENTONCES EL SISTEMA no emitirá una sesión ni modificará cuentas o vínculos y ofrecerá volver a un método disponible, sin exponer datos de cuentas.
- **RF-002.** CUANDO una persona complete un intento válido con una identidad ya vinculada a una cuenta activa, EL SISTEMA resolverá esa misma cuenta por la identidad estable, sin reescribir el correo ni crear otra cuenta. SI el intento es inválido, caducó, se reutilizó, corresponde a otro proveedor o flujo, o la cuenta está desactivada, ENTONCES EL SISTEMA lo rechazará sin cambios de cuenta ni nueva sesión.
- **RF-003.** CUANDO una identidad no vinculada cumpla la política de primer acceso de DA-2 y se acredite la dirección según DA-3, EL SISTEMA permitirá crear una cuenta y su vínculo en una sola operación, conservando el acceso por invitación y el alta de organización explícita y opcional de la 013. SI ya existe una cuenta con esa dirección, ENTONCES EL SISTEMA no creará otra ni vinculará por coincidencia: indicará que se utilice una vía existente y se vincule desde la cuenta sin revelar qué vías tiene la cuenta encontrada.
- **RF-004.** CUANDO el titular inicie explícitamente una vinculación desde una sesión válida, EL SISTEMA exigirá la prueba de la nueva identidad, de la dirección registrada según DA-3 y la confirmación del titular en esa misma sesión. Impedirá que una identidad se vincule a dos cuentas o que una cuenta tenga dos vínculos del mismo proveedor, incluso en intentos concurrentes. No emitirá una sesión al vincular ni cambiará la dirección registrada, el TOTP, las membresías ni los roles.
- **RF-005.** CUANDO se admita un primer paso externo, EL SISTEMA aplicará la 054: con TOTP activo, no emitirá sesión hasta completar el segundo paso; cuando un rol exija activarlo, no abrirá el acceso privado de la organización hasta satisfacer esa condición. El flujo conservará un destino de retorno interno autorizado y no concederá permisos por el proveedor, la dirección o el dominio.
- **RF-006.** CUANDO el titular confirme la desvinculación de un proveedor nuevo, EL SISTEMA exigirá una contraseña local válida y el segundo paso que corresponda según la 055, revocará sus sesiones e invalidará los intentos pendientes que dependan del vínculo. SI no existe contraseña local, ENTONCES EL SISTEMA permitirá establecerla y comprobarla mediante una prueba reciente de la identidad vinculada y los controles de la 055; hasta entonces conservará el vínculo. No lo restablecerá por coincidencia de correo. Se mantiene la desvinculación de Google de la 055.
- **RF-007.** CUANDO una cuenta dependa de un proveedor nuevo como única primera credencial, EL SISTEMA permitirá acreditar esa identidad vinculada para las acciones de segundo factor y privacidad que hoy admiten una prueba equivalente de Google, sin usar la prueba de una acción para autorizar otra ni reemplazar el segundo factor. El titular conservará sus derechos de exportación y borrado; borrar la cuenta impedirá nuevos accesos con sus vínculos.
- **RF-008.** CUANDO se apruebe y configure una restricción de dominio según DA-1, EL SISTEMA comprobará la pertenencia a un dominio permitido con una prueba vigente de Google Workspace. Si el ámbito es de plataforma, rechazará los accesos y vínculos de Google fuera de ese dominio sin afectar al login local ni a otros proveedores. Si el ámbito es de organización, exigirá la prueba para usar sus recursos privados, incluidas las sesiones y conexiones ya abiertas, también si la cuenta entró por otra vía; no cambiará la sesión de cuenta ni el acceso a otras organizaciones. En ambos ámbitos, antes de activar o endurecer la regla, EL SISTEMA advertirá al responsable si la medida deja sin acceso administrativo al ámbito gestionado e impedirá ese bloqueo.
- **RF-009.** EL SISTEMA conservará el registro y login locales, la recuperación de contraseña, el acceso con Google cuando esté habilitado y no restringido, y las reglas de invitación, selección de organización y renovación del acceso privado. Un acceso externo, un vínculo o una prueba de dominio no crearán membresías ni copiarán permisos entre organizaciones.

## Requisitos no funcionales

- **RNF-001 (seguridad).** Validar cada prueba para el emisor, el destinatario y el intento correctos; limitar frecuencia y vigencia y consumir cada intento una sola vez, también con solicitudes concurrentes. Rechazar por defecto si la prueba o sus controles no están disponibles y no admitir redirecciones a destinos externos aportados por el usuario.
- **RNF-002 (privacidad).** Los tokens y credenciales del proveedor no se entregan al frontend de Bracket Craft. Los códigos de retorno y estados de intento se limitan al intercambio con el proveedor y no se propagan al destino final. Ninguno se incluye en proyecciones públicas, registros ni auditorías. Los cambios de vínculos y de política de dominio, si aplica, son trazables en el ámbito correspondiente con fecha, actor, acción y resultado, sin copiar las pruebas ni datos personales innecesarios.
- **RNF-003 (aislamiento).** La base de datos garantiza el aislamiento organizativo. Se comprueba con al menos dos organizaciones que ni una identidad aceptada ni una política de dominio permite leer o escribir datos ajenos, y que un cambio en una organización no modifica la política de otra.
- **RNF-004 (accesibilidad).** Los controles, estados y errores propios de Bracket Craft son operables con teclado y comprensibles en ES/EN, en escritorio y móvil y en temas claro y oscuro.

## Datos personales y privacidad

- Solo se utiliza la identidad estable y la información indispensable para el acceso, la verificación del buzón y, cuando se apruebe, la decisión de dominio. No se importan contactos, fotos ni otros datos de perfil ajenos al acceso.
- El titular ve sus propios proveedores vinculados; los responsables de acceso solo ven la configuración y la auditoría autorizadas de su ámbito. No se amplían las proyecciones públicas ni se comparte con otras organizaciones el correo, el dominio acreditado o el identificador externo.

## Casos límite

- Dos proveedores informan el mismo correo, el proveedor cambia la dirección o entrega un alias privado: no se fusionan cuentas ni se cambia la dirección registrada. Una dirección distinta o no comprobada no acredita el buzón registrado.
- Dos intentos de vinculación simultáneos para una misma identidad se resuelven sin duplicados ni cambios parciales. Una prueba de login no vale para vincular ni para confirmar una acción sensible.
- Un correo con el sufijo permitido no basta si falta la prueba de dominio o pertenece a otro dominio; una coincidencia exacta no implica admitir subdominios.
- Si se restringe una organización y el titular pertenece a otras, se conserva el acceso a las demás según sus permisos. Si un proveedor falla, los otros métodos y el login local siguen disponibles cuando correspondan.

## Fuera de alcance

- Federación genérica para proveedores no aprobados, sincronización de directorios ni alta/baja automática de membresías.
- Fusión de cuentas, cambio de correo y rediseño del registro local, las invitaciones, la recuperación de cuenta o la administración de organizaciones.
- Revocar la cuenta del titular en el servicio externo o acceder a datos de ese servicio que no se necesiten para autenticar.

## Criterios de finalización

1. Se comprueban proveedor habilitado y deshabilitado, primer acceso según DA-2, vinculación explícita y concurrencia, reentrada sin duplicados, cancelación, caducidad, intento reutilizado y cruce de proveedores o flujos.
2. Se verifican las vías de correo admitidas y rechazadas, el segundo paso antes de emitir sesión, la protección por rol, el retorno a invitaciones y la coexistencia con el acceso local y Google.
3. Se prueba la desvinculación con contraseña confirmada, el bloqueo sin ella, la revocación de sesiones y el uso de una prueba reciente para acciones sensibles, sin alterar membresías, TOTP ni estado del buzón.
4. Si se aprueba una restricción, se prueban dominio permitido, ausente y no autorizado, cambios de política y ausencia de efectos fuera del ámbito. Se verifican privacidad, aislamiento y accesibilidad.

## Dudas abiertas

- **DA-1 · Alcance y ámbito.** [NECESITA ACLARACIÓN] (a) **Recomendada:** añadir Microsoft y conservar Google sin restricción de dominio; aplazar Apple y las políticas de dominio. (b) Añadir Microsoft y Apple y restringir los accesos de Google por dominio a nivel de plataforma. (c) No añadir proveedores; exigir dominio de Google Workspace por organización de forma optativa. (a) añade una vía de entrada sin acoplarla a una nueva política de acceso.
- **DA-2 · Primer acceso con proveedores nuevos.** [NECESITA ACLARACIÓN] (a) **Recomendada:** permitir crear cuenta y vincular a una existente desde su sesión, como en la 013. (b) Solo vinculación desde una sesión existente, sin registro con el proveedor nuevo. (c) Permitir alta con el proveedor nuevo solo desde una invitación vigente y mantener la vinculación desde Cuenta. (a) evita exigir una credencial previa sin introducir membresías implícitas.
- **DA-3 · Prueba de correo de proveedores nuevos.** [NECESITA ACLARACIÓN] (a) **Recomendada:** confirmar mediante un enlace de Bracket Craft antes del alta o la vinculación, independientemente del correo declarado por el proveedor. (b) Aceptar solo una prueba inequívoca de verificación del proveedor para la dirección exacta y rechazar alta o vínculo si falta. (c) Aceptar esa prueba y, si falta, confirmar mediante un enlace de Bracket Craft. (a) permite una comprobación uniforme sin presumir que todos los proveedores acreditan el buzón de la misma forma; Google conserva la 053.
- **DA-4 · Tipos de cuenta Microsoft, si entra en alcance.** [NECESITA ACLARACIÓN] (a) **Recomendada:** admitir cuentas de trabajo o educativas de organizaciones Microsoft Entra; no cuentas personales. (b) Admitir solo cuentas personales de Microsoft. (c) Admitir cuentas de trabajo, educativas y personales. (a) prioriza el acceso institucional sin ampliar inicialmente el conjunto de tipos de cuenta aceptados.
