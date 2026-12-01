# Spec 056 — Crear y cambiar entre organizaciones (F21)

Estado: implementada y aceptada el 2026-12-01 («Acepto la 056»). Aprobada el 2026-11-30 («Apruebo la spec 056»). DA-1–DA-4 resueltas el 2026-11-30 («Todas (a)»). Plan y tareas aprobados el 2026-12-01 («Apruebo el plan y las tareas.»).

## Decisiones del usuario (2026-11-30)

El usuario respondió «Todas (a)»:

- **DA-1 = (a).** Cualquier titular con sesión válida y membresía activa en una organización activa puede crear otra, sin exigir un rol privilegiado en la anterior.
- **DA-2 = (a).** El alta adicional no exige activar el factor; se aplica la 054 antes de ejercer el nuevo rol de propietario.
- **DA-3 = (a).** Tras el alta se selecciona la organización nueva y se continúa a su Workspace o a la configuración de TOTP si procede.
- **DA-4 = (a).** Se limita la frecuencia del alta adicional por cuenta y por IP, sin cuota total de organizaciones.

## Contexto y objetivo

F21, del bloque P4, permite que una misma cuenta cree otra organización sin abandonar la que ya usa ni registrar otra cuenta. El cambio de organización existe: la 008 resolvió R32c para el producto, aunque la respuesta inicial de sesión siga indicando una sola organización por defecto. Al entrar o restaurar la sesión se obtiene la lista completa de organizaciones con membresía activa, en orden estable; se recupera la última usada si sigue en la lista. El Workspace ya ofrece un selector y la 054 permite cambiar también desde la pantalla que exige configurar el segundo factor.

La 013 permite crear una primera organización con la cuenta autenticada y asignarle el rol de propietario, pero impide usar ese alta cuando la cuenta ya tiene una organización. F21 abre el alta adicional y la integra con el cambio que ya funciona. No rediseña el inicio de sesión, el selector ni la administración global.

## Usuarios

- Titular de una cuenta activa que ya pertenece a una o varias organizaciones.
- Titular de una cuenta sin organización, cuyo alta inicial debe seguir funcionando.

## Roles y visibilidad

- **Titular autenticado:** ve sus propias organizaciones activas con membresía activa. Puede crear otra sin requerir un rol privilegiado en las anteriores; el alta no concede acceso a organizaciones ajenas.
- **Propietario de la organización nueva:** es el titular que la crea; recibe permisos solo en esa organización y se aplica la política de segundo factor de la 054.
- **Miembros de las organizaciones anteriores:** conservan membresías y permisos; no adquieren acceso a la nueva organización por compartir al creador.
- **Administración de plataforma y público:** no ganan capacidades ni campos públicos por este cambio.

## Historias de usuario

- **HU-1.** Como titular con una membresía activa, quiero crear otra organización con mi cuenta para administrarlas sin cuentas duplicadas.
- **HU-2.** Como persona con varios roles en distintas organizaciones, quiero entrar en la que elija sin mezclar permisos, datos ni notificaciones.
- **HU-3.** Como titular impedido de ejercer un rol privilegiado por el segundo factor, quiero completar su configuración o cambiar a otra organización donde pueda entrar sin perder la sesión.

## Definiciones

- **Alta adicional:** creación explícita de una organización por una cuenta que ya tiene al menos una organización activa con membresía activa. No es aceptar una invitación ni cambiar la organización activa.
- **Organización activa en la sesión:** organización elegida para las operaciones del Workspace. No otorga permisos; el acceso depende del estado de la cuenta, de la organización, de la membresía y del rol en ese destino.

## Requisitos funcionales

- **RF-001.** CUANDO un titular con sesión válida tenga al menos una membresía activa en una organización activa, EL SISTEMA ofrecerá el alta adicional con la misma cuenta, sin exigir un rol privilegiado en la organización anterior ni que el segundo factor esté activado. El alta exigirá una acción explícita y solicitará nombre e identificador de la organización.
- **RF-002.** SI la sesión no es válida, la cuenta no cumple la condición de membresía del RF-001 o se alcanza el límite de frecuencia por cuenta o por IP, ENTONCES EL SISTEMA rechazará el alta adicional sin crear organización, membresía ni rol. Los límites de frecuencia no son una cuota total de organizaciones.
- **RF-003.** CUANDO se confirme un alta válida, EL SISTEMA creará en una sola operación la organización, la membresía activa y el rol de propietario para el titular autenticado, solo en la organización nueva. No copiará datos, miembros ni permisos de las anteriores, ni cambiará sus estados o roles.
- **RF-004.** SI los datos son inválidos, el identificador ya está ocupado o falla parte del alta, ENTONCES EL SISTEMA no dejará un alta parcial, conservará la organización activa anterior si es válida e indicará cómo corregir o reintentar. Dos solicitudes concurrentes con el mismo identificador, incluso si solo difiere en mayúsculas, no crearán dos organizaciones.
- **RF-005.** CUANDO termine un alta correcta, EL SISTEMA incluirá la organización nueva en la lista del titular, confirmará el resultado y la seleccionará. Si el acceso está autorizado continuará a su Workspace; si falta activar el segundo factor, llevará al titular a la configuración de TOTP para esa organización. El titular podrá elegir después entre destinos autorizados con el selector existente.
- **RF-006.** CUANDO la persona cambie de organización o restaure la sesión, EL SISTEMA aplicará los permisos del destino, comprobará que el acceso sigue vigente y no mostrará datos ni entregará eventos privados de la organización anterior en el nuevo contexto, aunque llegue una respuesta atrasada. Sin historial válido, conservará la selección inicial en orden estable de la 008; si no existe un destino autorizado, no abrirá el Workspace.
- **RF-007.** MIENTRAS un rol de propietario o administrador, incluido el de la organización recién creada, exija configurar el segundo factor, EL SISTEMA impedirá usar el Workspace y el tiempo real privado de esa organización hasta cumplir la 054. La cuenta podrá configurar el factor o cambiar a otra organización en la que tenga acceso conforme a su rol, sin confundir los destinos.
- **RF-008.** EL SISTEMA conservará el registro local, el alta inicial explícita y opcional de la 013, el acceso por invitación y las restricciones de correo de la 053. El alta adicional no verificará el correo, no cambiará credenciales y no alterará cómo se obtiene la lista tras login local, Google o segundo factor.

## Requisitos no funcionales

- **RNF-001 (aislamiento).** La base de datos mantiene el aislamiento por organización. Ni el rol de aplicación ni la elección del cliente sustituyen la comprobación de la membresía y el rol vigentes. Ninguna organización puede leer ni modificar los datos privados de otra.
- **RNF-002 (seguridad y privacidad).** El alta conserva la protección de solicitudes autenticadas y aplica los límites de frecuencia en el servidor, con independencia de la organización seleccionada. No expone correo, estado de verificación, datos del segundo factor, sesiones ni identificadores de membresías ajenas. El nombre y el identificador se manejan con las reglas de visibilidad existentes; no se amplían las proyecciones públicas.
- **RNF-003 (accesibilidad).** Alta, errores, confirmación y selección son utilizables en ES/EN y con teclado, en temas claro y oscuro, a 390 px y en escritorio. Se comprobará que el foco permite continuar tras un error.
- **RNF-004 (compatibilidad).** Se verificará que el registro local, el acceso con Google, el alta inicial, las invitaciones y el segundo factor conservan su comportamiento. Se documentará el nuevo recorrido y se completarán los checks aplicables.

## Datos personales y privacidad

El titular ve solo los datos organizativos que el producto ya le muestra como miembro. El rol de propietario vincula la cuenta existente a la organización nueva, sin copiar su correo, credenciales ni datos de otra organización. Nada del alta modifica la visibilidad de datos personales ni añade datos a la consulta pública.

## Casos límite

- Cuenta sin organización, con una, o con varias y roles diferentes; la organización recordada se suspendió o ya no tiene membresía válida.
- Cuenta que puede operar en su organización anterior pero todavía no tiene el segundo factor exigido por el nuevo rol de propietario.
- Dos envíos con el mismo identificador o pérdida de conexión durante el alta; no deben aparecer dos organizaciones con ese identificador ni presentarse un alta no confirmada como exitosa.
- Cambio mientras hay peticiones privadas o una conexión de tiempo real de la organización anterior; no se reutilizan datos ni eventos en el destino.

## Fuera de alcance

- Registro de cuentas adicionales, cambios al modelo de identidad y rediseño del inicio de sesión, del selector o de la política de recuperación de la última organización.
- Invitar o trasladar personas, transferir propiedad, copiar o fusionar organizaciones, mover torneos entre organizaciones o modificar el histórico deportivo.
- Cambios a administración de plataforma, facturación y aprovisionamiento por lotes.

## Criterios de finalización

1. Con una cuenta que ya es miembro sin rol privilegiado, el alta adicional válida crea exactamente una organización y la relación de propietario en ella. Se prueban el rechazo sin sesión válida o sin membresía activa para el alta adicional, cada límite de frecuencia por separado, los datos inválidos, el identificador duplicado y la concurrencia (RF-001–RF-004, RNF-002).
2. La organización nueva aparece en la lista y queda seleccionada; se prueban el cambio en ambos sentidos, la reentrada con historial válido o inválido, una membresía retirada y la ausencia de datos o eventos cruzados (RF-005–RF-006, RNF-001–RNF-002).
3. Un titular sin segundo factor puede completar el alta y se le dirige a activar TOTP; se comprueba el cambio desde allí a un destino compatible y que no se abre acceso privilegiado ni tiempo real privado antes de cumplir la 054. No hay regresiones en correo, registro, Google, alta inicial ni invitaciones (RF-001, RF-005, RF-007–RF-008, RNF-004).
4. Se verifican los estados de alta y selector en ES/EN, teclado, ambos temas y móvil/escritorio; se actualiza la documentación y pasan los checks aplicables (RNF-003–RNF-004).

## Dudas abiertas

Ninguna. DA-1–DA-4 están resueltas (ver «Decisiones del usuario»).
