# Manual de usuario — Bracket Craft

Manual operativo alineado con el comportamiento real del producto. Complementa `README.md` (técnico) y `AGENTS.md`. Las rutas públicas son `/` y `/tournaments/{id}`; el Workspace (`/workspace`) requiere sesión y organización activa.

## 1. Acceso y organización

- Inicia sesión con email/contraseña, Google o Microsoft si está disponible. Si tu cuenta no tiene una organización activa, se abre directamente el formulario de creación en `/organization`, salvo que ya tengas un destino prioritario, como una invitación. Elige el nombre y el identificador; «Ahora no» conserva la cuenta y la sesión.
- ¿Olvidaste tu contraseña? Desde el login, «¿Olvidaste tu contraseña?» lleva a `/password/forgot`. Escribe tu correo: la respuesta es siempre la misma, tengas cuenta o no. Si tu cuenta tiene contraseña recibirás un enlace válido 30 minutos y de un solo uso (pedir otro anula el anterior); si no tiene, el correo de recuperación te recuerda el proveedor vinculado. Al fijar la contraseña nueva se cierran todas tus sesiones y vuelves al login.
- Para cambiar la contraseña con sesión iniciada, abre el menú de cuenta → «Cambiar la contraseña» (`/account/password`): indica la actual y la nueva (8 a 128 caracteres, distinta de la actual). Se cierran tus demás sesiones y la actual sigue abierta. Tras recuperar o cambiar la contraseña recibirás un aviso por correo, sin enlaces.
- El Workspace (`/workspace`) solo está disponible con sesión y una organización activa validada.
- La administración global vive en `/admin` y es independiente; no edita resultados ni versiones publicadas.
- La portada y el detalle de torneo son públicos: `/` y `/tournaments/{id}`. No requieren sesión.

### Acceso y vinculación con Microsoft (F22)

- Si aparece «Continuar con Microsoft», puedes usar una cuenta laboral, educativa o personal. Al registrarte, solicita el correo de Bracket Craft y abre el enlace en el mismo navegador. Pulsa **Confirmar y crear cuenta**: abrirlo no basta. En accesos posteriores se usa la misma cuenta; si tienes TOTP, introduce el segundo factor.
- Para una cuenta existente, entra primero de la forma habitual. Abre **Privacidad → Cuenta de Microsoft**, inicia la vinculación y pide el enlace al correo registrado. En el mismo navegador y con la misma sesión, pulsa **Confirmar y vincular a mi cuenta**. Usar el mismo correo en ambos servicios no vincula cuentas automáticamente.
- Si solo usas Microsoft, abre **Privacidad → Crear una contraseña con Microsoft**, verifica Microsoft y establece la contraseña alternativa. Para desvincular, elige **Desvincular Microsoft** y acredita tu contraseña y TOTP si está activo. Se cierran las sesiones y puedes volver a entrar con la contraseña.
- Si las altas y vinculaciones se suspenden, las cuentas ya vinculadas pueden seguir entrando. Consulta el [runbook de F22](despliegue-identidad-microsoft.md) para el orden operativo **075 → 076 → 077 → worker → API → frontend**.

### Crear y cambiar de organización (F21)

- Si ya perteneces a una organización activa, abre **Cuenta → Crear otra organización** en el Workspace. Si aún debes configurar el segundo factor para entrar, encontrarás el mismo enlace en esa pantalla. No necesitas confirmar tu correo ni ser titular de la organización anterior.
- Escribe el nombre y un identificador único. Puedes usar un nombre que ya exista. Tras el alta, pasarás al Workspace de la nueva organización o a la configuración de TOTP si aún debes activarlo para ejercer el nuevo rol de titular.
- Usa **Organización activa** para volver a la anterior o seguir trabajando en la nueva. Puedes intentar crear hasta cinco veces por hora por cuenta y por IP; no hay un máximo total de organizaciones. Si no recibes confirmación, comprueba la lista antes de volver a enviar el formulario.

### Autenticación en dos pasos (spec 054)

Desde **Cuenta → Autenticación en dos pasos** (`/account/totp`), vuelve a verificar tu contraseña o tu cuenta de Google vinculada. Escanea el QR o introduce la clave manual en una aplicación autenticadora. Confirma con un código de seis dígitos y guarda los diez códigos de recuperación en un lugar seguro: solo se muestran una vez.

- Si eres propietario o administrador de una organización, o tienes un rol activo de administración o soporte de plataforma, tu rol exige un segundo factor. Puedes configurarlo sin acceder todavía al área protegida. Puedes reemplazarlo, pero no desactivarlo mientras el rol lo exija.
- Si la pantalla de configuración te pide activar el segundo factor y perteneces a varias organizaciones, usa **Organización activa** para ir al Workspace de una donde tu rol no lo exige. Esto no desbloquea la organización que sí lo exige. Si la organización elegida también lo exige, al activarlo y volver a iniciar sesión entrarás al inicio del Workspace de esa organización, no a la página que intentabas abrir en la anterior.
- Al iniciar sesión, después de la contraseña o de Google, introduce el código de tu aplicación o un código de recuperación sin usar. Si tu código TOTP ya se aceptó en el último intervalo, espera a que tu aplicación muestre uno nuevo.
- Para reemplazar, regenerar códigos o desactivar, vuelve a verificar tu primera credencial y presenta un código de la aplicación o uno de recuperación. Regenerar invalida los códigos anteriores. Activar, reemplazar o desactivar cierra **todas** las sesiones; vuelve a entrar.
- Si has perdido el dispositivo, completa el primer paso del login y selecciona **He perdido mi autenticador**. Un código de recuperación sin usar te da diez minutos para confirmar el reemplazo; el código se consume aunque canceles. Mientras no confirmes, el factor anterior se conserva. Sin un código de recuperación no hay reemplazo asistido.

### Verificación del correo (spec 053)

Abre **Cuenta → Verificación del correo**. Si tienes sesión pero no organización, también tienes acceso desde la pantalla de entrada. La página indica si la dirección registrada está pendiente o verificada, pero no permite cambiarla.

- El alta local directa solicita el primer enlace. Si tu correo sigue pendiente, pulsa **Solicitar enlace de verificación**. El acuse indica que se recibió la solicitud, no que el mensaje ya se entregó. Puedes pedir hasta tres reenvíos en 24 horas, separados por al menos cinco minutos.
- Abre el enlace más reciente (válido durante 24 horas) y pulsa **Confirmar correo**. Abrirlo no confirma nada. Si no tienes sesión, entra con la cuenta que recibió el mensaje y vuelve a abrirlo. Si el enlace no es válido o ha caducado, solicita otro desde la cuenta. Confirmar no cierra tu sesión.
- Las cuentas locales sin prueba, incluidas las altas por invitación, quedan pendientes. Una prueba vigente de Google puede verificar la dirección registrada si coincide en el alta, el acceso vinculado o la vinculación efectiva; una invitación por sí sola no la verifica.
- Con correo pendiente puedes seguir iniciando sesión y usar el Workspace, las invitaciones y la bandeja. Solo se retienen los avisos opcionales por correo; no se recuperan al confirmar. Los mensajes de verificación y recuperación de contraseña no se rigen por esas preferencias.

### Privacidad y datos personales (F19)

- En **Cuenta → Privacidad y datos personales** puedes exportar tus datos de cuenta o revisar lo que se elimina y lo que se conserva antes de borrarla. Confirma con tu credencial y, cuando corresponda, el segundo factor. Si eres el último propietario activo de una organización o administras la plataforma, no puedes completar el borrado desde esta pantalla.
- Si solo entras con Google, acredita primero la identidad vinculada y establece una contraseña local. Para desvincular Google, confirma esa contraseña y el segundo factor cuando corresponda. Al borrar la cuenta o desvincular Google vuelves al inicio de sesión.
- En **Workspace → Expedientes de jugador**, o desde la plantilla, el tramitador autorizado acredita la identidad y el mandato fuera de Bracket Craft, sin cargar copias de documentos. Puede revisar y confirmar el borrado o denegar o revocar el expediente. El borrado suprime datos prescindibles y retira el consentimiento para la foto, sin modificar actas ni resultados.
- Si pediste una exportación, el correo registrado recibe el identificador y el código de un solo uso, no los archivos. Introdúcelos en **Entrega privada de datos** (`/privacy/delivery`); no necesitas cuenta. El código vence en 24 horas y la sesión dura hasta 15 minutos, sin superar la vigencia del expediente. La revocación cancela la entrega aún no completada; no puede recuperar una copia ya descargada. Si caduca o se deniega, contacta con la organización.

Consulta los límites de exportación y conservación en la [guía operativa de F19](despliegue-datos-personales.md).

### Apariencia e idioma: preferencias sincronizadas (F23)

El selector **Tema** está junto a **Idioma**: en el grupo flotante de las vistas públicas y en la cabecera del Workspace o su menú móvil. El flotante público puede apilarse hacia arriba para no tapar contenido.

- **Oscuro** es la apariencia inicial cuando no has elegido ninguna.
- **Claro** mantiene siempre la paleta clara.
- **Sistema** sigue la apariencia clara u oscura de tu dispositivo, también cuando cambia mientras usas la aplicación.

En inglés las opciones son **Dark**, **Light** y **System**. Puedes usar el selector con el teclado. El cambio no recarga la página ni descarta tus formularios. El campo sigue verde en ambos temas y las fotos y escudos conservan su imagen original.

- **Solo este navegador.** Las vistas públicas siempre usan tus ajustes locales, incluso si has iniciado sesión. El tema local se guarda en una cookie opcional de un año; si el navegador bloquea la cookie, no se garantiza al recargar. Sin una elección local válida, se usa Oscuro y español.
- **Cuenta → Preferencias.** Puedes abrirla desde la cabecera o el menú móvil de Workspace o desde la pantalla de alta de organización, sin ser miembro. Elige los ajustes que quieras cambiar y pulsa **Guardar**. Los selectores que indican **Cuenta** guardan solo el ajuste que elijas. La cuenta no copia los ajustes locales: si has guardado solo el idioma, el tema sigue dependiendo del navegador. **Sistema** sigue el dispositivo en cada caso.
- **En otra sesión.** Fuera de las vistas públicas se muestran primero los ajustes locales; después se aplican los valores de cuenta al iniciar o restaurar sesión, recargar o reabrir. No se sincronizan en directo. Al salir vuelven a aplicarse únicamente los valores locales.
- **Si hay un error.** Cuando no se pueden cargar las preferencias de cuenta se conservan las locales. Si un guardado falla, lo que ves sigue siendo el último valor confirmado; vuelve a pulsar **Guardar** o **Reintentar**. Si la cuenta cambió, recarga antes de guardar.

La exportación privada contiene los ajustes guardados en tu cuenta, no las cookies locales. El borrado de la cuenta elimina esas preferencias sin cambiar tus ajustes locales ni el historial deportivo.

## 2. Crear un torneo

1. En `/workspace`, crea un torneo con nombre, slug y configuración inicial.
2. Un torneo se versiona: edita en borrador y publica cuando esté listo. Las versiones publicadas son inmutables.
3. El avance entre fases es manual y solo en versiones en borrador: asigna equipos a una fase desde `GET/POST/DELETE /tournaments/{id}/stages/{stage_id}/teams`.

## 3. Configurar reglas

El recorrido de configuración de un torneo en borrador sigue el orden **Reglas → Equipos y plantillas → Fases → Calendario**, con la numeración visible «01 · Reglas», «02 · Equipos», «03 · Fases» y «04 · Calendario» (el `04` vive en la pantalla de calendario y la pantalla de plantillas no lleva número). Los apartados 3 a 6 de este manual cuentan esa misma secuencia. La configuración conserva las anclas `#resumen`, `#configuracion`, `#equipos` y `#fases`; `#fases` no añade ninguna entrada al índice del torneo —la sección activa sigue siendo Configuración— y es el destino de los enlaces equipos → fases y plantillas → fases, que no escriben ningún paso en la dirección: el propio asistente de fases resuelve su paso de entrada. Seguir esos enlaces no descarta el borrador de la pestaña de ningún asistente.

- En `/workspace/tournaments/{id}` (ancla `#configuracion`) usa el asistente de reglas (`?step=`).
- Configura puntuación, desempates, disciplina (tarjetas, suspensiones), sustituciones (`max_per_team`, `max_windows`, `allow_reentry`), ventana de inscripción (`roster_lock_matchday`), minutos (`regular_time_minutes`, `extra_time_minutes`), formato de juego (`game_format`: 5v5/7v7/9v9/11v11; fija las formaciones disponibles y sus titulares, la planilla clásica sigue libre) y límites de plantilla (`min_players_per_team`/`max_players_per_team`, 0 = sin límite).
- Los minutos salen de `stage_defaults` con overrides por fase; el máximo efectivo es el reglamentario para `regular`/`walkover`/`administrative` y el de prórroga para `extra_time`/`penalties` cuando la prórroga está habilitada.
- Guardar/publicar con `walkover_score.winner <= walkover_score.loser` se rechaza (422).
- El asistente guarda el paso en la dirección (`?step=`) y los datos en el almacenamiento de sesión de la pestaña (`bc_wizard:…`). Recargar conserva; otra pestaña empieza desde el servidor.

### Cadena de avance (spec 026)

La acción principal de cada sección abre la siguiente, **solo con guardado efectivo**: guardar las reglas abre **Equipos** (ancla `#equipos`); dar de alta equipos (individual o en lote) abre el asistente de **Fases** en su paso de entrada (identificación si la versión aún no tiene fases, composición si ya las tiene, con la identificación en solo lectura); confirmar una fase abre el **Calendario**. Con error, validación pendiente, guardado parcial o acción principal deshabilitada la pantalla se queda en la sección y muestra el error como hoy. El calendario es el final de la cadena: sus acciones no encadenan a otra sección. No viaja ningún mensaje de éxito entre secciones; el resultado se lee en la lista o el control propio del destino. La recarga posterior al guardado no condiciona el salto.

### Aviso de minutos y sus controles

Si el cambio de minutos deja segmentos ya registrados o eventos del borrador fuera del máximo nuevo (spec 012, RF-035), el aviso aparece **solo cuando el guardado ya terminó con éxito**, con dos controles: **«Continuar»** (descarta el aviso y abre Equipos) y **«Quedarme»** (descarta el aviso, cancela el salto y deja editar las reglas). Ninguno guarda ni envía peticiones. Editar una regla, un guardado nuevo o fallido, un cambio de versión o de torneo, una recarga o cualquier navegación descartan el aviso y el salto sin ejecutarlo. En solo lectura no hay aviso, controles ni salto. (Spec 026, RF-015 y RF-016.)

### Límite declarado

En el modo «fase existente» con **0 equipos seleccionados** la acción principal sigue deshabilitada: no hay escritura ni salto, y el usuario continúa por el índice del torneo (resumen, configuración, calendario y plantillas; operación solo si hay un partido en contexto) o por cualquier enlace que la pantalla ya ofrezca. Es un límite explícito del recorrido, no un defecto. (Spec 026, RF-004 y ORD-7.)

## 4. Equipos y plantillas

- Equipos: asistente en `/workspace/tournaments/{id}` (ancla `#equipos`); alta individual y en lote con `stage_id`.
- Plantillas: **única** pantalla `/workspace/tournaments/{id}/rosters` (`?team=`).
  - Alta individual, importación CSV/ZIP (campos: `first_name`, `last_name`, `national_id`, `birth_date`, `dorsal_number`; `photo_filename` vincula imágenes).
  - Foto y consentimiento de imagen por jugador.
  - El consentimiento de imagen también publica ese torneo, con sus estadísticas, en la ficha pública del jugador (spec 038); retirarlo lo quita en la siguiente lectura. El aviso aparece junto al control.
  - Retiro/reactivación lógica (`PATCH …/rosters/{roster_id}/status` con `{is_active}`), sin borrar la fila.
  - El retiro es la única excepción al bloqueo por jornada; la reactivación se comporta como un alta.
  - Los límites de plantilla solo bloquean al inscribir en fase, al crear un equipo con `stage_id` y al abrir el primer segmento (409 `ROSTER_SIZE_OUT_OF_RANGE`); editar la plantilla nunca se bloquea por tamaño.
- Escudos de equipo: una imagen por equipo, compartida entre torneos, gestionada con `MANAGE_TOURNAMENTS` desde el torneo donde está inscrito. Formatos JPG/PNG/WEBP estáticos, máximo 5 MiB (compartido con fotos). `logo_url` externo es respaldo mientras no haya escudo y se retira (`null`) con la primera carga confirmada; nunca se muestra en público.

## 5. Configurar fases

- En `/workspace/tournaments/{id}` (ancla `#fases`) usa el asistente de fases. El bloque de fases es el destino de los enlaces «Ir al asistente de fases» del alta de equipos y de la pantalla de plantillas; esos enlaces no fijan ningún paso en la dirección.
- Tipos soportados: Round Robin, grupos, playoffs, Swiss (acotado: ≤64 equipos, presupuesto 50 000 evaluaciones, timeout 10 s).
- Las vueltas de liga/grupos se persisten (`schedule_legs`: 1 o 2).

### Avance automático entre fases (spec 040)

- **En el borrador**, cada fase de eliminación simple o doble muestra «Orígenes de las plazas». Indica el número de plazas y la fase de origen y pulsa «Proponer la plantilla clásica» (cruces 1.º A contra 2.º B, evitando el mismo grupo en la primera ronda; los pases libres van a los mejor clasificados). La plantilla solo rellena el formulario: edita cada plaza («N.º del grupo» o «Mejor N.º n.º X») y pulsa «Guardar orígenes y generar la llave». Si alguna plaza no es válida se marca en esa fila y no se guarda nada. «Mejores N.º» solo se admite si todos los grupos tienen el mismo tamaño. En doble eliminación solo se declaran las plazas del cuadro de ganadores.
- Una llave con orígenes no admite asignación manual, sorteo ni alta directa de equipos; «Quitar orígenes» la devuelve al modo manual (solo en borrador).
- **En la versión publicada**, «Resolución de las plazas» muestra para cada plaza el equipo que la ocuparía o el motivo del bloqueo (fase sin terminar, empate sin resolver, equipo retirado o grupos de distinto tamaño). «Confirmar y llenar la llave» llena todas las plazas a la vez y no se puede deshacer. Si la clasificación cambió desde la vista previa, la app pide revisar la nueva antes de volver a confirmar.
- El público ve «1.º del grupo A» o «Mejor 3.º n.º 1» en las plazas sin resolver, y el equipo en cuanto se confirma. Una rectificación posterior de la fase de origen abre un impacto competitivo y no cambia las plazas ya llenas.

### Cifra de composición (spec 026)

El paso de composición y el resumen de revisión muestran **un solo total** de equipos **inscritos + seleccionados** (equipos distintos), en el patrón «N de 64 equipos» mientras el total no supere 64 y el **total real** por encima de 64. La cifra no inscribe, no desinscribe ni envía ninguna petición. En el modo «fase existente» no se muestra ninguna cifra mientras la lista de inscritos no haya cargado (se ve el estado de carga del asistente); en el alta de una fase nueva aparece con los seleccionados en cuanto hay lista de equipos. `64` es el máximo **por petición de inscripción**, no un tope total de la fase: una fase puede acumular más de 64 en varias visitas. Los avisos de composición vacía, de equipos disponibles y el bloqueo por límites de plantilla no cambian. (Spec 026, RF-010 a RF-014.)
- Sortear/regenerar calendario desde `/workspace/tournaments/{id}/calendar` con confirmación antes de reemplazar.

## 6. Calendario

- `/workspace/tournaments/{id}/calendar` (`?stage=`): crear partido manualmente, sortear/regenerar (con confirmación) y listar partidos con enlace a operación.
- No se regenera el calendario al asignar/quitar equipos manualmente.
- Si dos personas sortean la misma fase a la vez, se atienden de una en una y nunca se mezclan partidos. Sin reemplazo, la segunda recibe «La fase ya tiene partidos; confirma el reemplazo para volver a sortear». Con reemplazo, en liga, grupos y eliminatorias queda el último sorteo; en Swiss la segunda recibe «el estado de la fase cambió durante el sorteo; vuelve a intentarlo».
- Un calendario generado que repetiría un código de partido o un enfrentamiento por encima de lo que permite el formato se rechaza sin guardar nada.

## 7. Operación de partido y actas

### Actualizaciones y recuperación del Workspace

Las actualizaciones privadas solo invalidan recursos cuya lectura esté autorizada
en ese momento; el detalle se vuelve a consultar por HTTP. La comprobación de
sesión periódica no concede permiso de lectura. Cambiar de organización o usuario
invalida las respuestas pendientes del contexto anterior. Una retirada confirmada
afecta a las evaluaciones posteriores, no retira lo ya recibido.

Tras publicar una rectificación, la operación y «Versiones del acta» se actualizan
sin pulsar «Actualizar». Con el editor abierto se conserva el borrador y se aplaza
la recarga del historial hasta terminar o cancelar. La conexión es de mejor
esfuerzo: al reconectar o resincronizar se reconstruye por HTTP el estado vigente,
no una lista de eventos perdidos. Si no se puede verificar la autorización se
suspenden las actualizaciones afectadas, sin convertirlas en públicas ni usar
permisos antiguos. Se mantienen los estados y el botón «Reintentar» existentes.

F8 está **implementada y aceptada** desde el 2026-11-13; R32f cerrado tras #78/T49. Esto no habilita borradores privados F1.
Los avisos de sanciones F9 permanecen en su bandeja/correo, fuera de Socket.IO.

El catálogo actual cubre cierre, actualización de partido, clasificación y sus
publicaciones rectificativas; no concede nuevas lecturas ni permisos de escritura.
Compatibilidad, despliegue coordinado y contingencia sin restaurar el broadcast:
[runbook de tiempo real](despliegue-tiempo-real-por-rol.md).

### Operación y cierre

- `/workspace/matches/{id}`: segmentos, planilla, oficiales, eventos y cierre.
- Segmentos: ventanas de tiempo con número consecutivo, `minute_start`, `minute_end` opcional y estado `active`/`completed`/`interrupted`. Crear con otro activo cierra el activo en su minuto. `GET …/operation` devuelve `next_segment` (propuesta calculada por el servidor).
- Planilla: publicar/despublicar formación táctica. Solo las publicadas son visibles públicamente.
- Guardar la planilla con formaciones publicadas: el equipo cuya alineación visible no cambia (formación y, por jugador convocado, rol y posición) conserva su publicación y su fecha; cambiar solo los minutos tampoco la retira. Si el guardado cambia la formación publicada de un equipo, o pasas a la planilla clásica, esa formación vuelve a ser privada y hay que publicarla otra vez. Antes de guardar, el Workspace pide confirmación nombrando a cada equipo afectado; si cancelas, no se guarda nada. La auditoría registra el guardado y una despublicación por cada formación retirada.
- Formaciones por modalidad: el selector solo ofrece las del formato del partido (5v5: 1-2-1, 2-1-1, 2-2; 7v7: 2-3-1, 3-2-1, 3-1-2; 9v9: 3-3-2, 3-4-1, 4-3-1; 11v11: 4-3-3, 4-4-2, 3-5-2, 4-2-3-1), con 5, 7, 9 u 11 titulares y un portero. Una formación guardada de otro formato aparece deshabilitada con un aviso: elige una del formato o la planilla clásica para guardar. Para cambiar el formato del torneo hay que despublicar antes las formaciones publicadas de otra modalidad.
- Eventos del acta (catálogo cerrado): `goal`, `own_goal`, `penalty_goal`, `yellow_card`, `red_card`, `substitution`, `foul`. `goal` admite `assist_player_id` opcional. `red_card` admite `metadata.red_card_type` (`direct_red` o `double_yellow_red`).
- Resolución prevista: un control único (`regular` por defecto) validado contra el máximo efectivo; vive en la sesión de la pestaña y se envía al crear/interrumpir segmentos y al cerrar.
- Cierre: elige resolución (`regular`, `extra_time`, `penalties`, `administrative`, `walkover`) y ganador cuando aplique. Walkover: `winner_team_id` + `reason` del catálogo (`no_show`, `withdrawal`, `insufficient_players`, `sanction`); el marcador se deriva de `walkover_score` de la fase; no exige segmento activo ni plantilla; no genera eventos ni sanciones. Resolución administrativa exige ganador y `reason` (texto libre 1..1000). Los marcadores de juego son opcionales y se ignoran si coinciden con la pareja derivada.
- La coherencia numérica del marcador (final < reglamentario, `regular` con final distinto, `penalties` sin empate, tanda igualada) es 409 de dominio.
- Una expulsión por doble amarilla exige exactamente dos amarillas previas del mismo jugador en el mismo acta; si no, 409 `DOUBLE_YELLOW_INCONSISTENT`.
- Al cerrar se crean sanciones (una por expulsión por doble amarilla, absorbiendo las amarillas), se actualiza clasificación y avance de llave, se emiten eventos al outbox. Las actas cerradas son inmutables.

### Partido en vivo (F1)

Un partido puede operarse **en vivo**: un borrador privado compartido con reloj y hechos provisionales que solo se confirma al cerrar el acta.

- **Iniciar:** desde la pantalla del partido, «Iniciar en vivo» pide confirmación expresa. Exige permiso de operación y que el partido admita apertura (versión publicada, participantes válidos).
- **Capacidades separadas:** *ver el borrador* (`VIEW_MATCH_LIVE_DRAFT`) y *operar* (`OPERATE_MATCH_LIVE`) son permisos independientes — se puede ver sin poder escribir. Dueño, administrador y operador los reciben por defecto; el árbitro accede por su asignación al partido; el observador no recibe ninguna. El cierre usa el permiso de siempre (`CLOSE_MATCH_REPORT`).
- **Reloj y hechos:** el reloj se inicia por segmento, se pausa y se reanuda; puede corregirse explícitamente. Los hechos se capturan con catálogo cerrado (gol, autogol, penal, tarjetas, sustitución, falta y penal atajado; la sustitución admite una posición de entrada opcional de la modalidad) y cada captura se confirma con acuse; también pueden corregirse o retirarse con confirmación. Si otro operador cambió el borrador, la respuesta es un conflicto explícito y hay que releer.
- **Suspensión:** «Suspender partido» congela marcador y reloj; el público sigue viendo el partido con marcador provisional y reloj detenido. «Reanudar» devuelve el estado live conservando lo aceptado.
- **Desactualización:** si la conexión se pierde, el reloj se muestra «sin conexión (estimado)» y el estado se reconstruye por HTTP al volver — no hay replay de lo perdido. Un `RESYNC` real conserva la edición abierta.
- **Revisión y cierre:** cerrar exige revisar el conjunto completo vigente («Revisar conjunto» devuelve un recibo con los hechos y resultado calculados) y luego confirmar el cierre con ese recibo. Si algo cambia tras la revisión hay que revisar de nuevo; el avance del reloj no invalida la revisión. El partido sin borrador en vivo sigue cerrándose por la vía clásica, sin revisión previa.
- **Corrección posterior:** un acta confirmada nunca se reabre desde el modo en vivo; la rectificación 033 es la única vía.

### Corregir un acta confirmada (spec 033, criterios 1–9)

1. Abre el partido confirmado en el Workspace y elige «Solicitar rectificación». Completa la propuesta, el motivo y la evidencia; quedan asociados a tu identidad, fecha y versión base. Una solicitud inválida no se guarda.
2. No puedes decidir tu propia solicitud, aunque seas owner o administrador de plataforma. No verás los botones de aprobación/rechazo.
3. Otra persona con permiso de aprobación abre «Rectificaciones», revisa vigente/propuesta/diferencias, calcula la vista previa e indica el motivo de su decisión. Excepcionalmente el owner puede autorizar a plataforma para esa solicitud: la autorización se consume al decidir y ambas auditorías registran al responsable.
4. Mientras está pendiente, rechazada o retirada se conserva el resultado vigente. Puedes retirar tu pendiente. La vista previa no guarda nada; si la base ha cambiado debes actualizar y volver a previsualizar antes de aprobar.
5. Aprobar publica una versión nueva junto con sus efectos, sin borrar ni editar el original. «Versiones del acta» permite consultar también las anteriores.
6. Clasificación, estadísticas, sanciones y avance pendiente reflejan el resultado vigente. El público ve el nuevo marcador y «Resultado rectificado · fecha», no motivo/evidencia ni responsables.
7. Ningún partido posterior comenzado o confirmado ni sus sanciones se modifica. Un impacto conserva los partidos/asignaciones afectados y bloquea solo los no comenzados. Un aprobador organizativo lo cierra con `keep_as_played` y motivo; no existe repetición ni cierre desde plataforma.
8. El solicitante recibe por correo decisión y motivo, sin evidencia. Los avisos organizativos y el correo se registran mediante outbox, con reintentos SMTP; previsualizar no envía ni conserva notificaciones.
9. Solo puedes consultar o modificar recursos de tu organización; los ajenos se comportan como inexistentes o listas vacías.

Para verificarlo en desarrollo: ejecuta el seed y después `cd frontend && pnpm exec playwright test e2e/rectification.spec.ts --project workspace`. El seed proporciona dueño y segundo aprobador (`demo.approver@bracketcraft.dev`, contraseña ficticia `Demo1234!`), sin cuentas de producción. El E2E usa sesiones independientes, API y PostgreSQL reales, y comprueba además que el solicitante no puede decidir. Consulta la [verificación por criterio](../specs/033-acta-rectificativa/verificacion.md).

### Delegación excepcional de una rectificación (API, spec 033)

En el Workspace, «Rectificaciones» abre la bandeja y la revisión. Desde un partido confirmado, «Versiones del acta» muestra el original y las versiones publicadas, y «Solicitar rectificación» abre el editor si tienes permiso. Puedes cambiar resolución, marcadores, penales y eventos (incluido su orden), con motivo y evidencia obligatorios. La solicitud no cambia el acta vigente. Mediante la API, un dueño activo puede autorizar a un administrador de plataforma activo (no soporte) a decidir una solicitud pendiente concreta, indicando su correo y el motivo. Puede revocar una autorización vigente antes de la decisión. El administrador solo accede a las solicitudes para las que está autorizado; la autorización deja de servir al revocarla, consumirla, cerrar la solicitud o perder el autorizante su condición de dueño activo. No se admite decidir una solicitud propia. La decisión se registra con el usuario real de plataforma y no le concede pertenencia permanente a la organización. Al aprobar se recalcula la clasificación y se registra si un grupo antes empatado y resuelto por sorteo ya no conserva los mismos integrantes, sin cambiar el algoritmo ni la semilla del sorteo. También se crean las sanciones nuevas y se anulan con registro las que ya no corresponden: los cumplimientos anteriores se conservan y una sanción nueva no se cumple en un partido que ya había comenzado. Las sanciones posteriores a la confirmación original no bloquean retroactivamente la rectificación; si falta la fecha histórica se conserva la comprobación anterior. La vista previa muestra los efectos sin conservar cambios. Los cambios de acumulación que afectarían a partidos posteriores confirmados solo se calculan como candidatos: no modifican sus sanciones. Las notificaciones se encolan y registran mediante la outbox; la vista previa y las decisiones están disponibles en el Workspace.

Una rectificación también revisa el avance por enlaces de ganador y perdedor. Solo sustituye automáticamente un equipo si el destino sigue programado, no tiene segmentos ni resultado confirmado, el equipo anterior llegó exclusivamente por ese enlace y el nuevo coincide con su resultado rectificado. Si hay una fase posterior ya asignada tampoco hay sustitución automática. Se conservan las asignaciones anteriores y se registra la nueva con su trazabilidad. Si no es seguro sustituir, el sistema calcula un candidato para un procedimiento de impacto competitivo con todos los partidos afectados. La vista previa no conserva ninguna sustitución.

En «Rectificaciones» filtra solicitudes por estado y torneo, y usa Anterior/Siguiente para recorrer la bandeja. Los impactos tienen su propio filtro abierto/cerrado. En la revisión puedes comparar vigente/propuesta y diferencias; otro aprobador debe calcular la vista previa antes de aprobar, e indicar el motivo de su decisión. El solicitante puede retirar una pendiente pero no decidirla. Si cambia la versión base, actualiza y vuelve a previsualizar; un conflicto invalida la vista previa. El owner ve las autorizaciones incluso después de recargar y puede concederlas o revocarlas con confirmación.

En `/admin`, «Rectificaciones autorizadas» abre `/admin/rectifications`. Solo un administrador de plataforma activo, con autorización vigente del owner para esa solicitud, puede revisar y decidir. La revisión muestra el acta vigente, propuesta, diferencias y efectos simulados; aprobar exige vista previa, motivo y confirmación. La vista previa nunca consume la autorización ni conserva cambios o auditoría; la decisión sí consume la autorización y deja las auditorías correspondientes. No puedes decidir tu propia solicitud ni cerrar impactos desde esta pantalla. Una autorización revocada o consumida deja de dar acceso.

API de plataforma: `GET /api/v1/platform/rectifications`, `GET /api/v1/platform/rectifications/{rid}` (incluye `current_version`), `GET /api/v1/platform/rectifications/{rid}/preview` y `POST /api/v1/platform/rectifications/{rid}/decision`. Los previews organizativo y de plataforma devuelven `{version,effects,expected_base_version}`; la decisión recibe `{decision,reason,expected_base_version}`. Sin autorización vigente, detalle y preview responden el mismo 404 que una solicitud inexistente.

El público ve «Resultado rectificado · fecha» en las tarjetas de partido, el modal de alineaciones y la llave. La fecha procede de `rectified_at`; no se muestran el motivo, la evidencia, responsables ni versiones anteriores. Sin rectificación no aparece la marca. Está disponible en ambos temas y en ES/EN, con texto y fecha además de cualquier estilo visual.

Contrato API de la bandeja: `GET /api/v1/rectifications` y `GET /api/v1/competitive-impacts`, para cualquier miembro, admiten `status`, `tournament_id`, `limit=25` (1–100) y `offset=0` (≥0). Respuesta `{items,total,limit,offset}`, orden por fecha e ID descendentes; un torneo ajeno o inexistente produce la misma página vacía bajo RLS. Estados: solicitudes `pending|published|rejected|withdrawn`, impactos `open|closed`; valores o parámetros no admitidos dan 422. `GET /api/v1/rectifications/{rid}/platform-authorizations` es exclusivo del owner: lista vigentes/revocadas/consumidas, y responde el mismo 404 al resto o si no existe la solicitud. Leer impactos no permite cerrarlos.

Los procedimientos de impacto se consultan en `GET /api/v1/tournaments/{id}/competitive-impacts` por cualquier miembro de la organización. Incluyen snapshots de partidos y asignaciones; una fase afectada incluye todos sus partidos y los candidatos repetidos no duplican partidos. Mientras sigan abiertos, los afectados sin segmentos ni acta confirmada no pueden abrir su primer segmento ni cerrar el acta (409 `COMPETITIVE_IMPACT_OPEN`). Los ya comenzados no se bloquean por el procedimiento. Un aprobador organizativo puede cerrarlo mediante `POST /api/v1/competitive-impacts/{pid}/close`, con `{reason}` no vacío: únicamente mantiene lo jugado y las asignaciones existentes (`keep_as_played`), deja auditoría y libera ese bloqueo. No hay repetición, cierre desde plataforma ni cambios de sanciones posteriores o actas confirmadas. Las validaciones habituales siguen aplicándose tras el cierre.

Al aprobar o rechazar una rectificación, el solicitante recibe un correo con la decisión y su motivo, sin evidencia, también cuando decide plataforma. Se encola dentro de la transacción; un fallo de SMTP no deshace la decisión, sino que deja el correo en reintento con los límites habituales del worker. Publicar también encola los avisos de partido, clasificación y rectificación exclusivamente para la organización. Cada aviso y correo se registra, y la vista previa no conserva ninguna notificación ni evento. No se añaden datos al canal público.

### Apelar o resolver una sanción (spec 034, Workspace)

- «Expedientes de sanciones» abre la bandeja privada. Consultar exige la facultad de ver expedientes: los filtros muestran pendientes o archivo por estado y tipo; el detalle separa duración original/efectiva, cumplimientos, procedencia, resoluciones y su aplicación pendiente o acreditada.
- Con facultad de presentar puedes registrar una apelación indicando el identificador de sanción, representación de jugador/equipo y su identificador, y motivo. Evidencia opcional de texto/enlaces HTTP(S), sin archivos ni caducidad. El recibo no concede acceso al expediente al presentante ni al representado. La apelación no suspende ni modifica la sanción.
- Con facultad de resolver puedes proponer anular/reducir. Otra persona debe decidir, también si actúa como plataforma. Previsualiza el expediente, elige una decisión y confirma con motivo; una propuesta pendiente no tiene efecto. Una resolución no declarativa permanece pendiente hasta una apertura posterior acreditada; no cambia partidos ya comenzados.
- Solo el autor con permiso vigente puede retirar un expediente pendiente, con motivo y evidencia opcional. Si no tiene facultad de consulta, puede hacerlo desde el recibo que acaba de obtener al presentar/proponer, sin consultar el detalle. Un cierre por rectificación permite preparar una nueva presentación vinculada, que debes completar y enviar manualmente sobre una sanción vigente; nunca reabre el expediente anterior. Una decisión es definitiva: no hay segunda instancia ni retirada después de resolver.
- El dueño puede conceder/revocar autorización F9 puntual a un administrador de plataforma activo, indicando correo y motivo. Si no puede consultar expedientes, introduce un identificador conocido para gestionar únicamente esa autorización. No reutiliza autorizaciones de rectificación 033.
- «Avisos disciplinarios» contiene avisos internos de acto/motivo/decisión, sin evidencia. Ser destinatario no concede consulta: el enlace al expediente solo aparece con facultad de lectura. Los avisos se obtienen por HTTP, no por Socket.IO.
- Preparando una alineación, el aviso privado muestra jugador y partidos pendientes. Es informativo incluso si falla su consulta: guardar y publicar siguen disponibles y la alineación nunca se modifica automáticamente. El cierre conserva la revalidación disciplinaria.

### Decisión excepcional desde plataforma (spec 034, Administración)

1. Un dueño activo concede una autorización F9 para el expediente y el administrador de plataforma concretos. No basta con una autorización de rectificación 033.
2. En `/admin`, abre «Decisión excepcional de sanciones». La bandeja solo lista expedientes con autorización F9 vigente; no ofrece presentar apelaciones ni proponer medidas.
3. Abre «Ver expediente», consulta el historial privado y pulsa «Previsualizar decisión». Elige la decisión, indica el motivo y confirma «Registrar decisión». No puedes decidir sobre un expediente que hayas presentado tú.
4. La decisión revalida la sanción y los actores y consume la autorización. Al actualizar la bandeja, el expediente ya no aparece con ese scope; para futuras actuaciones hace falta una nueva autorización válida. Una revocación o denegación durante preview/decisión retira el detalle visible. La fecha de decisión y su aplicación efectiva son hechos distintos: no modifica partidos ya comenzados.

Todo este contenido es privado. La consulta pública no muestra sanciones, expedientes, motivos, evidencia, responsables, decisiones ni cumplimientos. Las pantallas y confirmaciones están disponibles en ES/EN y tema claro/oscuro; las verificaciones y sus límites se documentan en `specs/034-apelaciones-sanciones/verificacion.md`.

### Auditoría de la organización (spec 041)

Propietarios y administradores ven «Auditoría» en el menú del Workspace. La pantalla lista, de la más reciente a la más antigua y en páginas de 50, las acciones registradas en la organización: fecha, acción, entidad afectada y responsable. Las decisiones tomadas desde plataforma aparecen como «Administración de plataforma».

1. Filtra por una o varias acciones, por responsable y por fechas (desde/hasta, ambos días incluidos, en tu hora local) y pulsa «Aplicar filtros». Los filtros quedan en la dirección de la página, así que puedes compartirla o volver a ella.
2. Pulsa la acción de una fila para abrir el detalle: muestra solo los campos previstos para esa acción, incluidos motivos y notas. Escape o «Cerrar» devuelven el foco a la fila. Una acción no catalogada se lista sin contenido.
3. Si la entidad es un partido, o un caso de sanción y puedes consultar sanciones, hay un enlace a su pantalla; en otro caso se muestra su identificador.

La auditoría es de solo lectura y no registra nuevas entradas al consultarla. Las acciones de plataforma siguen en `/admin`.

### Notificaciones (spec 046)

Todos los miembros ven «Notificaciones» en el menú del Workspace, con el número de avisos sin leer. La bandeja muestra, del más reciente al más antiguo y en páginas de 25, los avisos de tu organización activa: partidos programados (uno por generación de calendario o alta, con el número de partidos), resultado confirmado, W.O. declarado y sanción generada.

1. Cada aviso indica su tipo, la fecha, el torneo y el partido, con un enlace al partido o, si es de calendario, al calendario del torneo. Los no leídos llevan un punto.
2. Pulsa «Marcar como leído» en un aviso o «Marcar todo como leído».
3. En un aviso de sanción, el jugador, su equipo y los partidos de suspensión solo aparecen si puedes consultar sanciones; si no, ves el aviso con el torneo y el partido.
4. En «Preferencias» elige, por cada tipo, si lo recibes en la bandeja y por correo, y pulsa «Guardar preferencias». Por defecto todo llega a la bandeja y nada por correo. El correo va a la dirección de tu cuenta, en español y en inglés, nunca nombra a un jugador y enlaza a la bandeja.

Las preferencias son tuyas y de cada organización. Solo recibes avisos de hechos ocurridos mientras eras miembro. El canal de correo opcional requiere una dirección verificada; la bandeja no depende de esa verificación.

### Webhooks (spec 047)

El owner y el administrador (permiso `MANAGE_WEBHOOKS`) ven «Webhooks» en el menú del Workspace. Un webhook envía los avisos de la organización a una URL HTTPS de tu sistema, firmados para que puedas comprobar que vienen de Bracket Craft.

1. Escribe la URL de destino (`https://`, sin usuario ni contraseña) y marca los tipos de aviso: partido programado, resultado confirmado, W.O. declarado o sanción generada. Pulsa «Crear webhook». Puedes tener hasta 10.
2. Se abre un diálogo con el secreto (`whsec_…`). Cópialo y guárdalo en tu receptor: **no se volverá a mostrar**. Pulsa «Ya lo he guardado».
3. «Enviar prueba» pone en cola una entrega de prueba; «Ver entregas» muestra las últimas 50 de los 30 últimos días, con tipo, fecha, intentos, último código y estado.
4. «Editar» cambia la URL o los tipos. «Desactivar» deja de enviar y descarta las entregas pendientes; «Activar» lo reanuda. «Rotar secreto» crea un secreto nuevo (el anterior deja de valer) y lo muestra una sola vez. «Eliminar» lo borra con su historial. Desactivar, rotar y eliminar piden confirmación.

Solo se envían avisos de torneos públicos, con los datos que ya muestra la vista pública: nunca el nombre de un jugador. Si tu receptor no responde con un código 2xx, se reintenta hasta completar 6 intentos en unas 3 horas, con el mismo identificador de entrega; el webhook no se desactiva solo. Cada cambio queda en la auditoría con el dominio de la URL, sin la ruta ni el secreto. El formato de la firma está en el README.

### Exportaciones (specs 048 y 050)

Todos los miembros, también el observador, ven «Exportaciones» en el menú de cada torneo del Workspace. Cada archivo es un CSV (UTF-8, separado por comas) que se abre con los acentos correctos en las hojas de cálculo, con la cabecera en el idioma de la interfaz y las fechas en UTC. La vista pública no tiene descargas.

1. Pulsa «Descargar CSV» en el archivo que quieras. Mientras se descarga, los botones quedan deshabilitados; al terminar aparece «Descarga lista» con el nombre del archivo (tipo, torneo o partido y fecha).
2. Los datos salen de la versión publicada del torneo y del acta vigente de cada partido. Si el torneo no tiene versión publicada, el archivo trae solo la cabecera.
3. Si un archivo pasa de 10.000 filas no se genera y se muestra un aviso; nunca se descarga cortado.

| Archivo | Columnas |
|---|---|
| Clasificación | Fase, Grupo, Posición, Equipo, PJ, G, E, P, GF, GC, DG, Puntos, Juego limpio |
| Calendario | Fase, Grupo, Llave, Jornada, Fecha (UTC), Local, Visitante, Estado, Goles local, Goles visitante, Penales local, Penales visitante (el marcador solo en partidos cerrados) |
| Estadísticas de jugadores | Posición, Nombre, Apellidos, Equipo, Goles, Amarillas, Rojas, Porterías imbatidas, Partidos jugados, Minutos jugados, Posición principal, Penales atajados |
| Estadísticas de equipos | Posición, Equipo, Código, GF, GC, Porterías imbatidas, Juego limpio |
| Plantillas | Equipo, Dorsal, Nombre, Apellidos, Estado (activo/retirado), Consentimiento de imagen (sí/no) |
| Acta | Sección (resultado, oficiales, alineación, hechos), Equipo, Dorsal, Jugador, Función o tipo, Minuto, Detalle |

Cada descarga de las plantillas queda en la auditoría de la organización («Plantillas descargadas (CSV)», con el número de filas y sin nombres); las demás no se registran. Ningún archivo lleva documento, fecha de nacimiento, edad, correo ni fotos.

**Acta de un partido:** en la operación de un partido terminado o resuelto administrativamente y con el resultado confirmado aparecen «Descargar acta (CSV)» y «Descargar acta (PDF)». Tras una rectificación sale la última versión publicada. En un partido en juego, suspendido o sin confirmar los botones no aparecen.

**PDF para imprimir (spec 050):** la clasificación tiene también «Descargar PDF», junto a «Descargar CSV»; el resto de archivos solo se descargan en CSV. El PDF es A4 vertical, con la organización, el torneo (y el partido en el acta) y la fecha de generación en UTC en la cabecera, «Página n de m» y la cabecera de cada tabla repetida en cada página. Lleva los mismos datos que el CSV:

- **Clasificación:** una tabla por fase y grupo, con las mismas columnas salvo Fase y Grupo, que pasan al título de la tabla. Sin versión publicada indica «Sin clasificación todavía».
- **Acta:** bloques de Resultado, Oficiales, una Alineación por equipo y Hechos. En un W.O. aparece el motivo y no hay Hechos.

Es solo texto (sin escudos ni fotos), se puede seleccionar y copiar, y sale igual en cualquier navegador porque lo genera el servidor. Los nombres con acentos, «ñ» u otros caracteres especiales se muestran tal cual. Las descargas en PDF no quedan en la auditoría y el límite de 10.000 filas es el mismo.

### Equipo del torneo (spec 049)

Cada torneo del Workspace tiene la entrada «Equipo del torneo» en su menú. Ahí se ve quién es **operador del torneo**: en los partidos de ese torneo puede ver y operar el partido en vivo y cerrar el acta, aunque su rol en la organización no se lo permita (por ejemplo, un observador). No puede cambiar las reglas, los equipos, las plantillas, el calendario, los oficiales ni la publicación, ni resolver sanciones o rectificaciones. Sigue viendo los mismos torneos que antes.

1. Cualquier miembro ve la tabla con el nombre, el rol en la organización y el estado de cada operador; no se muestran correos.
2. El dueño y los administradores eligen un miembro activo en «Miembro que asignar» y pulsan «Asignar». Asignar dos veces a la misma persona no la duplica.
3. Si su rol en la organización ya le permite operar todos los partidos (dueño, administrador u operador), la fila avisa de que «No añade permisos».
4. «Retirar» pide confirmación. La persona deja de poder operar los partidos del torneo desde su siguiente acción, también en el partido en vivo que tenga abierto.
5. Un miembro desactivado no puede operar; si se reactiva, recupera sus asignaciones.

Cada asignación y retirada queda en la auditoría de la organización («Operador del torneo asignado» / «Operador del torneo retirado», con el nombre del miembro). La vista pública no cambia.

## 8. Consulta pública

- Portada `/` lista torneos públicos. Detalle `/tournaments/{id}` muestra fases/grupos, clasificación, partidos con alineaciones publicadas y formaciones publicadas.
- Un partido `live` muestra su marcador provisional, segmento y estado del reloj junto a sus campos habituales; un partido `suspended` aparece solo con una tarjeta mínima (equipos, marcador provisional congelado y reloj detenido o sin iniciar) — nunca dentro del bracket ni con eventos individuales. Ninguno expone protagonistas del borrador ni datos personales nuevos; al reanudar o cerrar, el partido vuelve a su lectura habitual.
- «Ver torneos» lleva directamente al listado desde la primera pantalla. El marcador fijo de portada es un ejemplo, no un partido real. Registro y documentación siguen disponibles.
- En el detalle, «Resultados», «Estadísticas» y «Equipos» enlazan a sus secciones, también sin JavaScript. El selector de fase aparece antes de la lista completa de equipos; esta conserva su propio acceso.
- Las estadísticas abren en «Torneo completo»; elegir una fase y restaurar el torneo completo es independiente del calendario. Posición y empates son los recibidos del servidor. El recuento indica filas mostradas y el criterio de orden está junto a cada tabla. En móvil se ven inicialmente Posición/Jugador/Goles o Posición/Equipos/GF; las demás métricas se alcanzan con scroll local y la identidad permanece fija. Clasificación también tiene pista y región de scroll con foco de teclado.
- Un torneo no visible responde 404 indistinguible.
- La llave permite desplazamiento horizontal local, también con teclado. Usa Final, Semifinales, Cuartos u Octavos cuando los códigos publicados identifican la ronda; en otro caso conserva «Ronda n» o una etiqueta genérica.
- Los conectores solo muestran avances inequívocos: ganador confirmado del partido anterior y participante del siguiente, también por penales o W.O. Un partido sin línea no implica eliminación ni pase libre; pendientes y participantes por definir permanecen visibles. La relación también está disponible en texto accesible y el ganador no se indica solo por color.
- «Cronología» aparece en cada partido finalizado y abre la lista ordenada de goles (incluidos penal y en propia meta), tarjetas (roja directa o por doble amarilla, según el acta) y sustituciones (sale/entra), con minuto `45+2'` y un separador por segmento cuando hay más de uno. Muestra nombre y apellido, sin dorsal, foto ni asistencias; tras una rectificación refleja la versión vigente. Un partido en juego o suspendido no tiene cronología pública y uno resuelto por walkover o resolución administrativa indica que no hubo juego. Ruta: `GET /tournaments/public/{id}/matches/{match_id}/timeline`.
- Ficha del jugador (`/players/{id}`): el nombre de un jugador enlaza a su ficha en las estadísticas y la cronología solo si su inscripción en ese torneo tiene consentimiento de imagen. La ficha muestra nombre, apellido, foto autorizada (o iniciales), totales y, por torneo autorizado de la misma organización (hasta 50, los más recientes), equipo, partidos jugados, goles, amarillas, rojas y porterías imbatidas con las cifras de las estadísticas públicas. Sin dorsal, posición, listado ni buscador. Ruta: `GET /tournaments/public/players/{player_id}`.
- Compartir (spec 043): el torneo, la cronología de un resultado final y la ficha del jugador tienen un botón «Compartir». Abre la hoja de compartir del dispositivo; si no existe, copia el enlace y lo anuncia; si tampoco se puede copiar, muestra el enlace seleccionado para copiarlo a mano. El enlace de un resultado (`/tournaments/{id}?match={match_id}`) abre la cronología de ese partido y, en redes y mensajería, muestra una imagen con los equipos y el marcador; el del torneo muestra nombre, temporada y estado. Las imágenes solo llevan texto y colores de marca, sin escudos, fotos ni estadísticas. Las fichas de jugador se pueden compartir, pero no aparecen en buscadores. Un enlace a un partido no finalizado o inexistente abre el torneo sin más. Los cambios de un resultado o de la visibilidad del torneo pueden tardar hasta 10 minutos en verse en las vistas previas.
- Estadísticas: `GET /tournaments/public/{id}/player-stats` y `GET /tournaments/public/{id}/team-stats`, con filtro opcional por fase.
- Portería imbatida: del equipo, partido disputado con cero goles recibidos (prórroga incluida, penales excluidos); del portero, identificable por `GK` en formación táctica publicada, titular del primer segmento o entrante acreditado por sustitución en formación publicada posterior, con ≥60 minutos y sin goles recibidos. Walkover y resolución administrativa no cuentan.
- Minutos, posición principal y penales atajados (spec 052): la tabla de jugadores y la ficha los muestran. Los minutos solo suman en partidos disputados con la alineación del equipo publicada; la posición principal es la línea (Portero, Defensa, Centrocampista o Delantero) con más partidos, y en empate la más reciente; «—» si no hay ninguna posición pública. En el acta (cierre clásico, partido en vivo y rectificación) se registran el penal atajado, con el portero que ataja, y la posición de quien entra en una sustitución.
- No se publican: documentos de identidad, fecha de nacimiento, edad, plantilla inscrita, asistencias, sanciones, suspensiones, motivo de walkover/resolución administrativa, `logo_url` heredado, claves de almacenamiento, datos de miembros/organizaciones.
- Las fotos solo se publican con inscripción vigente + consentimiento de imagen + foto cargada; un jugador retirado lógicamente nunca publica foto (iniciales).

## 9. Verificación

Los errores de validación de los campos aparecen debajo del control. La
verificación automática incluye el enlace explícito de los componentes UI
para evitar que un componente de error quede sin resolver y oculte el mensaje.

- Suites puras: `cd backend && pytest -q` (sin `RUN_DATABASE_TESTS`), `cd frontend && pnpm test`, `node --test` donde aplique. Se ejecutaron y pasaron según los bloques A–G de la spec 023.
- Suites opt-in (PostgreSQL): `RUN_DATABASE_TESTS=1 pytest -q` con `DATABASE_ADMIN_URL`; se declaran no ejecutadas si no hay entorno.
- E2E: `pnpm run e2e`/`e2e:test` (Docker). En esta entrega el E2E falló por setup (`session.setup.ts`, «Workspace privado» no visible tras 30 s) y se declaró no ejecutado en verde (código de salida 2), sin modificar código.
- Accesibilidad: inspección manual documentada en `docs/inspeccion-accesibilidad.md`; la accesibilidad completa (contraste, `alt` en todas las vistas, orden de foco fuera de los asistentes) se declara no ejecutada en esta entrega por falta de navegador/entorno.
- Google por redirección: no ejecutado (sin cliente OAuth real configurado); solo se verificaron email/password, sesión y creación de organización.
- `verify_worker_loop_health.sh`: no ejecutado en esta entrega (sin Docker en el runner).
- Coherencia documental: `README.md`, `AGENTS.md` y esta spec se mantienen alineados; ante divergencia gana el código y la CI.
