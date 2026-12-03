# Bracket Craft — Informe de funciones adicionales

**Informe original:** 2026-11-12 · **Actualización:** 2026-12-03 · **Base revisada:** `main` en `4e3c32d8` (tras #171).

**Fuentes:** constitución (2.1.0), `README.md`, `AGENTS.md`, `MEMORY.md`, `docs/manual-usuario.md`, specs enlazadas y sus runbooks. El informe original se basó en las auditorías de octubre (R01–R32), noviembre (H1–H12), backend (A1–A10, #58/#59), accesibilidad y tema claro, y en el «Fuera de alcance» de las specs 001–032.

## 1. Resumen

- Las 23 funciones tienen implementación para el alcance de sus specs. El partido en vivo (R11), el avance entre fases (R12) y la recuperación de contraseña ya no son huecos funcionales.
- La spec 034 sigue dejando abierto el cierre formal de F9. F18–F23 registran aceptación; los órdenes de despliegue son instrucciones, no evidencia de despliegue productivo.
- La constitución 2.0.0 habilitó el acta rectificativa como única vía para corregir un acta confirmada. Los traspasos siguen excluidos (§3.2).

## 2. Restricciones que condicionan cualquier propuesta

| Principio / regla | Efecto en las propuestas |
|---|---|
| §2.1–2.2 RLS en la BD, sin `BYPASSRLS` | Toda tabla nueva (notificaciones, roles por torneo, sedes, etc.) nace con RLS en su misma migración. |
| §2.3 Lo publicado es inmutable | La enmienda 2.0.0 permite corregir un acta confirmada solo por rectificación (§3.6); no se edita ni elimina el original. |
| §2.5 Lo público es mínimo | Fichas de jugador, cronología pública, API para terceros y SEO pasan por la matriz de la spec 020 (RF-013–RF-018). |
| §3.2 Efectos laterales por outbox | Notificaciones, correo y webhooks salen del worker, nunca del request. |
| §3.2 Reglas en JSON, sin transferencias | Los traspasos exigen enmienda. Las reglas nuevas cambian `engine_version` 2026.1 y `docs/contrato-reglas.md`. |

## 3. Funciones priorizadas y estado

Impacto y esfuerzo son estimaciones del informe original: S ≈ 1 spec pequeña / 1–2 PR; M ≈ 1 spec / 3–4 PR; L ≈ varias specs. Las filas describen el alcance entregado.

### P1 — Núcleo del producto

| # | Función | Origen documental | Alcance y estado | Impacto | Esfuerzo | ¿Enmienda? |
|---|---|---|---|---|---|---|
| F1 | **Partido en vivo: ciclo `live`/`suspended` y eventos incrementales** | R11 (audit. 2026-10-19); excluido en 007, 008, 015, 016 y 017 | **Implementada en la [spec 036](../specs/036-partido-en-vivo/spec.md) y aceptada el 2026-11-15:** inicio, suspensión y reanudación; borrador privado de eventos consolidado en el cierre atómico; estado, marcador y reloj públicos en vivo. | Muy alto | L | No |
| F2 | **Avance automático entre fases** | R12; fuera de alcance en 006, 008 y 020 | **Implementada en la [spec 040](../specs/040-avance-automatico-entre-fases/spec.md) y aceptada el 2026-11-17:** asignación por puestos de origen en fases de eliminación simple y doble, con vista previa y confirmación explícita; no se dispara al cerrar el último partido. | Alto | M–L | No |
| F3 | **Recuperar y cambiar la contraseña** | Fuera de alcance en 013 | **Implementada en la [spec 039](../specs/039-recuperar-y-cambiar-contrasena/spec.md) y aceptada el 2026-11-16:** enlace de recuperación de un solo uso y caducidad corta, con límite de peticiones, y cambio de contraseña desde Cuenta. | Alto | S–M | No |
| F4 | **Corrección de actas confirmadas** | 001, 016, 017 y 018 («exige enmienda y spec propia») | **Implementada en la [spec 033](../specs/033-acta-rectificativa/spec.md):** acta rectificativa con motivo, revisión separada e historial inmutable; recalcula la clasificación y el avance con protección de partidos posteriores ya disputados. T18 cerrada con el CI del #67; la 038 la da por aceptada, sin fecha ni aceptación expresa en la 033 o `MEMORY.md`. | Alto | L | **Sí**, aplicada en 2.0.0 (§2.3) |

### P2 — Valor operativo para organizadores

| # | Función | Origen | Alcance y estado | Impacto | Esfuerzo | ¿Enmienda? |
|---|---|---|---|---|---|---|
| F5 | **Pantalla de auditoría organizacional** | 008, 009 y 011 («sin interfaz ni endpoint de consulta») | **Implementada en la [spec 041](../specs/041-auditoria-organizacional/spec.md) y aceptada el 2026-11-22:** lectura paginada con permiso específico y filtros por tipo de acción, responsable y fechas. | Medio–alto | S | No |
| F6 | **Notificaciones (correo / in-app / webhooks)** | 016, 020 y 022 («notificaciones, correo o webhooks») | Avisos de partido programado, resultado confirmado, W.O. y sanción. Salen del outbox (§3.2), con preferencias por usuario y webhooks firmados por organización. **Implementada en parte en la [spec 046](../specs/046-notificaciones/spec.md) y aceptada el 2026-11-24:** bandeja en el Workspace y correo, con preferencias por miembro y tipo × canal (bandeja activada y correo desactivado por defecto); migración 067. **Webhooks firmados en la [spec 047](../specs/047-webhooks/spec.md), aceptada el 2026-11-25:** hasta 10 por organización con `MANAGE_WEBHOOKS`, HMAC-SHA256 con secreto mostrado una vez y cifrado con `WEBHOOK_SECRET_KEY`, comprobación de IP en cada intento, 6 intentos y historial de 50 entregas en 30 días; solo torneos públicos; migración 068. | Medio–alto | M | No |
| F7 | **Roles por torneo (delegación)** | R06; 006 retiró el scoping y dejó «roles por torneo» fuera | Asignar operadores o árbitros a un torneo concreto, sin dar acceso a toda la organización. `tournament_user_roles` ya existió. **Implementada en la [spec 049](../specs/049-roles-por-torneo/spec.md) y aceptada el 2026-11-26:** rol aditivo «operador del torneo» (ver y operar el partido en vivo y cerrar el acta en los partidos de ese torneo, sin gestionarlo ni ampliar la lectura), asignado por dueño y administrador en «Equipo del torneo» a cualquier miembro activo, con auditoría y efecto inmediato al retirarlo; migración 069. | Medio | M | No (cambia el modelo RBAC; documentarlo en README/AGENTS) |
| F8 | **Filtro del tiempo real por rol** | R32f, riesgo aceptado (008, 009, 010) | **Implementada en la [spec 035](../specs/035-tiempo-real-por-rol/spec.md) y aceptada el 2026-11-13:** autorización de lectura vigente por destinatario, aviso mínimo y recuperación por HTTP sin replay. R32f cerrado. | Medio (seguridad) | S–M | No |
| F9 | **Gestión de sanciones: apelación y anulación** | 018 (`appealed`/`cancelled` sin vía operativa) | **Implementada en la [spec 034](../specs/034-apelaciones-sanciones/spec.md):** apelación y resolución auditadas, con efecto hacia delante; rectificación si cambia el contenido del acta. Bloques A–D integrados; aunque la 038 da por aceptadas las specs 033–037, la 034 deja pendiente el cierre formal de F9 (validación y aceptación humana). | Medio | M | No adicional a la de F4 (§3.6) |
| F10 | **Exportaciones** | 018, 020 y 022 | CSV o PDF de clasificación, calendario, actas y estadísticas; plantillas solo en privado y sin documento ni fecha de nacimiento. **CSV implementado en la [spec 048](../specs/048-exportaciones/spec.md), aceptada el 2026-11-26:** página «Exportaciones» del Workspace (clasificación, calendario, estadísticas de jugadores y de equipos, plantillas) y acta de partido cerrado, para cualquier miembro; UTF-8 con BOM, cabecera ES/EN, fórmulas neutralizadas y tope de 10.000 filas; solo las plantillas se auditan; sin migración ni dependencias. **PDF implementado en la [spec 050](../specs/050-exportaciones-pdf/spec.md), aceptada el 2026-11-27:** acta de partido cerrado y clasificación, generados en el servidor con ReportLab (A4, numeración de páginas, cabecera de tabla repetida, solo texto, ES/EN, fuente Archivo incrustada con DejaVu Sans de respaldo), mismos datos, errores y límite que el CSV y sin auditoría. **F10 completa.** | Medio | S–M | No |
| F11 | **Duplicados en calendarios generados / sorteo concurrente** | H7 de la spec 005; riesgo aceptado en 008 y 011 | Lock o unicidad por fase al sortear, y detección de emparejamientos duplicados también en fases generadas. **Implementada en la [spec 042](../specs/042-sorteo-concurrente-y-duplicados/spec.md) y aceptada el 2026-11-23:** bloqueo fase → versión probado con concurrencia real, comprobación previa y migración 065; H7 retirado como riesgo aceptado. | Medio (integridad) | S | No |
| F12 | **Formaciones por modalidad (5v5/7v7/9v9)** | 012, 021 y 024 («spec independiente») | Catálogo de formaciones y planilla por `game_format`. **Implementada en la [spec 044](../specs/044-formaciones-por-modalidad/spec.md) y aceptada el 2026-11-24:** 13 formaciones (tres por modalidad reducida y las cuatro de 11v11) con 5/7/9/11 titulares, validación al guardar, publicar y cambiar de formato, selector y campo público por modalidad; migración 066 y `engine_version` sin cambios (2026.1). | Medio (fútbol amateur o base) | M | Cambia `docs/contrato-reglas.md` (`engine_version` sigue en 2026.1) |

### P3 — Superficie pública y crecimiento

| # | Función | Origen | Alcance y estado | Impacto | Esfuerzo | ¿Enmienda? |
|---|---|---|---|---|---|---|
| F13 | **Cronología pública del partido** | 020 y 022 | **Implementada en la [spec 037](../specs/037-cronologia-publica-del-partido/spec.md) y aceptada el 2026-11-15:** cronología pública de hechos autorizados de actas confirmadas, sin publicar el borrador en vivo. | Medio–alto | M | No (amplía la matriz 020) |
| F14 | **Compartir y SEO** | 020, 021 y 022 | Metadatos OpenGraph, imagen de resultado, sitemap de torneos públicos. **Implementada en la [spec 043](../specs/043-compartir-y-seo/spec.md) y aceptada el 2026-11-23:** metadatos OpenGraph/X en el servidor, imágenes PNG de torneo y resultado, enlace de partido, sitemap, `robots.txt` y botón «Compartir»; sin migraciones ni campos públicos. | Medio | S | No |
| F15 | **API pública documentada para terceros** | 020, 021 y 022 | Versionado y documentación de las lecturas públicas existentes, con límites en el proxy. **Implementada en la [spec 051](../specs/051-api-publica/spec.md) y aceptada el 2026-11-27:** contrato `v1` de 9 lecturas JSON (sin las imágenes de la 043), documento OpenAPI 3.1 propio en `/api/v1/public/openapi.json`, copia de referencia con rechazo automático de cambios incompatibles, CORS para cualquier origen sin credenciales solo en el catálogo, guía ES/EN con ejemplos verificados y límite por IP de ejemplo en Nginx (120/min, ráfaga 60, 429 con `Retry-After`); sin migraciones, variables ni campos públicos nuevos. | Medio | S–M | No |
| F16 | **Fichas de jugador y estadísticas históricas** | 020 y 022 | **Implementada en la [spec 038](../specs/038-fichas-de-jugador/spec.md) y aceptada el 2026-11-16:** trayectoria y estadísticas confirmadas de torneos visibles de una sola organización; ficha autorizada por consentimiento de imagen de la inscripción, sin documento, fecha de nacimiento ni edad. | Medio | M | No (amplía la matriz 020) |
| F17 | **Estadísticas adicionales** | 022 | Minutos jugados, posiciones, penales atajados. Requiere registrar la posición de quien entra en una sustitución. **Implementada en la [spec 052](../specs/052-estadisticas-adicionales/spec.md) y aceptada el 2026-11-27:** migración 070 (hecho `penalty_saved` y columna `player_in_position` en acta, versiones rectificadas y borrador en vivo, vista interna `v_public_match_phase_minutes`); `minutes_played`, `main_position` y `penalties_saved` opcionales en `player-stats`, la ficha y el CSV (compatible con `v1`); registro en cierre clásico, partido en vivo y rectificación; columnas en la tabla y la ficha públicas. | Bajo–medio | M | No |

### P4 — Cuenta, identidad y plataforma

| # | Función | Origen | Impacto | Esfuerzo |
|---|---|---|---|---|
| F18 | **Segundo factor TOTP.** Implementada en la [spec 054](../specs/054-segundo-factor/spec.md) y aceptada el 2026-11-29. Login local y Google en dos pasos, obligatorio por rol de organización o plataforma, configuración y reemplazo por el titular, códigos de recuperación de un solo uso y guardas HTTP/socket. Sin reemplazo asistido ni acceso a factores ajenos. [Despliegue](despliegue-segundo-factor.md): configurar `TOTP_SECRET_KEY` y detener el tráfico autenticado → migración 072 → API, worker y frontend de la misma versión antes de reabrir; no desplegar el backend por separado. | 013 | Medio | M |
| F19 | **Privacidad de cuenta y jugador.** Implementada en la [spec 055](../specs/055-datos-personales/spec.md) y aceptada el 2026-11-30. Exportación privada, borrado sin alterar el historial deportivo, desvinculación de Google y revocación de expedientes de jugador. [Despliegue](despliegue-datos-personales.md): cerrar tráfico y detener workers anteriores → migración 073 → worker con almacenamiento → API → frontend. | 013 | Medio (cumplimiento) | M |
| F20 | **Verificación del correo de cuentas locales.** Implementada en la [spec 053](../specs/053-verificacion-correo/spec.md) y aceptada el 2026-11-29. Estado y confirmación sin bloquear acceso ni bandeja; se retiene solo el correo opcional de la 046. Prueba vigente de Google si coincide la dirección. Enlace de 24 h, hasta 3 reenvíos/24 h y al menos 5 min entre ellos. Despliegue: detener workers anteriores → migración 071 → worker → API → frontend. | 013 | Medio | S |
| F21 | **Varias organizaciones por usuario.** Implementada en la [spec 056](../specs/056-varias-organizaciones/spec.md) y aceptada el 2026-12-01. Crear otra organización y cambiar entre membresías activas, sin exigir correo verificado ni omitir las guardas de TOTP en la organización seleccionada. Despliegue: migración 074 → API → frontend. | 013, R32 | Medio | S–M |
| F22 | **Microsoft como proveedor de identidad.** Implementada en la [spec 057](../specs/057-proveedores-identidad/spec.md) y aceptada («Acepto 057», sin fecha explícita en `MEMORY.md` ni en la spec). Admite cuentas de trabajo, educativas y personales; el alta y la vinculación requieren confirmación del buzón. Apple y las restricciones de dominio de Google quedaron fuera del alcance aprobado. [Despliegue](despliegue-identidad-microsoft.md): detener workers anteriores → migraciones 075 → 076 → 077 → worker → API → frontend. | 013 | Bajo | M |
| F23 | **Tema e idioma sincronizados con la cuenta.** Implementada en la [spec 058](../specs/058-preferencias-cuenta/spec.md) y aceptada el 2026-12-03. La cuenta prevalece por ajuste fuera de las vistas públicas; las vistas públicas conservan los ajustes locales. Los cambios se recuperan al entrar, recargar o reabrir, sin sincronización en directo. [Despliegue](despliegue-preferencias-cuenta.md): migración 078 → API → frontend. | 032 | Bajo | S |

## 4. Deuda técnica que conviene programar junto a estas funciones

No son funciones nuevas, pero protegen las anteriores:

- **Abierta — Rotación de `PLAYER_DATA_KEY`** y recifrado (002 fuera de alcance). El script de fechas de nacimiento no rota la clave. Necesaria antes de operar en producción con datos reales.
- **Abierta — Observabilidad:** métricas y alertas del worker (004, 009, 011). El bucle de outbox publica un latido para detectar bloqueos; no mide por sí solo la salud de las dependencias ni de las entregas.
- **Abierta — Escalado del tiempo real:** adaptador Redis para Socket.IO y prueba con proxy real y varios workers. La API sigue instanciando Socket.IO sin ese adaptador.
- **Abierta — ESLint y CSP:** reactivar las 12 reglas desactivadas y diseñar una política `script-src` por nonce ([seguridad HTTP](seguridad-http-ci.md)).
- **Abierta — Escudos y fotos:** miniaturas o variantes, cuotas por organización y limpieza general de huérfanos (014). Los escudos se retiran tras confirmar el cambio, sin reintento general; F19 añade una cola con reintento solo para fotos afectadas por el trámite de privacidad.
- **Abierta — Dependencias:** seguir de cerca **deepmerge** (H6) y retirar los overrides de glob/minimatch cuando los padres declaren versiones corregidas. Siguen en el lockfile y en la configuración de pnpm, respectivamente.
- **Abierta — Carga y E2E con proxy real:** F8 cubrió carga focalizada de tiempo real en T39; no sustituye una prueba de carga integral ni la validación E2E con proxy real.

## 5. Pendientes de la hoja de ruta

1. **Corto plazo y competición:** F3, F5, F11, F14, F2 y F12 implementadas y aceptadas.
2. **Tiempo real:** F8 → F1 → F13 implementadas y aceptadas. **Abiertas:** observabilidad, escalado y validación de carga y proxy (§4).
3. **Gobierno:** enmienda 2.0.0 y F4 implementadas; F6 implementada y aceptada. **Abierto:** cierre formal de F9.
4. **Cuenta y cumplimiento:** F18–F23 implementadas y aceptadas. **Abierta:** rotación de claves (§4).
5. **Abiertas también:** las demás deudas de §4 (ESLint/CSP, imágenes y dependencias).

## 6. Decisiones del propietario (2026-11-12)

Esta sección conserva las decisiones y el contexto del informe original, no el estado actual de implementación.

### 6.1 Rectificación de actas (F4): enmendar §2.3

- **Enmienda constitucional propia, mayor (2.0.0).** §5.2 clasifica como mayor el cambio de un principio innegociable. La enmienda va en un PR aparte, sin cambios funcionales, con motivo, reglas afectadas e impacto, la fila correspondiente en §7 y su reflejo en `AGENTS.md` y el README.
- **Alcance acotado:** la enmienda permite **solo** el procedimiento de acta rectificativa. No es una autorización general para editar lo publicado. El acta original no se modifica ni se elimina.
- **Flujo:** solicitud de corrección (el organizador indica el motivo y aporta la evidencia) → revisión y aprobación por un usuario con un permiso específico → publicación del acta rectificativa. La versión nueva rige los resultados y la clasificación vigentes; la original sigue consultable como antecedente.
- **Requisitos:** motivo obligatorio y evidencia cuando corresponda; responsable y fecha; referencia al acta original; historial de versiones sin eliminación; recálculo de las clasificaciones y los avances afectados; registro de las notificaciones y los efectos.
- **Protección competitiva:** si la corrección afecta a fases posteriores con partidos ya disputados, esos encuentros **no se modifican automáticamente**. La rectificación queda bloqueada o señalada con un «impacto competitivo pendiente» que se resuelve con un procedimiento específico y auditado.
- **Implicación técnica:** el trigger `trg_protect_confirmed_match_result` (migración 016) no se relaja. El acta rectificativa vive en tablas propias, solo de inserción y con RLS, y el resultado vigente se resuelve como la última versión aprobada.

### 6.2 Sanciones (F9): spec independiente

| Proceso | Tratamiento |
|---|---|
| Apelación | Solicitud formal de revisión, con estado y resolución administrativa. No cambia la sanción por sí sola. |
| Anulación o modificación | Resolución auditada que fija el nuevo estado de la sanción. |
| Sanción que forma parte del contenido de un acta cerrada | Si corregirla altera lo confirmado, se hace mediante rectificación del acta (F4). |

- **Situación actual:** `player_suspensions.status` ya admite `appealed` y `cancelled` (init `01_schema.sql`), pero ningún flujo llega a esos estados (spec 018). No encontré ningún trigger que proteja `player_suspensions` como protege `matches` la migración 016.
- **Implicación:** F9 apela y resuelve sobre la sanción como entidad propia, con efecto hacia delante. Basta con la enmienda de F4 para el caso en que la sanción derive del contenido confirmado del acta. Conviene que F9 añada la inmutabilidad de las resoluciones: un historial solo de inserción, sin editar la fila anterior.
- **Orden:** enmienda → spec F4 → spec F9, que reutiliza la rectificación para el tercer caso.

### 6.3 Partido en vivo (F1)

| Momento | Público | Privado (responsables autorizados) |
|---|---|---|
| Durante el partido | Estado del encuentro, marcador en tiempo real y reloj del segmento cuando corresponda. | Eventos en borrador: goles, tarjetas, sustituciones y otras incidencias, sin publicación individual. |
| Tras el cierre | Resultado y eventos confirmados; cronología pública autorizada (F13). | Acta consolidada de forma atómica, como hoy. |

- **Implicación:** el borrador privado se emite por salas filtradas por permiso, de modo que **F8 pasa a ser requisito de F1**. Al público solo llegan los eventos de estado y marcador.

### 6.4 Traspasos entre equipos

- Siguen excluidos (§3.2 sin cambios).

### 6.5 Fichas de jugador e históricos públicos (F16)

- Se permiten como **proyección pública adicional, limitada y autorizada**, manteniendo la publicación mínima de §2.5: sin documento, fecha de nacimiento ni edad, y con foto solo bajo las reglas vigentes.
- **Encaje:** a primera vista no exige enmendar §2.5, pero sí una spec que amplíe la matriz de la spec 020 (RF-013–RF-018), con su lista cerrada de campos. Falta definir qué significa «autorizada»: si es una opción de la organización, del torneo o del jugador, o un consentimiento.

### 6.6 Orden revisado

1. Enmienda de §2.3 (PR propio, versión 2.0.0).
2. Spec F4: acta rectificativa.
3. Spec F9: apelaciones y resoluciones de sanciones.
4. F8 → F1 → F13 (tiempo real con borrador privado).
5. F16, con su spec de matriz pública.

## 7. Límites de este informe

Es una revisión documental y de código: no se ejecutaron suites funcionales ni se levantó la aplicación para este informe. El estado de entrega se basa en las specs y en `MEMORY.md`; la aceptación no acredita despliegue productivo. Las estimaciones originales son orientativas.
