# Spec 055 — Borrado y exportación de datos personales y desvinculación de Google (F19)

Estado: borrador

## Contexto y objetivo

F19 del bloque P4 («Cuenta, identidad y plataforma») permite solicitar una copia o el borrado de datos personales de cuenta y de jugador, y desvincular Google de una cuenta. La spec 013 establece el acceso local y con Google, incluida la cuenta cuya única credencial es Google. La 053 verifica el control del buzón; la 054 añade TOTP y lo exige para los roles definidos. Son pruebas distintas y esta funcionalidad no las sustituye ni amplía los permisos de acceso.

La cuenta de acceso y el registro de jugador son ámbitos distintos. El registro pertenece a una organización, puede corresponder a alguien sin cuenta y puede formar parte de un acta o historial deportivo. La fecha de nacimiento y el documento de identidad se mantienen protegidos con cifrado; la foto y la ficha pública siguen sujetas al consentimiento de imagen según la 038. El objetivo es actuar sobre los datos de la persona sin revelar datos ajenos, alterar resultados ni reescribir versiones publicadas o actas confirmadas.

## Usuarios

- Titular de una cuenta local, con Google vinculado o solo-Google, con o sin organización.
- Jugador o representante autorizado, incluido el caso de un jugador sin cuenta.
- Persona autorizada de la organización que tramita solicitudes sobre sus registros de jugador (DA-1).
- Personal de plataforma que administra la operación, sin permiso implícito para exportar datos personales de terceros.

## Roles y visibilidad

- **Público:** ve solo las proyecciones públicas vigentes. No puede consultar solicitudes ni descargar exportaciones por conocer un identificador.
- **Titular de cuenta:** gestiona su propia cuenta y su vínculo con Google. Una sesión de cuenta no da acceso a un registro de jugador por coincidencia de correo, nombre, documento ni otros datos.
- **Jugador o representante:** puede solicitar el ejercicio de sus derechos según DA-1, sin adquirir permisos de Workspace. Un consentimiento de imagen no acredita identidad ni representación.
- **Miembro de organización:** no adquiere permisos para copiar, borrar o divulgar datos personales por su membresía. Quien tenga autorización de trámite opera solo sobre los registros del tenant autorizado (DA-1).
- **Plataforma:** no adquiere acceso general a datos de jugador ni a exportaciones ajenas. Cualquier intervención autorizada queda auditada y no permite modificar actas ni resultados.

## Historias de usuario

- HU-1. Como titular de una cuenta, quiero obtener una copia de mis datos de cuenta, incluso sin organización, para saber qué información se conserva sobre mí.
- HU-2. Como titular de una cuenta, quiero pedir el borrado y saber qué se eliminará y qué se conservará antes de confirmar.
- HU-3. Como jugador o representante autorizado, quiero obtener o solicitar el borrado de los datos del jugador que custodia una organización, aunque no haya cuenta asociada.
- HU-4. Como organizador, quiero tramitar las solicitudes que me corresponden sin conocer datos de otras organizaciones ni alterar resultados o actas.
- HU-5. Como titular que vinculó Google, quiero retirar ese vínculo sin perder la cuenta ni rebajar su protección.

## Definiciones

- **Datos de cuenta:** datos personales de la identidad de acceso y de su relación con la plataforma, incluidos los estados de verificación y la información propia sobre sus membresías; no comprende los registros deportivos de un jugador ni secretos de autenticación.
- **Datos de jugador:** perfil, inscripciones, identificadores personales, fecha de nacimiento, foto y consentimiento custodiados dentro de una organización. Las menciones en actas confirmadas y otro material publicado se rigen además por la inmutabilidad.
- **Borrado:** supresión de los datos del ámbito autorizado que no deban conservarse; no equivale a retiro lógico del jugador ni permite reescribir documentos inmutables. Debe distinguir las excepciones de conservación.
- **Desvinculación:** fin de la asociación entre la cuenta de Bracket Craft y la identidad de Google. No borra la cuenta de Google, ni fusiona cuentas de Bracket Craft.

## Requisitos funcionales

### Solicitud, identidad y alcance

- **RF-001.** CUANDO el titular autenticado abra la gestión de sus datos de cuenta, EL SISTEMA ofrecerá solicitar su exportación o borrado sin exigir una membresía ni una organización activa.
- **RF-002.** CUANDO se solicite actuar sobre datos de jugador, EL SISTEMA comprobará la identidad, la representación cuando aplique, el permiso de trámite y la organización conforme a DA-1, sin inferir vínculo con una cuenta ni buscar o devolver información de otros tenants.
- **RF-003.** CUANDO el titular autorice una exportación, un borrado de cuenta o una desvinculación, EL SISTEMA exigirá confirmación explícita y prueba reciente de una credencial de esa cuenta, más el segundo factor cuando ya esté activo o lo exija la política aplicable de la 054. Verificar el correo no sustituye ninguna de esas pruebas ni concede acceso a la organización.
- **RF-004.** SI la identidad, mandato o permiso no es válido o deja de serlo antes de entregar o ejecutar la solicitud, ENTONCES EL SISTEMA rechazará la operación sin entregar datos, provocar efectos parciales ni revelar si existe un registro ajeno.

### Exportación y borrado

- **RF-005.** CUANDO se autorice una exportación, EL SISTEMA entregará únicamente los datos personales del ámbito solicitado. La exportación de cuenta puede identificar las membresías propias sin incluir contenido interno de las organizaciones; la de jugador se limita a una organización y excluye datos identificables de terceros.
- **RF-006.** CUANDO se prepare y entregue una exportación, EL SISTEMA aplicará el formato y canal acordados en DA-3; comprobará la autorización de quien la recibe, impedirá su acceso público y dejará de ofrecer la copia temporal cuando caduque o se revoque el acceso.
- **RF-007.** CUANDO la persona autorizada revise una solicitud antes de confirmar el borrado, EL SISTEMA distinguirá los datos y accesos que se eliminarán de los que se conservarán y explicará el motivo de conservación. SI una dependencia impide el borrado sin dejar una organización sin responsable o sin infringir la inmutabilidad, ENTONCES EL SISTEMA indicará lo que falta resolver sin realizar un borrado parcial inadvertido.
- **RF-008.** CUANDO se ejecute el borrado de una cuenta, EL SISTEMA impedirá nuevos accesos con sus credenciales, revocará todas sus sesiones y credenciales o pruebas pendientes de esa cuenta, y no borrará registros de jugador ni datos de una organización por el mero hecho de borrar la cuenta.
- **RF-009.** CUANDO se ejecute el borrado autorizado de datos de jugador, EL SISTEMA suprimirá los datos personales prescindibles del ámbito autorizado y retirará la foto y la ficha de las superficies controladas por el producto conforme a las reglas de consentimiento. Aplicará DA-2 a las referencias que deban conservarse, sin editar ni eliminar actas confirmadas o versiones publicadas ni cambiar sus resultados.
- **RF-010.** SI se repite o coincide una solicitud de borrado sobre el mismo ámbito, ENTONCES EL SISTEMA no duplicará efectos ni restaurará datos ya suprimidos. No informará que algo fue borrado si quedó conservado por una excepción.

### Desvinculación, sesiones y trazabilidad

- **RF-011.** CUANDO el titular confirme la desvinculación con una vía de acceso alternativa válida, EL SISTEMA retirará el vínculo de Google de esa cuenta, cerrará sus sesiones e invalidará los intentos de acceso pendientes que dependan del vínculo; conservará su credencial alternativa, membresías, estado de verificación del correo y política de segundo factor.
- **RF-012.** SI Google es la única primera credencial, ENTONCES EL SISTEMA aplicará DA-4 sin dejar una cuenta activa sin vía de acceso. TOTP, los códigos de recuperación y un buzón verificado por sí solos no cuentan como credencial alternativa.
- **RF-013.** SI se intenta acceder de nuevo con la identidad desvinculada, ENTONCES EL SISTEMA no autenticará a la cuenta anterior ni la volverá a vincular por coincidencia de correo. Un vínculo posterior exige el flujo explícito y verificado de la 013.
- **RF-014.** CUANDO se tramite, complete o rechace una solicitud o se desvincule Google, EL SISTEMA registrará la acción, el ámbito, el responsable, la fecha y el resultado en la auditoría aplicable, con referencia mínima y sin guardar el contenido exportado, documentos, fechas de nacimiento, fotos ni credenciales.

## Requisitos no funcionales

- **RNF-001.** Aislamiento por organización garantizado por la base de datos; verificar con al menos dos tenants que no se puedan leer, exportar, modificar ni borrar datos ajenos, ni confundir permisos de cuenta y de organización.
- **RNF-002.** Proteger los datos sensibles en almacenamiento y durante la entrega. Las respuestas públicas, los logs, la auditoría y los avisos no contienen documentos de identidad, fechas de nacimiento, secretos ni copias de la exportación.
- **RNF-003.** La exportación o el borrado no alteran marcadores, clasificaciones ni el contenido de actas confirmadas, rectificaciones publicadas o versiones publicadas. Se comprueba su integridad antes y después.
- **RNF-004.** Los flujos afectados indican estado, confirmación, errores y recuperación en ES/EN, son operables con teclado y pasan axe en ambos temas.

## Datos personales y privacidad

- **Cuenta:** datos propios de perfil y acceso, vinculación con Google, estado del correo y membresías propias. Nunca se exportan contraseñas o sus hashes, tokens, secretos TOTP, códigos de recuperación ni credenciales de terceros.
- **Jugador:** perfil, documento, fecha de nacimiento, foto, inscripciones y consentimiento, en el ámbito comprobado. El documento y la fecha permanecen cifrados; nunca se añaden a una proyección pública. La copia privada solo incluye los datos autorizados según su alcance.
- **Historial y auditoría:** la trazabilidad mínima se conserva según su finalidad, sin copiar el contenido suprimido o exportado. Un resultado deportivo confirmado no es un canal de entrega de datos personales.
- **Consentimiento:** la solicitud y su verificación no otorgan ni reactivan consentimiento de imagen. Retirarlo no se convierte en un borrado implícito de cuenta ni en una rectificación deportiva.

## Casos límite

- **CL-1.** Titular sin organización o con varias: opera sobre su propia cuenta, sin recibir registros de jugador ni información interna de otras personas (RF-001, RF-005).
- **CL-2.** Jugador sin cuenta, menor representado, o con fichas en varias organizaciones: se comprueba la autorización para cada trámite y ámbito (RF-002, RF-004).
- **CL-3.** Solicitud sobre una foto aún publicada o un jugador citado en un acta confirmada: se retira la exposición que corresponda sin reescribir el acta ni cambiar resultados (RF-009, DA-2).
- **CL-4.** Cuenta que es única responsable de una organización: resolver la dependencia antes de borrar; el bloqueo preserva los accesos existentes (RF-007).
- **CL-5.** Exportación caducada o persona que perdió su autorización entre la solicitud y la entrega: no se descarga la copia (RF-004, RF-006).
- **CL-6.** Cuenta solo-Google, con correo verificado o TOTP activo: ninguna de esas dos pruebas sirve como primera credencial alternativa (RF-012).
- **CL-7.** Dos confirmaciones simultáneas o una sesión antigua tras el borrado o la desvinculación: no se repiten efectos ni se conserva acceso revocado (RF-008, RF-010–RF-011).

## Fuera de alcance

- Borrado de organizaciones, fusión de cuentas, nuevos proveedores o nuevos tipos de segundo factor.
- Rectificación deportiva, escritura sobre actas confirmadas o versiones publicadas y cambios en sus reglas de conservación.
- Cambios en las exportaciones deportivas de Workspace, en la matriz de acceso público o en las políticas de verificación de correo y TOTP fuera de lo necesario para estos flujos.
- Datos custodiados por servicios externos o por otras organizaciones; la desvinculación no solicita a Google el borrado de su cuenta.

## Criterios de finalización

1. Se prueban la exportación y el borrado para una cuenta con y sin organización, y para un jugador con y sin cuenta; se rechazan identidad, representación o ámbito ajenos, incluso al perder autorización después de solicitar (RF-001–RF-006, RNF-001).
2. Se valida una exportación privada con datos propios y sin secretos ni datos de terceros; no puede descargarse fuera del periodo o por otro usuario. No se amplía ninguna proyección pública (RF-005–RF-006, RNF-002).
3. Las pruebas verifican borrado autorizado, conservación informada, repetición, sesión revocada, dependencia organizativa no resuelta e integridad de actas, rectificaciones y resultados. Se verifica también la retirada de foto y ficha conforme al consentimiento (RF-007–RF-010, RNF-003).
4. Se prueban desvinculación con credencial alternativa, tratamiento de solo-Google, prevención de reasociación implícita y conservación de la política TOTP y del estado de correo. La auditoría queda verificable sin datos sensibles (RF-011–RF-014).
5. Se comprueban ES/EN, teclado y axe y se actualiza la documentación afectada al implementar. Se completan los checks aplicables, incluido E2E (RNF-004).

## Dudas abiertas

- **DA-1. [NECESITA ACLARACIÓN] ¿Quién solicita y tramita datos de jugador?** (a) Recomendada: el titular gestiona su cuenta; el jugador o representante acreditado solicita a la organización correspondiente y una persona autorizada de esa organización tramita, también si no hay cuenta. (b) Solo tramita internamente la organización ante una petición verificada fuera del producto. (c) El jugador o representante tramita en autoservicio tras una vinculación verificada por cada organización, sin coincidencias automáticas.
- **DA-2. [NECESITA ACLARACIÓN] ¿Qué se mantiene visible cuando existen referencias deportivas inmutables?** (a) Recomendada: conservar intacto el original y minimizar o anonimizar la identidad personal en proyecciones derivadas que ya puedan cambiar, sin modificar documentos publicados ni resultados. (b) Conservar las menciones históricas mínimas que ya se muestran y suprimir el perfil mutable y la imagen. (c) Conservar menciones mínimas en las pantallas internas autorizadas y ocultarlas en nuevas consultas públicas derivadas que no sean el documento publicado.
- **DA-3. [NECESITA ACLARACIÓN] ¿Qué formato y canal se usarán para la exportación?** (a) Recomendada: copia estructurada en JSON, con archivos propios autorizados si aplican, mediante descarga autenticada de disponibilidad limitada; sin adjuntos por correo. (b) Copia tabular en CSV, con archivos propios autorizados si aplican, mediante descarga autenticada. (c) Informe legible en PDF, con los archivos propios autorizados entregados por el mismo canal privado.
- **DA-4. [NECESITA ACLARACIÓN] ¿Cómo se desvincula Google cuando es la única credencial?** (a) Recomendada: bloquear la desvinculación hasta que el titular establezca y compruebe una contraseña local con su identidad de Google vigente y las verificaciones aplicables. (b) Ofrecer una transición guiada que en la misma operación verifique la identidad y configure la contraseña antes de retirar el vínculo. (c) No incorporar alta de contraseña para cuentas solo-Google en F19; permitir retirar el vínculo de esas cuentas únicamente como parte del borrado confirmado.
