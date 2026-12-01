# Plan — Spec 055: Datos personales y desvinculación de Google (F19)

Estado: aprobado el 2026-11-30 junto con las [tareas](tasks.md) («Apruebo el plan y las tareas, empieza por T1»). La [spec](spec.md) fue aprobada el 2026-11-30; DA-1–DA-4 se aplican sin reabrirlas.

## 1. Alcance y bloques

- **Bloque A, T1–T6:** migración 073, solicitudes y prueba reciente, operaciones de cuenta/Google, exportación y borrado de jugador, y regresiones de autorización, auditoría e integridad.
- **Bloque B, T7–T10:** Cuenta y Workspace, navegador y accesibilidad, documentación y despliegue.
- No se cambia ninguna migración anterior. La 073 propuesta es de F19, no una corrección separada de las guardas de plataforma ya cubiertas por 013 y 072.

## 2. Archivos y responsabilidades

### Base de datos — migración propuesta `073_personal_data.sql`

- Tablas propuestas `account_privacy_requests` y `player_privacy_requests`, con tipo, estado, finalidad, vigencia y referencias mínimas. Ninguna guarda documentos aportados, secretos ni exportaciones completas. Para jugador: claves compuestas con `organization_id`, RLS forzada y permiso propuesto `MANAGE_PERSONAL_DATA_REQUESTS` inicialmente para propietarios y administradores de esa organización; nunca para el personal de plataforma por defecto (RF-001–RF-007, RF-010, RNF-001).
- Funciones estrechas para bloquear y revalidar sesión, expediente, titular/organización, autorización y prueba de propósito único. Sin nuevos privilegios globales para `bracket_app`; revocar `PUBLIC` en cada función privada. Para leer documento o nacimiento en exportación de jugador, preservar las restricciones de 015/018: autorizar el caso bajo RLS y devolver solo el ciphertext del titular del caso a la función de servicio para descifrar con `PLAYER_DATA_KEY`; nunca aumentar column grants (RF-003–RF-006, RNF-001–RNF-002).
- Las filas de `players` tienen referencias compuestas de 015 y datos obligatorios, incluido `birth_date_encrypted` de 018. Conservar el ID deportivo, marcar la fila como suprimida y permitir datos de identidad nulos **solo** para ese estado; conservar las restricciones actuales para jugadores activos. Retirar identificadores/HMAC y edad derivada prescindibles, reutilización operativa, consentimiento y claves de foto; mantener FKs, hechos deportivos y originales intactos. No usar una baja masiva de inscripciones como filtro de privacidad porque su estado también se usa en lecturas deportivas; impedir nuevas operaciones por el marcador de supresión. Incluir en la transacción las fotos para borrado diferido (RF-009, RNF-003).
- Probar cadena limpia y salto 072→073 con checksums intactos, reejecución del migrador, ausencia de backfill personal, grants/RLS, carreras y snapshots de actas y versiones. `backend/tests/test_migration_073.py` es un nombre propuesto.

### Backend

- Nuevo módulo propuesto `backend/app/modules/personal_data/` (`router.py`, `schemas.py`, `service.py`, `policy.py`); registrar su router en `backend/app/main.py` bajo `/api/v1`. Incorpora autorización de expediente y DTO de contenido permitido por ámbito; `set_rls_context()` dentro de cada transacción antes de leer datos. La gestión de cuenta no requiere organización activa.
- Identidad: `identity/google_accounts.py` (`resolve_login`, `link_identity`, `auth_identities` y unicidad de 024), `identity/google_state.py` (`GoogleAttempt`), `identity/router.py` (`google_callback` y el patrón de `google_reauth_start`), `identity/password_router.py` (validación y manejo de contraseña de 039), `core/security.py` (`hash_password`, `verify_password`, `get_current_user_id`, `get_session_id`). Añadir intención de verificación de F19 ligada a sesión, cuenta, acción y sujeto vinculado; no usar el login, el callback de vinculación ni la prueba de gestión TOTP como permiso general (RF-003, RF-008, RF-011–RF-013).
- Preservar `email_verification.service.record_google_proof` y el estado de 053 en la desvinculación; una prueba de correo no autoriza F19. Reutilizar verificación de intervalo y consumo atómico de 054 (`totp/service.py`, `lock_account_totp_factor`, `consume_totp_proof` y guardas de `core/totp.py`), sin cambiar cuotas, ventana, recuperación ni exigencia por rol. Para borrar cuenta, invalidar sesiones, identidades, reset/verificación/retos pendientes y material TOTP; conservar la referencia mínima necesaria para integridad/auditoría (RF-003, RF-008, RF-011–RF-014).
- Jugador: revisar `tournaments/routes/rosters.py` (incluidas altas, consentimiento, carga y reactivación), `tournaments/photos.py::sign_photo_rows`, `tournaments/public_player_profile.py` y `routes/public.py` (ficha, estadísticas, cronología y formación). Enumerar lectores de `v_public_player_profile_rosters`, `v_public_tournament_rosters`, `v_public_match_lineups`, formaciones, recibos y exportación deportiva. En las proyecciones modificables, mostrar una etiqueta no identificable cuando el hecho deportivo deba seguir visible; retirar enlaces, fotos e identificadores del perfil. Mantener las columnas y tipos existentes donde se pueda sin filtrar la identidad; nunca reescribir snapshots publicados. Verificar números deportivos y el conjunto completo de superficies (RF-005, RF-009, RNF-002–RNF-003).
- Auditoría: usar `account_security_events` para operaciones de cuenta y `administrative_audit_logs` para las de jugador, con catálogo cerrado en `organization_audit/catalog.py`. Solo acción, resultado, actor, fecha y referencia opaca; no copiar cuerpo ni valores anteriores. Ninguna acción nueva en `/admin`.
- Efectos diferidos: registrar transaccionalmente un trabajo privado de limpieza a la manera del outbox; consumirlo con un bucle independiente de `workers/outbox.py`, no con la salida genérica que publica en Redis. Usar `core/storage.py::ObjectStorage.delete_key` con reintento idempotente; no borrar si una referencia legítima sigue usando la clave. `workers/retention.py` incorpora purga de autorizaciones caducadas y trabajos completados acotada por lote. No emitir avisos con datos personales ni eventos de privacidad por Socket.IO o webhooks. Para entregar foto autorizada, añadir lectura privada acotada en `ObjectStorage`; no usar una URL prefirmada como credencial de exportación (RF-006, RF-009, RF-014, RNF-002).

### Frontend y documentación

- Proponer `frontend/app/pages/account/privacy.vue` y ampliar `account/google.vue`: estado, resumen de conservación, confirmación, prueba reciente y gestión de contraseña local. Para jugador, pantalla dedicada de Workspace y una entrada de descarga del expediente que no concede permisos de Workspace. Usar `useApi`, Composition API, `<script setup>`, confirmación single-flight y ES/EN. No guardar cargas, claves ni pruebas en estado SSR, URL, almacenamiento persistente o artefactos de prueba.
- Actualizar README, AGENTS, manual, informe de funciones adicionales, MEMORY y un runbook de despliegue al implementar; no declarar cumplimiento normativo, aceptación ni despliegue antes de sus verificaciones.

## 3. Funciones puras y algoritmo

Proponer `grant_is_live(grant, now)`, `preview_erasure(scope, dependencies)` y `export_fields(scope, rows)`, con listas explícitas sin reflexión ni serialización de filas completas. Pasar `now` a los predicados puros y obtener el tiempo de la transacción para decisiones persistidas.

```text
tramitar(solicitud, acción, principal, ahora):
  iniciar transacción; fijar contexto del titular o del tenant
  bloquear cuenta/jugador y expediente en orden estable
  verificar sesión y, para jugador, mandato acreditado y permiso vigente
  verificar propósito, vigencia y generaciones de prueba cuando aplique
  si es borrado: recalcular dependencia y conservación informada
                 si cambió el resumen, no ejecutar; pedir nueva confirmación
  consumir la prueba válida y aplicar escritura y auditoría atómicamente
  confirmar; ejecutar fuera de transacción solo la limpieza diferida

descargar(expediente, principal, ahora):
  revalidar autorización, vigencia y alcance al empezar cada descarga
  materializar JSON permitido y archivos propios sin guardar una copia pública
  no iniciar una nueva entrega si se revocó/caducó el acceso
```

Para cuenta: bloquear la cuenta antes de mutar credenciales; comprobar generaciones de contraseña/TOTP y existencia del vínculo vigente al consumir prueba. Para el último responsable, bloquear las organizaciones afectadas en orden por ID y serializar la comprobación con las escrituras de titularidad, membresía y desactivación que puedan invalidarla; probar esas carreras y no elegir un sustituto automáticamente. Mantener la fila de cuenta desactivada y desidentificada si el historial exige sus FKs; borrar PII y credenciales efectivamente, no dejar un alias reutilizable como acceso.

Para Google: la cuenta solo-Google establece primero la contraseña con prueba de Google y, cuando proceda, prueba TOTP. Después la confirma mediante verificación local antes de desvincular. El cierre de sesiones, la retirada de la identidad y la invalidación de intentos dependientes ocurren en la misma transacción. El callback no enlaza por correo; un nuevo vínculo usa el flujo explícito de 013.

## 4. Interfaz propuesta

Rutas bajo `/api/v1`; formas exactas pendientes de tareas. Sesión y CSRF en operaciones de escritura. Respuestas privadas `Cache-Control: no-store`; referencias ajenas, inexistentes o no visibles reciben la misma respuesta.

| Superficie | Contrato | Cobertura |
|---|---|---|
| Cuenta: `/privacy/account/requests` | Crear/leer expediente propio; previsualizar borrado o confirmar acción con prueba; descargar JSON y archivos propios en un contenedor privado cuando aplique. | RF-001, RF-003–RF-008, RF-010 |
| Workspace: `/privacy/player/requests` | Registrar solicitud acreditada, revisar/denegar/confirmar exclusivamente en el tenant autorizado. Destinatario autorizado obtiene una sesión limitada al expediente, sin permisos de cuenta/Workspace. | RF-002, RF-004–RF-007, RF-009–RF-010 |
| Descarga del expediente de jugador | El canje del código de un solo uso enviado al correo registrado acredita el control del canal y abre una sesión privada acotada al expediente. Sin enlaces bearer permanentes ni archivos por correo. | RF-002, RF-004–RF-006 |
| Cuenta Google: `/privacy/account/google` | Iniciar prueba Google de propósito específico, establecer contraseña local cuando falte y desvincular solo tras comprobarla; cerrar sesiones y volver al login. | RF-003, RF-011–RF-014 |

## 5. Decisiones justificadas

| Decisión del plan | Alternativa descartada y motivo |
|---|---|
| D1. Cola de expedientes de jugador en Workspace y permiso dedicado. La organización acredita fuera del producto la identidad del jugador o representante y el mandato cuando corresponda, registra el correo de entrega y deja constancia auditada de quién acreditó, sin guardar copias de documentos. El backend envía un código de un solo uso a ese correo y nunca lo devuelve al tramitador. El canje comprueba el control del canal y abre una sesión de 15 min limitada al expediente; no sustituye la acreditación de identidad ni de mandato. | Solo sesión de cuenta excluye al jugador sin cuenta; usar un enlace directo o replicar pruebas de identidad expone datos y no asegura autorización al entregar. |
| D2. Prueba reciente por propósito de hasta 5 min, de uso único, ligada a sesión y generaciones, reutilizando mecanismos de 039/054. | Una sesión vieja, un correo verificado o un permiso reutilizable no acreditan la acción; duplicar TOTP arriesga el anti-replay. |
| D3. Ventana de exportación de 24 h desde su autorización, con revalidación por descarga, JSON generado al pedirlo y ZIP solo si hay archivos propios autorizados. No persistir un segundo archivo sensible. | Adjuntar o conservar copias en objetos prefirmados amplía la exposición y dificulta revocar acceso. |
| D4. Conservar IDs deportivos y referencias mínimas de auditoría, suprimir campos y usar estado de privacidad explícito; bloqueo determinista si falta otro responsable vigente. | Borrado en cascada rompe FKs e historial; conservar una identidad en un retiro lógico no es borrarla; asignar un nuevo propietario automáticamente no está autorizado. |
| D5. Limpieza de objetos con trabajo privado, reintentos y revocación inmediata de nuevas firmas; no afirmar que una URL ya firmada dejó de funcionar hasta borrar el objeto o vencer su TTL. | Borrado síncrono antes del commit no es atómico con PostgreSQL; el outbox genérico puede emitir por Redis. |
| D6. Un solo flujo añadido al proyecto `workspace` del gate, con sesión ya preparada y datos sintéticos; matriz de autenticación/aislamiento en PostgreSQL y accesibilidad en recorridos breves. | Multiplicar logins o recorridos en `public`/`workspace` amenaza su presupuesto sin dar más cobertura de dominio. |

**Precisión de D1 (T8, RF-004).** El tramitador autorizado del tenant puede denegar un expediente pendiente o revocar uno autorizado al retirarse el mandato. La transición auditada a rechazado elimina el correo cifrado, el digest del código y el de la sesión de entrega. La descarga se prepara sin transmitir bytes y vuelve a comprobar la autorización antes de responder, incluso si la revocación se produjo mientras se leían archivos. La revocación no recupera una copia ya entregada.

## 6. Pruebas y cobertura

| Superficie | Evidencia propuesta |
|---|---|
| Persistencia, roles y concurrencia (RF-001–RF-004, RF-007–RF-012, RF-014) | BD limpia/incremental, dos tenants, usuario sin organización, actor sin permiso y permiso revocado, última responsabilidad concurrente, doble confirmación, segundo factor reutilizado y sesión vieja. |
| Exportación y supresión (RF-004–RF-010) | Cuenta y jugador, datos/archivos propios, ningún secreto o tercero, descargas caducadas y revocadas, caso sin archivos, falle la limpieza y reintente; no emitir Redis/webhook. |
| Identidad (RF-003, RF-008, RF-011–RF-014) | 013/024, recuperación y cambio 039, 053, 054: pruebas focales, OAuth simulado, solo-Google con y sin contraseña comprobada, intentos previos y nuevas sesiones, carrera login/desvinculación. |
| Público y auditoría (RF-009, RF-014, RNF-001–RNF-003) | Comparar dos tenants, perfil y fotos antes/después, cronología, lineups, estadísticas y exportaciones públicas/privadas pertinentes; comparar hashes de originales y resultados y auditar sin PII. |
| Frontend (RNF-004) | Unidades para estado normal, vacío, error y pérdida de permiso. Playwright con un fixture por ámbito, reutilizando sesión, sin reintentos ni esperas fijas; teclado y axe en ES/EN, 390 px y escritorio, claro/oscuro, sin trazas, vídeos ni capturas con datos. |

Medir en local con el override realtime y registrar tiempos por proyecto y total frente a la base. Mantener los topes de **360 s por vista, 900 s por corrida**, y no cambiar workflow ni límite de 16 min. Separar los recorridos focales de la matriz de temas si no caben en la ejecución integral, conservando evidencia de ambos; no declarar CI verde si no concluye el gate integral.

## 7. Despliegue y verificación constitucional

Preparar respaldo probado y revisar retención/restauración para no republicar datos ya suprimidos. Cerrar tráfico y parar workers viejos; aplicar **073 → worker compatible → API → frontend**. Antes de reabrir, probar solicitud, descarga no pública, revocación, retirada de foto, integridad de acta y desvinculación con una cuenta de prueba. Si falla el corte, mantener cerrado y corregir hacia delante: no volver a servir un binario que pueda leer sin el filtro de privacidad y no revertir borrados por rollback. No se proponen dependencias ni variables nuevas.

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 RLS por tenant | Sí | Expedientes de jugador con RLS forzada y FKs compuestas. |
| §2.2 Sin privilegio para saltar RLS | Sí | Sin elevar `bracket_app`; funciones estrechas, contexto revalidado y grants mínimos. |
| §2.3 Inmutabilidad publicada | Sí | Originales intactos; solo minimizar proyecciones modificables. |
| §2.4 Esquema append-only | Sí | Migración 073, no editar 001–072. |
| §2.5 Proyección pública mínima | Sí | No añadir campos públicos; dejar de emitir identidad/foto cuando corresponda. |
| §2.6 Secretos sin defaults productivos | Sí | Usar claves actuales inyectadas externamente, sin nuevos defaults. |
| §2.7 Plataforma separada y auditada | Sí | Sin permisos de plataforma nuevos y con auditoría separada. |
| §2.8 Nada sin verificar | Sí | Evidencia por RF y gates antes de cierre. |
| §2.9 Demo fuera de producción | Sí | Fixtures sintéticos de test, nada de seed productivo. |
| §4 CI aplicable | Sí | Backend, Frontend, Infrastructure, Security y E2E. |
| §4 Sin secretos/PII en git | Sí | Fixtures sintéticos y artefactos de navegador sin datos. |
| §4 Documentación y pruebas | Sí | Actualizar docs afectadas; suites en §6 y evidencia rojo→verde. |
| §4 BD: migración, políticas, limpia e incremental | Sí | RLS y grants en 073; PostgreSQL real, checksums e idempotencia. |
| §4 BD: sintaxis del migrador | Sí | `sh -n infra/postgres/migrate.sh`. |
| §4 Backend: RLS, proyección pública y registro | Sí | Contexto transaccional, DTO cerrados y router en `main.py`. |
| §4 Backend: pruebas y compilación | Sí | Pytest con opt-in de BD, compileall, Ruff y Bandit. |
| §4 Frontend: API, pruebas, tipos y build | Sí | `useApi`, lint, test, typecheck, typecheck:e2e y build. |
| §4 Infra: Compose y defaults | Sí | Configuración dev y base + overlay production, contrato y arranque sin defaults dev. |
| §4 Dependencias y auditorías | Sí | Inventario sin cambios; comprobar pip-audit, auditoría frontend constitucional, Gitleaks y Trivy. |
