# Spec 058 — Tema y preferencias sincronizados con la cuenta (F23)

Estado: borrador (2026-12-02). Pendiente de clarificación y aprobación.

## Contexto y objetivo

F23, del bloque P4, amplía la spec 032 para que el titular pueda recuperar sus preferencias de presentación al entrar desde otro navegador o dispositivo. Hoy se conservan únicamente en el navegador: el tema admite Oscuro, Claro o Sistema, con Oscuro por defecto; el idioma admite español o inglés, con español por defecto. Los controles ya existen en el grupo flotante fuera del Workspace y de administración, y en la cabecera o el menú de esas áreas. La sesión identifica al titular y su organización inicial si existe, pero no devuelve estas preferencias. Las preferencias de notificaciones por organización son independientes.

La 032 definió las preferencias de presentación como locales, no como atributos de cuenta u organización. F23 añade la opción de guardarlas en la propia cuenta, sin cambiar el diseño de la 032 ni convertirlas en configuración de una organización.

## Usuarios

- Visitante que personaliza la presentación en su navegador sin iniciar sesión.
- Titular que usa su cuenta en varios dispositivos, con una, varias o ninguna organización activa.

## Roles y visibilidad

- **Visitante:** puede cambiar sus preferencias locales; no puede leer ni modificar las de ninguna cuenta.
- **Titular autenticado:** puede leer y modificar únicamente sus propias preferencias de cuenta, sin depender de su membresía o rol.
- **Administración de organización y de plataforma:** conserva la capacidad de ajustar su propia presentación; no recibe acceso a las preferencias de otras personas ni puede imponerlas.

## Historias de usuario

- **HU-1.** Como titular, quiero recuperar mis preferencias en otro dispositivo para no tener que volver a configurarlas.
- **HU-2.** Como visitante, quiero poder cambiar el tema y el idioma sin crear una cuenta.
- **HU-3.** Como titular que comparte un navegador o cambia de organización, quiero que mi configuración de cuenta no se mezcle con la de otra persona ni dependa de la organización activa.

## Definiciones

- **Preferencia local:** elección de presentación de ese navegador, independiente de la cuenta. El valor por defecto no cuenta como una elección explícita.
- **Preferencia guardada en la cuenta:** elección personal confirmada, compartida entre sesiones del mismo titular con el alcance y la propagación que se acuerden.
- **Sistema:** elección de tema que sigue el esquema del dispositivo actual; no es el color que resultó en el dispositivo que guardó la elección.
- **Vistas públicas:** portada y páginas de consulta pública de torneos, accesibles sin sesión.

## Requisitos funcionales

- **RF-001.** MIENTRAS la persona no tenga una sesión válida, EL SISTEMA permitirá cambiar el tema y el idioma localmente, conservará la elección válida al volver en el mismo navegador y, si no hay un valor local válido, usará Oscuro y español respectivamente. No leerá ni escribirá preferencias de cuenta.
- **RF-002.** MIENTRAS el titular tenga una sesión válida, EL SISTEMA le permitirá consultar y cambiar en Cuenta sus preferencias sincronizables (DA-1) y distinguir qué elecciones se guardan en la cuenta y cuáles son locales. No exigirá una organización activa ni modificará membresías o permisos.
- **RF-003.** CUANDO el titular confirme una elección válida de cuenta, EL SISTEMA guardará solo los ajustes modificados, acusará recibo del guardado y aplicará el resultado en las superficies que usen las preferencias de cuenta. Cambiar de organización no cambiará esos valores ni los copiará a otra persona.
- **RF-004.** CUANDO se inicie o restaure una sesión, EL SISTEMA resolverá cada ajuste entre la preferencia guardada, la elección local y el valor por defecto conforme a DA-2, sin copiar elecciones procedentes de otra cuenta y sin bloquear el acceso si las preferencias no se pueden consultar.
- **RF-005.** CUANDO se abra una vista pública, EL SISTEMA permitirá leerla sin cuenta y sin esperar una lectura de preferencias privadas. El uso de preferencias de cuenta en estas vistas seguirá DA-3; la elección de presentación nunca cambiará el contenido público disponible.
- **RF-006.** CUANDO se guarde una preferencia de cuenta, EL SISTEMA hará que las demás sesiones del mismo titular recuperen el nuevo valor de cuenta en el momento definido en DA-4; su aplicación seguirá DA-2 y DA-3. Si se guardan ajustes distintos desde dos sesiones, ambos cambios se conservarán.
- **RF-007.** CUANDO termine, caduque o cambie la sesión, EL SISTEMA dejará de aplicar los valores de la cuenta anterior, sin convertirlos en preferencias locales. Una confirmación de guardado tardía de la sesión anterior no cambiará la presentación de la sesión nueva.
- **RF-008.** SI un valor enviado no está admitido o falla el guardado de cuenta, ENTONCES EL SISTEMA mantendrá el último valor confirmado, informará al titular y permitirá reintentar un fallo de guardado; no mostrará el cambio como sincronizado. Si falla la lectura, la presentación seguirá disponible con la elección local válida o, en su defecto, los valores por defecto.
- **RF-009.** CUANDO una persona elija el tema Sistema, EL SISTEMA seguirá la apariencia del dispositivo actual, también si esta cambia durante el uso. Si se guarda en la cuenta, se guardará la elección Sistema, no el color resuelto.
- **RF-010.** CUANDO el titular complete una exportación o un borrado de cuenta conforme a la 055, EL SISTEMA incluirá en la exportación privada las preferencias guardadas de esa cuenta o las eliminará con ella, respectivamente, sin cambiar el historial deportivo. El borrado de cuenta no alterará las preferencias locales de un navegador.

## Requisitos no funcionales

- **RNF-001 (aislamiento).** Solo una sesión válida del titular puede acceder a sus preferencias de cuenta. Comprobar con dos titulares, dos organizaciones y una sesión revocada que ni la pertenencia común ni un rol administrativo permiten consultar o cambiar preferencias ajenas.
- **RNF-002 (privacidad).** Las preferencias vinculadas a una cuenta no aparecerán en proyecciones públicas, respuestas reutilizables entre usuarios ni registros de operación. Verificar en un navegador compartido que cerrar sesión o cambiar de cuenta no muestra los valores privados de la cuenta anterior.
- **RNF-003 (accesibilidad).** Los controles, su valor seleccionado y los estados de guardado y error serán comprensibles en ES/EN, operables con teclado y legibles en Claro y Oscuro. Comprobar que no ocultan contenido o acciones a 390, 800 y 1440 px y que se conserva la disposición de la 032 fuera de la región de preferencias para un mismo tema e idioma.
- **RNF-004 (resiliencia).** Probar con el servicio de preferencias demorado o no disponible que se puede leer la portada y el detalle público de torneo y que completar el acceso no depende de ese servicio. Con una elección local válida, el primer render de una vista pública conservará esa presentación inicial.

## Datos personales y privacidad

- Los valores guardados con una cuenta forman parte de los datos personales del titular; solo se guardan los valores de presentación acordados en DA-1.
- No se registran el esquema resuelto del dispositivo, identificadores de dispositivos ni el historial de cambios de presentación. La configuración local no se incluye en la exportación privada de cuenta.
- No se añaden datos de cuenta a la portada, los torneos públicos ni otras proyecciones públicas. La personalización, si se acuerda para una visita pública con sesión, no cambia la información pública disponible.

## Casos límite

- Navegador nuevo, preferencia local inválida o cuenta que aún no tiene ninguna elección guardada: se aplica DA-2 por ajuste; los controles siguen disponibles.
- La cuenta guarda Sistema y se usa en dos dispositivos con esquema distinto: cada dispositivo mantiene su propia apariencia resuelta.
- Dos sesiones guardan el mismo ajuste: el valor vigente es el último que el sistema confirma como guardado para ese ajuste; su propagación sigue DA-4.
- Dos cuentas se alternan en un navegador: no se arrastran cambios de cuenta, incluso si queda un guardado en curso al cerrar sesión.
- Un titular sin organización conserva la posibilidad de gestionar sus preferencias; cambiar entre organizaciones no restaura ni reinicia ninguna elección de cuenta.

## Fuera de alcance

- Plantillas o preferencias por organización, marca de torneos, nuevos temas o idiomas, y rediseño de los controles de la 032.
- Preferencias de avisos y canales de entrega, estado de navegación, filtros y datos deportivos.
- Cambios de login, TOTP, acceso a Workspace, membresías, permisos o contenido público de torneos.

## Criterios de finalización

- Un titular guarda los ajustes acordados y los recupera en un segundo navegador según DA-1, DA-2 y DA-4, también sin organización activa. Cambiar de organización no cambia sus elecciones.
- Se comprueban inicio de sesión con valores en conflicto, primera entrada sin valores guardados, cierre y cambio de cuenta, guardado concurrente y lectura o escritura fallidas.
- Se comprueba la navegación pública sin sesión, con sesión conforme a DA-3, y con el servicio privado no disponible; el contenido público no cambia.
- Se verifica aislamiento entre cuentas, accesibilidad de los controles y exportación y borrado de las preferencias guardadas.

## Dudas abiertas

- **DA-1 [NECESITA ACLARACIÓN] — Alcance: ¿qué preferencias se sincronizan?**
  - **(a) Recomendada:** tema (Oscuro, Claro, Sistema) e idioma (ES, EN); ninguna otra preferencia.
  - **(b):** solo tema; el idioma sigue siendo local.
  - **(c):** solo idioma; el tema sigue siendo local.
- **DA-2 [NECESITA ACLARACIÓN] — Al iniciar sesión, ¿qué valor gana si difieren el navegador y la cuenta?**
  - **(a) Recomendada:** la cuenta gana por ajuste; si no tiene valor guardado, se usa la elección local o el valor por defecto sin copiarla hasta que el titular la guarde explícitamente.
  - **(b):** la cuenta gana; si no tiene valor guardado, se usa el valor por defecto al estar autenticado, sin adoptar la elección local.
  - **(c):** se usa la elección local explícita, si existe, en esa sesión sin sobrescribir la cuenta; si no hay elección local, se usa la cuenta y, por último, el valor por defecto.
- **DA-3 [NECESITA ACLARACIÓN] — ¿Cómo se personaliza una vista pública?**
  - **(a) Recomendada:** la presentación y los controles públicos son siempre locales, incluso con sesión; las preferencias de cuenta se aplican fuera de esas vistas cuando se conoce la sesión.
  - **(b):** los visitantes usan ajustes locales; con sesión ya reconocida se aplican preferencias de cuenta después de mostrar la vista, pero los cambios de cuenta se hacen solo desde Cuenta. El selector público indica qué presentación se está usando y no guarda en la cuenta.
  - **(c):** como (b), pero el titular puede guardar un cambio en la cuenta también desde el selector público, con una acción explícita distinta de cambiar solo ese navegador.
- **DA-4 [NECESITA ACLARACIÓN] — ¿Cuándo se reflejan los cambios en otras sesiones del mismo titular?**
  - **(a) Recomendada:** al volver a iniciar sesión, recargar o reabrir la aplicación; una pestaña que sigue abierta no se actualiza en directo.
  - **(b):** como (a) y también cuando una pestaña abierta vuelve a primer plano.
  - **(c):** también se reflejan en las pestañas activas conectadas dentro de los 5 segundos siguientes a la confirmación; para las sesiones sin conexión rige (a).
