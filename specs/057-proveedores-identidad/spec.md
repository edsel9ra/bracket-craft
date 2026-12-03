# Spec 057 — Proveedores de identidad y acceso (F22)

Estado: implementada y aceptada el 2026-12-02 («Acepto 057»). Spec, plan y tareas aprobados el 2026-12-01.

## Decisiones del usuario (2026-12-01)

El usuario respondió «DA-1 - DA-3  la opción es (a). Para DA-4, la opción es (c)»:

- **DA-1 = (a).** Añadir Microsoft como único proveedor nuevo. Google se mantiene sin restricción de dominio. Apple y las políticas de dominio quedan fuera de alcance.
- **DA-2 = (a).** Permitir crear una cuenta con Microsoft y vincular una identidad de Microsoft desde la sesión de una cuenta existente.
- **DA-3 = (a).** Confirmar el buzón con un enlace de Bracket Craft antes del alta o la vinculación con Microsoft, aunque Microsoft declare verificado el correo. Google conserva la 053.
- **DA-4 = (c).** Admitir cuentas de trabajo, educativas y personales de Microsoft.

## Contexto y objetivo

F22, del bloque P4, añade Microsoft como vía de acceso externo. La 013 ya permite continuar con Google, crear una cuenta sin contraseña ni organización obligatoria y vincular Google explícitamente a una cuenta local. Una identidad externa se reconoce por su identificador estable, no por el correo; una cuenta admite como máximo una identidad de cada proveedor.

Google es hoy el único proveedor externo y se habilita por despliegue. La 053 distingue autenticar al titular de verificar su buzón, la 054 aplica TOTP antes de emitir sesión cuando está activo y la 055 protege la desvinculación de Google y la conservación de una vía de entrada. F22 mantiene esas garantías al añadir Microsoft.

## Usuarios

- Persona sin cuenta o titular que quiere entrar con un proveedor habilitado.
- Titular que quiere añadir, cambiar o retirar una vía de acceso sin perder su cuenta.

## Roles y visibilidad

- **Público:** ve los métodos de acceso disponibles, nunca los vínculos de una cuenta ni su membresía.
- **Titular autenticado:** ve y gestiona solo sus propios vínculos. Usar un proveedor no concede membresía ni rol.
- **Administración de organización y de plataforma:** no adquiere acceso a los vínculos ni nuevas facultades para condicionar el acceso por el proveedor, el tenant de Microsoft o el dominio del correo.

## Historias de usuario

- **HU-1.** Como titular, quiero volver a la misma cuenta con un método admitido, sin duplicar cuenta ni perder mis organizaciones.
- **HU-2.** Como titular, quiero vincular y retirar métodos externos conscientemente, sin dejar mi cuenta sin acceso.
- **HU-3.** Como titular, quiero confirmar que controlo mi buzón antes de usar Microsoft para registrar o vincular una cuenta.

## Definiciones

- **Identidad estable de Microsoft:** par formado por el emisor/tenant validado para el tipo de cuenta y el identificador estable de esa autoridad (`sub` u `oid`, según corresponda; no son intercambiables). El mismo valor en dos emisores o tenants distintos no identifica a la misma persona. El correo y el nombre no forman parte del par.
- **Prueba de buzón con Microsoft:** confirmación explícita de un enlace de Bracket Craft enviado a la dirección exacta que se quiere registrar o, para vincular, a la dirección registrada. Un correo informado por Microsoft no sustituye esa confirmación.

## Requisitos funcionales

- **RF-001.** MIENTRAS Microsoft esté habilitado, EL SISTEMA ofrecerá acceso con cuentas de trabajo, educativas y personales de Microsoft. SI Microsoft no está habilitado, no está disponible o la persona cancela, ENTONCES EL SISTEMA no emitirá una sesión ni modificará cuentas o vínculos y ofrecerá volver a un método disponible, sin exponer datos de cuentas.
- **RF-002.** CUANDO una persona complete un intento válido con Microsoft y la identidad ya esté vinculada a una cuenta activa, EL SISTEMA resolverá esa misma cuenta por el par de identidad estable, sin reescribir el correo ni crear otra cuenta. SI el intento es inválido, caducó, se reutilizó, corresponde a otro proveedor o flujo, o la cuenta está desactivada, ENTONCES EL SISTEMA lo rechazará sin cambios de cuenta ni nueva sesión.
- **RF-003.** CUANDO una persona acredite una identidad de Microsoft no vinculada y confirme su buzón según RF-008, EL SISTEMA permitirá crear una cuenta y su vínculo en una sola operación, conservando el acceso por invitación y el alta de organización explícita y opcional de la 013. SI ya existe una cuenta con esa dirección, ENTONCES EL SISTEMA no creará otra ni vinculará por coincidencia: indicará que se utilice una vía existente y se vincule desde Cuenta sin revelar qué vías tiene la cuenta encontrada.
- **RF-004.** CUANDO el titular inicie explícitamente una vinculación de Microsoft desde Cuenta con una sesión válida, EL SISTEMA exigirá la prueba de la identidad, la confirmación del buzón registrado según RF-008 y la confirmación del titular en esa misma sesión. Impedirá que una identidad se vincule a dos cuentas o que una cuenta tenga dos vínculos con Microsoft, incluso en intentos concurrentes. No emitirá una sesión al vincular ni cambiará la dirección registrada, el TOTP, las membresías ni los roles.
- **RF-005.** CUANDO se admita el primer paso con Microsoft, EL SISTEMA aplicará la 054: con TOTP activo, no emitirá sesión hasta completar el segundo paso; cuando un rol exija activarlo, no abrirá el acceso privado de la organización hasta satisfacer esa condición. El flujo conservará un destino de retorno interno autorizado y no concederá permisos por el proveedor, por el tenant de Microsoft ni por la dirección.
- **RF-006.** CUANDO el titular confirme la desvinculación de Microsoft, EL SISTEMA exigirá una contraseña local válida y el segundo paso que corresponda según la 055, revocará sus sesiones e invalidará los intentos pendientes que dependan del vínculo. SI no existe contraseña local, ENTONCES EL SISTEMA permitirá establecerla y comprobarla mediante una prueba reciente de la identidad vinculada y los controles de la 055; hasta entonces conservará el vínculo. No lo restablecerá por coincidencia de correo. Se mantiene la desvinculación de Google de la 055.
- **RF-007.** CUANDO una cuenta dependa de Microsoft como única primera credencial, EL SISTEMA permitirá acreditar esa identidad vinculada para las acciones de segundo factor y privacidad que hoy admiten una prueba equivalente de Google, sin usar la prueba de una acción para autorizar otra ni reemplazar el segundo factor. El titular conservará sus derechos de exportación y borrado; borrar la cuenta impedirá nuevos accesos con sus vínculos.
- **RF-008.** CUANDO una persona inicie un alta o una vinculación con Microsoft, EL SISTEMA exigirá confirmar la dirección mediante un enlace de Bracket Craft para esa operación, incluso si Microsoft declara el correo verificado o la dirección ya consta como verificada. SI el enlace falta, caducó, ya se usó o corresponde a otra dirección, identidad u operación, ENTONCES EL SISTEMA no creará la cuenta ni el vínculo. La prueba de Google conserva las reglas de la 053.
- **RF-009.** EL SISTEMA conservará el registro y login locales, la recuperación de contraseña, el acceso con Google sin añadir una restricción de dominio, y las reglas de invitación, selección de organización y renovación del acceso privado. El acceso con Microsoft y la vinculación no crearán membresías ni copiarán permisos entre organizaciones.

## Requisitos no funcionales

- **RNF-001 (seguridad).** Validar la prueba de Microsoft para el emisor/tenant, el destinatario y el intento correctos, comprobando que el emisor es legítimo y corresponde al tenant y al tipo de cuenta acreditados. Limitar la frecuencia y la vigencia de los intentos de identidad y confirmación de correo; consumir cada intento una sola vez, también con solicitudes concurrentes. Rechazar por defecto si la prueba o sus controles no están disponibles y no admitir redirecciones a destinos externos aportados por el usuario.
- **RNF-002 (privacidad).** Los tokens y credenciales de Microsoft no se entregan al frontend de Bracket Craft. Los códigos de retorno y estados de intento se limitan al intercambio con el proveedor y no se propagan al destino final. Las proyecciones públicas, registros y auditorías no incluyen esos datos ni los códigos de confirmación del buzón. Los cambios de vínculos son trazables con fecha, actor, acción y resultado, sin copiar las pruebas ni datos personales innecesarios.
- **RNF-003 (aislamiento).** La base de datos garantiza el aislamiento organizativo. Se comprueba con al menos dos organizaciones que entrar con Microsoft o pertenecer a un tenant de Microsoft no permite leer ni escribir datos ajenos.
- **RNF-004 (accesibilidad).** Los controles, estados y errores propios de Bracket Craft son operables con teclado y comprensibles en ES/EN, en escritorio y móvil y en temas claro y oscuro.

## Datos personales y privacidad

- Solo se utiliza la identidad estable y la información indispensable para el acceso y la verificación del buzón. No se importan contactos, fotos ni otros datos de perfil ajenos al acceso.
- El titular ve sus propios proveedores vinculados. No se amplían las proyecciones públicas ni se comparte con otras organizaciones el correo, el tenant de Microsoft o el identificador externo.

## Casos límite

- Dos proveedores informan el mismo correo, el proveedor cambia la dirección o entrega un alias privado: no se fusionan cuentas ni se cambia la dirección registrada. Una dirección distinta o no comprobada no acredita el buzón registrado.
- Dos intentos de vinculación simultáneos para una misma identidad se resuelven sin duplicados ni cambios parciales. Una prueba de login no vale para vincular ni para confirmar una acción sensible.
- Un mismo `sub` u `oid` en dos autoridades distintas no resuelve una misma cuenta.
- Si Microsoft falla, los otros métodos y el login local siguen disponibles cuando correspondan.

## Fuera de alcance

- Apple, restricción por dominio de Google Workspace por plataforma u organización, federación genérica, sincronización de directorios y alta/baja automática de membresías.
- Fusión de cuentas, cambio de correo y rediseño del registro local, las invitaciones, la recuperación de cuenta o la administración de organizaciones.
- Revocar la cuenta del titular en el servicio externo o acceder a datos de ese servicio que no se necesiten para autenticar.

## Criterios de finalización

1. Se comprueban Microsoft habilitado y deshabilitado, las cuentas de trabajo, educativas y personales y el rechazo de un emisor/tenant inválido. Se prueban alta, vinculación, concurrencia, reentrada sin duplicados, cancelación, caducidad, reutilización y cruce de autoridades o flujos.
2. Se prueba que solo el enlace válido de Bracket Craft confirma el buzón para el alta o el vínculo con Microsoft. Se verifica el segundo paso antes de emitir sesión, la protección por rol, el retorno a invitaciones y la coexistencia con el acceso local y Google.
3. Se prueba la desvinculación con contraseña confirmada, el bloqueo sin ella, la revocación de sesiones y el uso de una prueba reciente para acciones sensibles, sin alterar membresías, TOTP ni estado del buzón.
4. Se verifican privacidad, aislamiento entre dos organizaciones y accesibilidad.

## Dudas abiertas

Ninguna. DA-1–DA-4 están resueltas (ver «Decisiones del usuario»).
