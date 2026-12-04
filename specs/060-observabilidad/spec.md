# Spec 060 — Observabilidad de la plataforma y el worker

Estado: borrador.

## Contexto y objetivo

El [informe de funciones adicionales](../../docs/informe-funciones-adicionales.md#4-deuda-técnica-que-conviene-programar-junto-a-estas-funciones) deja abiertas las métricas y alertas del worker. El latido ayuda a detectar un bucle bloqueado, pero no distingue una cola inactiva de un problema al reclamar, reintentar o entregar trabajos. Operación necesita detectar y localizar degradaciones de la API, el worker, el tiempo real y sus dependencias sin consultar datos de usuarios u organizaciones.

### Punto de partida verificado en `main`

1. **Logs HTTP.** Compose desactiva el access log de Uvicorn en [desarrollo](../../docker-compose.yml) y [producción](../../docker-compose.production.yml). En su lugar, el [middleware de la API](../../backend/app/main.py) emite un registro a nivel INFO con método, ruta y estado; el [formateador](../../backend/app/core/access_log.py) excluye consulta y fragmento, pero la ruta es la solicitada, no una plantilla sin identificadores. No mide la duración. Estos registros y los de errores operativos no forman un sistema de métricas y alertas.
2. **Health y dependencias.** La [API](../../backend/app/main.py) ofrece `/health` para vida y `/health/ready` (también `/ready`) para disponibilidad: consulta PostgreSQL y hace `PING` a Redis, con 503 si falla alguno. El estado del web se comprueba con `/health.txt`, un recurso estático. No son series históricas ni miden fallos o latencias bajo carga.
3. **Supervisión del worker.** El [bucle de outbox](../../backend/app/workers/outbox.py) publica un [latido](../../backend/app/workers/heartbeat.py) con cadencia de 10 s; Compose lo considera caducado a los 90 s. Un bucle que sigue girando y reintentando puede mantenerse sano aun con dependencias caídas. La [sonda de la 011](../../infra/scripts/verify_worker_loop_health.sh) comprueba la transición al congelar/reanudar el bucle y que se procese un evento sintético; solo se ejecuta en desarrollo/local y no es monitorización continua. [009](../009-invitaciones-y-salud-del-worker/spec.md) y [011](../011-cierre-huecos-verificacion/spec.md) dejaron las métricas y alertas fuera.
4. **Outbox y entregas.** El [worker](../../backend/app/workers/outbox.py) procesa el outbox, correos y webhooks, y ejecuta limpieza de privacidad. El outbox conserva estados, intentos y marcas de disponibilidad y bloqueo; sus [funciones de reclamación](../../infra/postgres/migrations/068_webhooks.sql) distinguen trabajos reclamables, programados y bloqueos vencidos. Hay logs de fallos y [recuentos de purga](../../backend/app/workers/retention.py), pero el healthcheck no informa si se acumulan trabajos ni si su efecto se completó. Por ejemplo, un webhook con resultado terminal no entregado puede quedar como `processed` en la cola.
5. **Socket.IO y stack.** Cada proceso API lee el stream de Redis para sus propios clientes; el relay reintenta ante error y emite `RESYNC` al detectar huecos, sin confirmar recepción por el cliente ([004](../004-outbox-tiempo-real/spec.md), [código del relay](../../backend/app/main.py)). En el repositorio no hay endpoint de métricas, colector, paneles ni reglas de alertas configurados para estas señales. Esto no acredita ni descarta herramientas externas de Operación.

## Usuarios

- Operación de infraestructura y personal de guardia que verifica el servicio y responde a incidencias.
- Desarrollo y QA, que reproducen degradaciones con datos sintéticos en entornos no productivos.

## Roles y visibilidad

- **Operación autorizada:** puede consultar señales agregadas y recibir alertas del entorno a su cargo.
- **Colector autorizado, si se adopta:** solo puede obtener las señales operativas previstas; no accede a datos de negocio.
- **Público, miembros y administradores de organizaciones, y administradores de plataforma:** sus roles de producto no conceden acceso a la telemetría. No se amplían proyecciones públicas ni permisos por organización.

## Historias de usuario

- **HU-1.** Como personal de guardia, quiero distinguir un worker detenido, un atraso de cola y una dependencia degradada para intervenir en el componente correcto.
- **HU-2.** Como responsable de Operación, quiero saber si hay errores HTTP, fallos de entrega o cortes del tiempo real sin identificar a las personas afectadas.
- **HU-3.** Como responsable de QA, quiero reproducir una degradación y su recuperación para comprobar que la alerta es útil antes del despliegue.

## Definiciones

- **Trabajo elegible:** trabajo que se puede reclamar en ese momento. Un reintento con espera aún vigente no cuenta como atraso elegible.
- **Antigüedad del atraso:** tiempo desde que el trabajo elegible más antiguo quedó disponible. Una cola vacía no tiene atraso.
- **Fallo terminal:** resultado no exitoso sin nuevo intento programado; no se deduce solo del estado técnico de la fila.
- **Señal ausente:** observación no disponible o caducada. Es distinta de un valor válido igual a cero.

## Requisitos funcionales

- **RF-001.** CUANDO la API atienda una petición HTTP, EL SISTEMA registrará el volumen, resultado y distribución de duraciones por método y plantilla de ruta o categoría acotada equivalente. Las peticiones sin ruta reconocida tendrán una categoría fija, no la URL recibida.
- **RF-002.** MIENTRAS el worker esté desplegado, EL SISTEMA permitirá observar la frescura del latido por instancia y, por clase controlada de trabajo en las colas incluidas según DA-1, el número elegible, la antigüedad del atraso y el número en curso. Distinguirá cola vacía, trabajos diferidos y ausencia de observación.
- **RF-003.** CUANDO el worker termine un intento de trabajo de una clase incluida según DA-1, EL SISTEMA registrará su duración y distinguirá éxito, reintento y fallo terminal. Completar la fila o publicar en el stream no contará como entrega al destinatario; cuando un trabajo tenga resultado de entrega propio, lo observará por separado.
- **RF-004.** CUANDO Socket.IO acepte, rechace o cierre una conexión, o el relay falle al leer el stream o emita `RESYNC`, EL SISTEMA registrará el resultado agregado por categoría fija y permitirá observar el número de conexiones activas. La emisión del servidor no se presentará como prueba de recepción por el navegador.
- **RF-005.** CUANDO se compruebe la disponibilidad de PostgreSQL o Redis, EL SISTEMA registrará resultado y duración por dependencia y permitirá distinguir indisponibilidad, saturación del pool PostgreSQL y ausencia de datos, sin alterar la respuesta de readiness.
- **RF-006.** MIENTRAS haya telemetría disponible, EL SISTEMA la ofrecerá únicamente al personal o al colector autorizado por el medio aprobado en DA-2, con unidades y significado documentados. Permitirá distinguir señales de cada instancia y obtener un agregado del despliegue sin contar una misma cola compartida por cada réplica.
- **RF-007.** CUANDO se cumplan las condiciones y ventanas aprobadas para worker sin latido vigente, atraso persistente o fallos terminales de entrega, indisponibilidad de dependencias, degradación sostenida de HTTP o del relay, o pérdida de la propia señal, EL SISTEMA notificará al destino autorizado. Cada alerta identificará entorno, componente, condición y referencia de actuación, sin datos personales.
- **RF-008.** MIENTRAS persista una condición de alerta, EL SISTEMA agrupará sus repeticiones como una sola incidencia activa según la política aprobada. CUANDO la condición se recupere con datos válidos, EL SISTEMA comunicará su resolución; la falta de muestras no contará como recuperación.

## Requisitos no funcionales

- **RNF-001 (privacidad y cardinalidad).** Usar solo dimensiones de catálogo acotado, como servicio, entorno, clase de trabajo y resultado. Métricas, nuevas salidas de telemetría y alertas no incluyen datos personales, IP, URL completa, parámetros, identificadores de usuario, organización, sesión, socket o evento, payloads, texto libre de excepciones, cookies, tokens ni secretos. Una instancia operativa solo se identifica si su etiqueta es de cardinalidad controlada.
- **RNF-002 (aislamiento y mínimo privilegio).** La recolección no concede acceso a filas tenant ni amplía permisos de aplicación, no usa un rol con `BYPASSRLS` en API o worker y no añade rutas públicas de telemetría. La retención y el acceso a los agregados quedan bajo control de Operación según la decisión aprobada.
- **RNF-003 (impacto acotado).** No añadir espera de red por recolección o entrega de alertas al camino de petición o del trabajo. La instrumentación y las consultas de muestreo tendrán límites verificables de coste; el plan fijará el presupuesto y cómo comparar latencia y carga con y sin instrumentación. Un consumidor caído no cambia los contratos de la API, el comportamiento del worker ni los checks de salud.
- **RNF-004 (verificabilidad).** Comprobar con datos sintéticos los casos normal, vacío, fallo y recuperación, incluido un despliegue con varios procesos, el rechazo del acceso no autorizado y la ausencia de datos prohibidos en todas las salidas nuevas. Documentar qué señales dependen del colector y cómo comprobar la entrega de alertas sin usar cuentas o destinos productivos.

## Datos personales y privacidad

No aplica el tratamiento de datos personales a la telemetría nueva. Los agregados describen el servicio, no cuentas, sujetos ni organizaciones; no se reutiliza una URL dinámica, un payload ni un log histórico como etiqueta. No se habilitan vistas por tenant ni se amplía la visibilidad de logs existentes.

## Casos límite

- Cola inactiva y sana frente a cola sin observación; reintento diferido frente a trabajo elegible atascado; lease vencido frente a trabajo en curso.
- Worker activo que reintenta con PostgreSQL o Redis caído; worker detenido con dependencias sanas. El latido, el progreso y la disponibilidad no se sustituyen entre sí.
- Reinicio de un proceso o réplica que desaparece: el agregado no produce picos falsos ni interpreta una serie ausente como cero. Dos réplicas del worker no duplican la profundidad de una cola compartida.
- Socket.IO puede recuperarse mediante `RESYNC` y la API seguir lista mientras el relay se degrada. Sin clientes o eventos no se deduce una interrupción por inactividad.
- El colector o el canal de avisos puede fallar mientras el producto sigue funcionando. Un aviso no entregado no equivale a una incidencia resuelta.

## Fuera de alcance

- Adaptador Redis de Socket.IO, cambios de transporte o garantías de entrega, y la prueba integral de carga con proxy real que el informe mantiene como deudas separadas.
- Trazas distribuidas con contexto de usuario, analítica de producto, paneles para organizaciones, reescritura general de logs y remediación automática.
- Cambiar los contratos existentes de salud, las reglas de reintento o la sonda de desarrollo para que escriba en producción.

## Criterios de finalización

1. Operación puede diferenciar con evidencia una cola vacía de un atraso, un bucle detenido de una dependencia caída y un fallo de relay de una API no disponible.
2. Un ensayo aislado con varios procesos comprueba agregación, reinicio, falta de datos, apertura y recuperación de alertas; el canal de prueba recibe un aviso no duplicado durante una misma incidencia.
3. Los consumidores no autorizados no obtienen señales y la comprobación de privacidad cubre plantillas, etiquetas y mensajes de alerta.
4. El runbook documenta significado de señales, condiciones iniciales, destinos y respuesta esperada; se verifica el coste de recolección y que no cambien los contratos ni los checks existentes.

## Dudas abiertas

- **DA-1 — Cobertura de trabajos.** (a) Outbox, separando relay, correos de notificación y webhooks; (b) lo anterior más correo de cuenta y limpieza privada, en categorías separadas; (c) lo anterior más purgas periódicas y su duración/frescura. **Recomendación: (b)**, porque un worker con latido sano puede fallar solo en un bucle separado.
- **DA-2 — Formato y exposición.** (a) Métricas en formato Prometheus por endpoint interno protegido, conservando los logs actuales; (b) solo logs operativos estructurados y agregación externa; (c) envío de métricas agregadas a un colector autorizado, sin endpoint de lectura en la aplicación. **Recomendación: (a)**, por permitir comprobar frescura, recuentos y distribuciones sin exponerlos al ingreso público.
- **DA-3 — Entrega de alertas.** (a) Correo a una lista de guardia de Operación; (b) un canal corporativo de incidencias gestionado por Operación; (c) plataforma de guardia con escalado y acuse. **Recomendación: (b)** si existe, con transporte independiente del SMTP del producto para que un fallo de correo no oculte su propia alerta.
- **DA-4 — Alcance del stack.** (a) No incluir Prometheus/Grafana en Compose; integrar con monitorización externa; (b) ofrecer un overlay local opcional para ensayar recolección, paneles y reglas, con operación productiva externa; (c) incluir Prometheus, Grafana y el gestor de alertas también en el Compose de producción. **Recomendación: (b)**, para reproducir las pruebas sin acoplar el despliegue productivo a un stack nuevo.
- **DA-5 — Políticas iniciales de alerta.** (a) Umbrales y ventanas fijos iguales en todos los entornos; (b) condiciones comunes y umbrales explícitos por entorno, calibrados con una línea base; (c) alertas adaptativas según históricos. **Recomendación: (b)**, manteniendo el criterio de salud vigente del worker y ajustando las ventanas de aviso sin cambiarlo.
