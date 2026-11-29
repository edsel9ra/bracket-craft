# Plan — Spec 053: Verificación del correo (F20)

Estado: aprobado el 2026-11-29 («Apruebo el plan y las tareas. Empieza por T1»). Spec aprobada el 2026-11-29 («Apruebo la spec 053.»).

## 1. Alcance y bloques

- **A — backend y migración:** persistencia privada y sin verificación retroactiva por inferencia, emisión asíncrona, confirmación autenticada, prueba vigente de Google y filtro de entrega de la 046.
- **B — frontend, E2E y documentación:** estado y solicitud desde la cuenta, confirmación explícita desde el enlace, ES/EN y accesibilidad en ambos temas. B depende de los contratos de A. Ningún cambio de correo, acceso, sesión, membresía, permisos ni proyecciones públicas.
- Desplegar ambos bloques coordinadamente: la 071 activa el filtro de la 046 y el frontend debe estar disponible para que el titular pueda confirmar. No se encolan correos en masa ni se cambian dependencias o variables. No se añaden publicaciones por Socket.IO, webhooks ni eventos organizacionales.

## 2. Archivos y responsabilidades

### Base de datos — migración `071_account_email_verification.sql`

- `users`: añadir `email_verified_at` (UTC) y `email_verification_source` (`verification_link` o `google`), nulas en conjunto o ambas presentes. No conceder nuevas lecturas directas de estas columnas a `bracket_app`; el estado se lee solo para la cuenta autenticada. **Backfill:** columnas nulas; no usar invitaciones, recuperaciones 039, antigüedad ni identidades históricas. La 013 no guardó la prueba: una cuenta Google ya existente pasa a verificada al próximo acceso válido con dirección coincidente, no en el backfill. Altas Google nuevas con prueba coincidente nacen verificadas; altas locales directas y por invitación quedan pendientes.
- `account_email_verification_tokens`: UUID, FK de cuenta, dirección actual al emitir, resumen SHA-256 único de 64 caracteres, fechas de emisión, caducidad, uso e invalidación; índice de pendientes por cuenta e índice de purga. Restricciones de consistencia de fechas y como máximo un enlace pendiente por cuenta (las filas vencidas se invalidan antes de insertar otro).
- `account_email_jobs` (062): añadir clases `email_verification_initial` y `email_verification_resend`, con cuenta y copia de la dirección de destino mientras se procesa; deben admitir el borrado del correo al terminar. Índice por cuenta, tipo y fecha para el recuento móvil. Un marcador de sustitución para esas clases evita que un trabajo más antiguo vuelva a emitir tras encolarse uno nuevo; no invalida un enlace ya emitido hasta que se emita otro. Se mantiene el comportamiento de las dos clases de la 039.
- La tabla nueva es de **cuenta**, no de tenant. En la 071 nace con RLS habilitado, denegación por defecto y sin privilegios directos de aplicación; `account_email_jobs` conserva esa protección. Funciones acotadas `SECURITY DEFINER`, con `search_path` fijo, sin `EXECUTE` para `PUBLIC` y con permisos mínimos para el rol existente. Las funciones de titular fijan y leen su contexto autenticado de cuenta dentro de la transacción; las de worker solo actúan sobre el trabajo de verificación reclamado y su intento vigente. No hay una función de lectura/escritura genérica por UUID de cuenta, ni un rol con `BYPASSRLS`.
- Garantías transaccionales: serializar en la fila de cuenta las operaciones de encolar, emitir y verificar para esa cuenta; actualizar trabajos o enlaces solo después, con orden de bloqueos estable. Estado y fecha/origen se escriben juntos. La primera prueba confirmada se conserva; una prueba nueva no vuelve a confirmar ni cambia el origen. Confirmar por cualquier vía invalida los enlaces pendientes. Extender la purga de cuenta sin cambiar el contrato de la 039 ni eliminar antes de tiempo las filas necesarias para el límite móvil de 24 h.
- Redefinir solo `notification_email_payload(UUID)` de la 067 para exigir dirección verificada como condición adicional de entrega. Mantener la selección por evento reclamado, la revalidación de la pertenencia activa, la preferencia y el contexto de tenant; si no pasa, utilizar `withheld` y devolver nulo antes de preparar el correo. No modificar productores ni entregas de bandeja. Cualquier consulta adicional de datos tenant conserva `set_rls_context()` dentro de la transacción, antes de leer (el worker usa el alcance de la notificación reclamada; la cuenta no toma organización del navegador).
- Verificar en PostgreSQL 17 dos rutas aisladas: base vacía hasta 071 y base con 001–070 aplicadas, cuentas locales/Google/invitadas y avisos preparados hasta 070, luego avance a 071. Comprobar checksums anteriores, reejecución, pendiente inicial sin envíos masivos, privilegios de aplicación contra otro titular, conservación de sesiones/roles y envío retenido solo en el canal previsto.

### Backend

| Archivo | Responsabilidad |
|---|---|
| `backend/app/modules/email_verification/{router,schemas,service,policy}.py` | Router y DTO cerrados; sesión y contexto de cuenta, respuestas estables, funciones de política puras; orquestación del SQL privado. |
| `backend/app/main.py` | Registrar router bajo `/api/v1`; mantener validación de sesiones y CSRF existentes. |
| `backend/app/main.py`, `backend/app/modules/public_api/cors.py` (ajuste T7 aprobado) | Exponer `Retry-After` al cliente con CORS y credenciales cuando sitio y API usan orígenes distintos. Mantener el CORS anónimo de la 051 y su OpenAPI de referencia. |
| `backend/app/modules/identity/router.py` | Encolar el primer envío en la transacción de registro local exitoso, en el contexto del nuevo titular; no cambiar la cookie, el 409, el login local ni las invitaciones. No enviar correos de verificación desde el registro de una invitación. |
| `backend/app/modules/identity/google_accounts.py` | Registrar la prueba vigente en la transacción de alta, acceso con identidad vinculada o vinculación aceptada, tras comprobar dirección actual coincidente; no usar solo el correo para resolver la cuenta ni cambiar los resultados de la 013. |
| `backend/app/workers/account_email.py`, `backend/app/core/email.py` | Dispatch explícito por clase (incluidas las dos de la 039); generar el código al emitir, consumir la cola con reintentos acotados y enviar usando el SMTP existente. El worker ya se ejecuta desde `backend/app/workers/outbox.py`; no se crea un outbox de tenant ni una preferencia/canal nuevo. |
| `backend/app/workers/retention.py` | Integrar la purga acotada de enlaces de verificación expirados/finalizados con el ciclo existente. Mantener el período de los trabajos finalizados (siete días) de la cola 062; no usarlo para prorrogar enlaces que caducan en 24 h. |
| `backend/app/modules/notifications/delivery.py` | Reutilizar el contrato SQL existente: nulo significa que no hay correo que enviar. Sin cambio de bandeja, de preferencias, de los correos de la 039 ni de otros correos operativos. |

**Auditoría y privacidad.** RF-014 exige fecha y origen como estado de cuenta, no un evento de auditoría nuevo. Ni la auditoría organizacional 041 ni la de plataforma exponen ese estado. Por tanto no se añaden códigos de auditoría ni entradas en `frontend/app/utils/organizationAudit.ts` o su catálogo i18n. Ni código/URL ni dirección en logs o errores; verificar también tratamiento de parámetros de DB en errores. No se añade ningún campo, método ni proyección de torneo pública; documentos, fechas de nacimiento, fotos y consentimiento no cambian. La pantalla de enlace no expone datos de cuenta a visitantes.

### Frontend y documentación

- `frontend/app/composables/useEmailVerification.ts` llama solo a `useApi.ts` (cookies, CSRF y base URL); `frontend/app/utils/emailVerification.ts` extrae/limpia el fragmento, traduce códigos cerrados y construye texto de espera sin almacenar la prueba.
- `frontend/app/pages/account/email.vue`: estado propio, solicitud cuando está pendiente, acuse sin prometer entrega y errores accionables. Enlace en ambos menús de `frontend/app/components/WorkspaceShell.vue`, y acceso desde `frontend/app/pages/login.vue` cuando hay sesión sin organización en la pantalla de cuenta/continuación. La ruta de cuenta comprueba sesión, no organización.
- `frontend/app/pages/email/verify.vue`: página sin mutación al cargar (también sin sesión). Hidrata leyendo el fragmento, lo elimina del historial, lo mantiene solo en memoria y habilita confirmación explícita con sesión válida. Sin sesión, indica iniciar sesión y volver a abrir el enlace; no añade el token al destino de login, almacenamiento local ni telemetría. No cierra la sesión al confirmar. `frontend/app/composables/useI18n.ts` aporta estados y mensajes ES/EN; foco, estado vivo, envío único y componentes UI del repositorio.
- `README.md`, `docs/manual-usuario.md`, `AGENTS.md`, informe F20 y `MEMORY.md`: actualizar al implementar. `FRONTEND_BASE_URL` y SMTP son los existentes; no se añaden secretos, valores por defecto ni variables.

## 3. Funciones puras y algoritmo

- `expires_at(issued_at)` devuelve la fecha UTC de emisión más 24 h. `is_usable(token_state, current_address, actor_id, now)` exige coincidencia de cuenta y dirección, no uso ni invalidación, y `now < expires_at`. Para `retry_after(request_times, now)` se toma el máximo de dos instantes: última solicitud aceptada + 5 min, si ya hubo alguna; y la más antigua de las tres solicitudes en la ventana + 24 h, si el cupo está lleno. Si el máximo está en el futuro, devolver la espera redondeada hacia arriba a segundos; de otro modo, admitir. Ventana móvil `(now − 24 h, now]`; justo en el límite se admite. `verified_google_address(claim_address, stored_address, email_verified)` comprueba igualdad normalizada y booleano verdadero.
- Implementar caducidad, validez y cuota una sola vez en las operaciones atómicas de PostgreSQL, con una fecha UTC por decisión, tomada tras adquirir el bloqueo y pasada como parámetro a los cálculos; no leer el reloj dentro de funciones de dominio ni duplicar el cálculo en Python o en cliente. Generación aleatoria y SMTP son E/S del worker; hash, URL y textos son independientes del reloj.

```text
SOLICITAR(actor autenticado):
  aplicar límite IP; bloquear la cuenta activa, tomar now y leer estado propio
  si verificada: devolver sin encolar
  halladas las solicitudes de reenvío aceptadas en la ventana, calcular retry_after(now)
  si supera el cupo o falta intervalo: devolver 429 sin escribir
  marcar trabajos de verificación anteriores como sustituidos; encolar con cuenta y dirección actual
  confirmar transacción; devolver 202

EMITIR(trabajo reclamado, intento):
  generar 32 bytes aleatorios; calcular hash, no conservar código en la cola
  bloquear cuenta, tomar issued_at; comprobar trabajo, intento y cuenta/dirección actuales
  si cambiado, desactivado, verificado, sustituido o agotado: terminar sin enviar
  invalidar enlaces anteriores; insertar hash con caducidad; confirmar transacción
  enviar al destino de ese trabajo, no a una dirección de la petición
  al finalizar, comprobar que el intento sigue siendo el reclamado
  si SMTP falla: invalidar solo este enlace y aplicar reintento acotado al trabajo
  si SMTP ya está en curso, no prometer retirada del mensaje; la validez la controla la confirmación

CONFIRMAR(actor autenticado, código):
  aplicar límite IP y por hash; bloquear la cuenta activa, tomar now
  localizar exclusivamente la prueba del actor y reevaluar vigencia y dirección
  si no cumple: rechazo genérico, sin cambiar nada
  marcar uso, confirmar fecha/origen e invalidar pendientes en la misma transacción
  confirmar transacción; devolver 204 sin tocar la sesión
```

## 4. Interfaz

| Operación | Contrato |
|---|---|
| `GET /api/v1/auth/email-verification` | Sesión activa; `200 {"verified": boolean}`, sin dirección, fecha ni historial en la respuesta. `401` sin sesión válida. `Cache-Control: no-store`. |
| `POST /api/v1/auth/email-verification/resend` | Sesión y CSRF; cuerpo vacío, no admite correo ni cuenta destino. `202 {}` si encolado o ya verificado sin enviar; `429` con `Retry-After` y `503` si el limitador no está disponible. |
| `POST /api/v1/auth/email-verification/confirm` | Sesión y CSRF; `{"token": "…"}` solo en cuerpo; `204` al confirmar, `400 EMAIL_VERIFICATION_INVALID` genérico para prueba ausente o rechazada (incluida otra cuenta), `429` con `Retry-After` o `503` por límite no disponible. `401` sin sesión válida no consulta el token ni revela si existe. Cuerpo malformado no se interpreta como prueba. |
| `/account/email` y `/email/verify#<código>` | Estado/solicitud y confirmación respectivamente. Abrir el enlace no invoca el POST. La URL sale de `FRONTEND_BASE_URL`; el fragmento no llega a SSR ni al referente. Si la sesión no es la correcta, no se consume la prueba. |

Las mutaciones no devuelven correo, datos de otra cuenta, código ni URL. Los resultados esperados se traducen sin presentar detalles del servidor o de SMTP.

## 5. Decisiones justificadas

| # | Decisión | Alternativa descartada |
|---|---|---|
| D1 | Estado y prueba privados de cuenta; la 071 no infiere verificación de usuarios antiguos. Para Google solo se acepta evidencia vigente de la dirección registrada tras un resultado admitido por 013. | Marcar verificadas las cuentas por antigüedad, por invitación o por tener una identidad enlazada; esos datos no prueban el buzón actual. |
| D2 | Reutilizar cola y cadencia de correo de cuenta de la 062, con clases explícitas y hasta cinco intentos, emisión del código en worker y nuevo código al reintentar; invalidar solo el intento de envío fallido. | Inventar un tenant para `outbox_events`, hacer SMTP en la petición o almacenar el código recuperable. |
| D3 | Límite exacto y atómico por cuenta en la misma transacción de encolado. Para los límites secundarios (sin valores fijados por la spec), proponer buckets separados: reenvío por IP con `auth_password_reset_rate_limit`/3600 s y confirmación por IP y hash con `auth_login_rate_limit`/60 s. | Usar solo la ventana fija del limitador existente para 3/24 h, o crear variables nuevas. |
| D4 | Fragmento borrado tras hidratar, token solo en memoria y POST autenticado explícito. Si hay que iniciar sesión, reabrir el enlace tras autenticarse. | Guardar el token a través del login en URL/almacenamiento o verificar en un GET que puede abrir un escáner. |
| D5 | Filtrar solo en la lectura de entrega de correo de la 046, con `withheld`; guardar fecha/origen como metadato de cuenta, no como nueva acción de auditoría. | Bloquear login o activación de preferencias, reencolar avisos retenidos o exponer el estado a una organización. |

## 6. Pruebas y cobertura

- **DB:** `backend/tests/test_migration_071.py` migración limpia e incremental, restricciones/acceso como `bracket_app`, prueba Google sin backfill, cuenta incorrecta, concurrencia de la cuota y doble confirmación, invalidación, uso por otro propósito y purga. Dos tenants y cuentas distintas; no usar el rol admin para las aserciones de aplicación.
- **Backend:** `backend/tests/test_email_verification.py` y `test_email_verification_db.py`: probar límites con tiempo inyectado (24 h, 5 min y vuelta de ventana), IP/huella, 429/503, genéricos, primera emisión y 409, SMTP caído, reintentos y trabajo atrasado, sin mutar sesión. Regresión en `test_google_auth.py`, `test_auth_login.py`, `test_invitations.py`, `test_password_recovery.py`, `test_migration_062.py` y `test_notification_delivery.py`: Google coincidente/cambiado, no vinculación implícita, titular no verificado con correo opt-in, verificado sin opt-in, bandeja invariable y ausencia de replay.
- **Frontend:** `frontend/tests/email-verification.test.ts` contrato, estados pendiente/verificado/vacío, caducidad, límites, error de red y manejo del fragmento sin POST al cargar. `frontend/e2e/email-verification.spec.ts` en proyecto `public` existente (selección en `frontend/playwright.config.ts`), con contexto propio y contrato de API ficticio como en 039, sin trazas/video ni datos reales; escritorio y 390 px, ES/EN, teclado, claro/oscuro, axe. La integración real de tokens y captura SMTP controlada se verifica en backend, no con una bandeja de correo real en el browser.
- Ejecutar suites aplicables del repositorio y reunir evidencia por cada criterio de la spec. No registrar como completados checks previstos.

| Parte | RF |
|---|---|
| Persistencia, prueba y privacidad | RF-002, RF-005–RF-008, RF-011, RF-014; RNF-001, RNF-003 |
| Registro y Google | RF-001–RF-005, RF-014; RNF-002 |
| Emisión y confirmación HTTP/worker | RF-004–RF-011, RF-014; RNF-001, RNF-002 |
| Entrega opcional 046 | RF-004, RF-012; RNF-003 |
| Interfaz, accesibilidad y documentación | RF-004–RF-009, RF-013; RNF-004 |

## 7. Despliegue y verificación constitucional

Aplicar 071 antes de API/worker y coordinar su actualización: el worker 062 anterior trata toda clase distinta de recuperación como aviso de cambio. Detener los workers viejos, aplicar 071 y arrancar solo workers que despachen las clases nuevas antes de habilitar productores de verificación. Validar `FRONTEND_BASE_URL` y SMTP con la configuración existente. No se elimina ni reescribe una migración aplicada. Desplegar el frontend después de que esté disponible el contrato.

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 Aislamiento por RLS | Sí | Sin tablas de tenant nuevas; RLS y denegación por defecto para la tabla privada; controles de tenant existentes intactos en 046. |
| §2.2 Sin privilegios para saltar RLS | Sí | El rol de aplicación conserva sus privilegios; funciones específicas con `search_path` fijo, sin acceso general a cuenta o tenant. |
| §2.3 Inmutabilidad de lo publicado | No | No se leen ni cambian actas ni versiones con esta función. |
| §2.4 Historial de esquema append-only | Sí | Solo 071; comprobar checksums aplicados. |
| §2.5 Proyección pública mínima | Sí | No añade campos ni datos públicos; la página de enlace no revela estado. |
| §2.6 Sin secretos por defecto fuera de desarrollo | Sí | Sin nuevas variables, secretos ni defaults; reutiliza configuración exigida. |
| §2.7 Plataforma separada y auditada | Sí | No añade acciones ni acceso a datos de cuenta desde plataforma. |
| §2.8 Verificación | Sí | Evidencia de pruebas y checks aplicables antes del cierre; revisión humana. |
| §2.9 Datos/código de demo fuera de producción | Sí | Datos sintéticos en las pruebas; el worker no depende del seed. |
| §4 CI aplicable | Sí | Verificar backend, frontend, infrastructure, security y E2E del PR. |
| §4 Sin secretos/credenciales/datos personales en git | Sí | Pruebas con valores sintéticos; solo hashes persistidos para los códigos. |
| §4 Documentación de comportamiento observable | Sí | README, manual, AGENTS, informe F20 y MEMORY. |
| §4 Pruebas de comportamiento nuevo | Sí | Suite de base de datos, API/worker, frontend y E2E; §6. |
| §4 BD: nueva migración numerada | Sí | 071, sin editar 001–070. |
| §4 BD: RLS y políticas de tablas tenant nuevas | No | No hay tablas tenant nuevas; RLS en la 071 para tabla de cuenta y sin acceso directo. |
| §4 BD: volumen limpio y volumen migrado | Sí | PostgreSQL 17 y recorrido limpio/incremental descritos en §2. |
| §4 BD: sintaxis del migrador | Sí | `sh -n infra/postgres/migrate.sh`. |
| §4 Backend: contexto RLS en la transacción | Sí | Preservar contexto de 046 y fijar el del titular antes de las operaciones de cuenta; comprobar aislamiento. |
| §4 Backend: endpoints públicos sin campos sensibles | Sí | No se añade endpoint de API público; confirmación autenticada y UI pública sin lectura privada. |
| §4 Backend: router registrado en `main.py` | Sí | Registrar bajo `/api/v1`. |
| §4 Backend: pytest y compileall | Sí | `pytest -q`, suite con PostgreSQL, `python -m compileall -q app`, Ruff y Bandit. |
| §4 Frontend: llamadas por `useApi.ts` | Sí | Composable específico sin llamadas directas. |
| §4 Frontend: test, typecheck y build | Sí | `pnpm test`, `pnpm run lint`, `pnpm run typecheck`, `pnpm run build` y `pnpm run typecheck:e2e`. |
| §4 Infra/despliegue: `docker compose config -q` | Sí | Validar los perfiles de desarrollo y producción conforme al runbook, sin cambios en Compose. |
| §4 Infra/despliegue: sin defaults de desarrollo en producción | Sí | No se introducen defaults; mantener validaciones de infraestructura. |
| §4 Dependencias: lockfiles y auditorías | No | Sin dependencias ni cambios de lockfile; el job de seguridad sigue siendo obligatorio. |
