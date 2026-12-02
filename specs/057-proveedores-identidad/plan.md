# Plan — Spec 057: Proveedores de identidad y acceso (F22)

Estado: aprobado el 2026-12-01 a las 16:03 («Apruebo el plan y las tareas»). La spec 057 se aprobó el 2026-12-01.

## 1. Alcance y bloques

- **A · T1–T6:** migración 075, OAuth/OIDC de Microsoft, sesión y TOTP, confirmación de buzón asíncrona y transaccional, y acciones sensibles de Cuenta.
- **B · T7–T10:** login y confirmación de buzón, vinculación y desvinculación desde Cuenta, un recorrido en la vista E2E `public` y documentación.

Se admite Microsoft de trabajo, educación y personal, sin cambiar Google, credenciales locales, altas de organización o permisos. Apple y las políticas de dominio no forman parte del cambio.

## 2. Archivos y responsabilidades

### Base de datos — `infra/postgres/migrations/075_microsoft_identity.sql`

- Conservar `auth_identities` y las garantías de unicidad `(provider, provider_subject)` y `(user_id, provider)` (024). No migrar identidades de Google: se almacena la clave canónica de Microsoft en `provider_subject`.
- Incorporar persistencia privada para las operaciones de buzón de alta y vinculación (el alta aún no tiene usuario; la 071 exige uno y no reenvía a un buzón ya verificado). Usar colas y mecánica de emisión/confirmación de la 053, con un tipo de trabajo propio, digest de un solo uso, expiración y limpieza de intentos y destinatarios. Alta y confirmación escriben `email_verification_source = 'verification_link'`; vincular no borra una verificación previa.
- Añadir funciones de la 075 con guardas de proveedor, identidad y propósito para reto y reautenticación TOTP, establecimiento de contraseña, pruebas de privacidad y desvinculación. Reutilizar las referencias FK a `auth_identities.id` y el consumo de la 072/073; mantener firmas, columnas y semántica de Google. Extender los consumidores de pruebas y el inventario/exportación de cuenta de la 073 cuando asumen solo Google; el borrado existente elimina todas las identidades. Registrar vínculo y desvínculo Microsoft en auditoría de cuenta con referencia interna mínima.
- DB limpia y 074 → 075 deben converger; reejecutar sin cambios, conservar checksums previos y probar con `bracket_app`. Conceder solo ejecución de funciones necesarias, sin acceso directo a secretos/intentos nuevos ni ampliación de grants a Google; `SECURITY DEFINER` con `search_path` fijo, sin `EXECUTE` para PUBLIC y con comprobación de estado de cuenta y sesión. Cualquier dato de organización se consulta bajo el contexto RLS de la transacción.

### Backend

- `backend/app/modules/identity/`: adaptar el patrón de `google_provider`, `google_state`, `google_accounts` y `router`: canje server-side y acotado, destinos internos, intento Redis consumido por `GETDEL` ligado al navegador, separando login, vínculo y reautenticación. Microsoft valida criptográficamente el ID token con JWKS; no copia el modo de análisis de Google, ni toca su contrato.
- `backend/app/modules/email_verification/` y `backend/app/workers/account_email.py`: reutilizar transporte, plantilla y enlace en fragmento de la 053. El worker comprueba vigencia antes de emitir y guarda solo el digest del código; no necesita configuración de Microsoft. No reutilizar directamente el comprobante de la 071, que presupone una cuenta con buzón pendiente.
- `backend/app/modules/totp/` y `backend/app/modules/personal_data/`: integrar el proveedor con los retos y pruebas 054/055, revocar sesiones y pruebas al desvincular y conservar invitaciones, organización opcional y selección de la 056. No dar permisos por el tenant de Microsoft.
- `backend/app/core/config.py`, `.env.example` y Compose: variables `MICROSOFT_*` solo en API; no en runtime público Nuxt ni en el worker. Añadir verificación de firma asimétrica a la dependencia existente de PyJWT y auditarla.

### Frontend y documentación

- `frontend/app/pages/login.vue` y retorno de autenticación: mostrar Microsoft solo si su estado lo habilita; continuar a confirmación, TOTP o destino interno según resultado. Usar `useApi` y no conservar códigos en historial, almacenamiento web ni trazas.
- `frontend/app/pages/email/verify.vue` o vista hermana de confirmación: reutilizar el patrón de fragmento retirado antes de acción explícita. `frontend/app/pages/account/`: gestionar vínculo Microsoft desde Cuenta, enlazar pruebas en TOTP y Privacidad, mantener los controles y mensajes de Google. Todo operable sin organización.
- `frontend/e2e/`, override local/CI y entrada ASGI de `backend/tests/`: recorrido de navegador con backend real y proveedor/mail sintéticos aislados, más pruebas backend focalizadas. `README.md`, `AGENTS.md`, manual y runbook: configuración, uso, verificación y rollback.

## 3. Algoritmo y contratos

```text
inicio → comprobar configuración/flujo, límites y sesión si aplica
       → guardar intento efímero (proveedor, propósito, navegador, nonce,
          PKCE, retorno seguro; cuenta/sesión si aplica) → redirigir a common
retorno → validar navegador/estado y consumir intento una vez
        → canjear código en API en endpoint fijo; verificar firma y claims
        → derivar clave estable; nunca buscar sesión por correo
        → login vinculado: revalidar vínculo/usuario → reto TOTP o sesión 013
        → login no vinculado / vínculo: preparar operación de buzón y envío
        → reautenticación: verificar vínculo, sesión y propósito; no emitir sesión
confirmación explícita → bloquear operación y validar digest, identidad,
                        propósito, navegador, dirección y sesión si vincula
                      → comprobar unicidad y política de nuevo
                      → alta: usuario + vínculo + buzón verificado atómicos;
                        continuar con política 054 y organización opcional
                      → vínculo: insertar, auditar y conservar sesión propia
desvinculación → comprobar contraseña local y paso 055 bajo bloqueo
               → quitar vínculo y revocar sesiones/pruebas dependientes;
                 conservar roles, membresías, buzón y factor
```

**Validación multitenant.** Usar los endpoints v2 `common` de Microsoft para autorización/canje. Obtener metadatos y JWKS por TLS desde destinos Microsoft preconfigurados, nunca desde claims ni cabeceras del token. Un `tid` con forma UUID guía la validación, no acredita identidad: exigir que el `iss` sea exactamente el emisor v2 esperado para ese `tid`, que la clave JWKS corresponda al mismo emisor (incluido el patrón de emisor de Microsoft cuando proceda) y al algoritmo admitido, y que la firma, audiencia, vigencia y `nonce` sean correctos. Admitir el tenant de cuentas personales de Microsoft y los tenants de trabajo/educación; no admitir un emisor arbitrario. Rechazar clave desconocida tras actualización acotada, metadatos inválidos o ausencia de una prueba válida. Inyectar reloj, transporte y caché en las verificaciones probadas.

| Interfaz prevista | Contrato |
|---|---|
| `GET /api/v1/auth/microsoft/status` | Solo `{enabled}`; si falta alguna variable requerida, no se ofrece Microsoft. Google y login local intactos. |
| `POST /api/v1/auth/microsoft/start`, `GET /api/v1/auth/microsoft/callback` | Intento separado para login, vínculo y pruebas TOTP/privacidad; retorno interno, error estable sin datos de terceros o continuación a correo, reto o sesión. Vínculo exige la misma sesión válida de Cuenta. |
| `POST /api/v1/auth/microsoft/email/{request,confirm}` | Solicita enlace y consume prueba con acción explícita, CSRF y contexto temporal de operación; no activa cuenta ni vínculo al recibir el retorno OAuth o al abrir el enlace por sí solo. |
| `GET /api/v1/auth/microsoft/link` y `/account/microsoft` | Estado propio de vínculo y controles de Cuenta, incluso sin Workspace. |
| `POST /api/v1/privacy/account/microsoft/{password,unlink}` | Prueba reciente para establecer contraseña cuando falta; contraseña local válida y TOTP cuando corresponda para desvincular. Reutilizar controles de 055 y su revocación. |

## 4. Decisiones del plan que la spec no fija

| Propuesta | Alternativa descartada y motivo |
|---|---|
| **D1. OIDC:** v2 `common`, ID token firmado, JWKS cacheado con rotación acotada, estado de 600 s, nonce y PKCE S256. | No fijar un tenant ni aceptar un token por correo o porque llegó del canje; se necesitan emisores variables con validación independiente. |
| **D2. Identificador y migración:** `microsoft` + SHA-256 de la tupla canónica, sin ambigüedad, `(iss validado, sub)` de la app. 075 aditiva para persistencia/funciones, no para reemplazar 024; `oid` no es alternativa al resolver. | Evitar mezclar `oid` y `sub`, reescribir Google o usar un índice nuevo; mantener unicidad y evitar almacenar claims redundantes. |
| **D3. Enlace:** reutilizar envío/UX de 053; contexto temporal propio con caducidad de 15 min, navegador y propósito, y sesión válida al vincular. Confirmación explícita y consumo atómico; errores de expiración ofrecen reiniciar en el navegador original. Usar límites existentes por IP/cuenta y límites de solicitud de buzón de la 053 por dirección, sin usar correos como claves en claro. | No emitir sesión provisional ni crear usuario antes de confirmar; no aplicar el token de verificación de cuenta local a un alta sin usuario o a un buzón ya verificado. |
| **D4. Contratos y configuración:** rutas Microsoft separadas como en la tabla. `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_REDIRECT_URI` (fija, HTTPS fuera de desarrollo), todas requeridas y solo API; configuración incompleta deshabilita el proveedor y valores inválidos se rechazan. Interruptor API `MICROSOFT_ONBOARDING_ENABLED`, apagado por defecto, para activar/detener altas y vínculos sin deshabilitar accesos existentes. | No pasar secretos al frontend/worker, abrir URLs de proveedor configurables ni cambiar rutas existentes de Google. |
| **D5. Pruebas sensibles y auditoría:** conservar el cierre de la 055 y usar propósito, sesión, generación y FK vigentes; eventos de Cuenta para vincular y desvincular, no auditoría de organización o plataforma. | No tratar TOTP, buzón ni otro proveedor como sustituto de la contraseña local para desvincular; no registrar claims, códigos ni destinos con prueba. |
| **D6. Despliegue:** 075 → 076 → 077 → worker → API → frontend; todos los workers deben entender el nuevo trabajo y el recordatorio de recuperación Microsoft antes de habilitar Microsoft. Verificar el estado deshabilitado y Google/local primero; después aprovisionar variables privadas, verificar retorno y activar altas/vínculos. | No publicar UI o trabajos que la API/worker anteriores aún no puedan atender. |
| **D7. Rollback:** detener altas/vínculos y cancelar los intentos y trabajos de onboarding pendientes, manteniendo rutas compatibles de login y recuperación de quienes ya usan Microsoft. No volver a una API sin ese acceso mientras existan cuentas dependientes sin vía alternativa comprobada; si la incidencia afecta la seguridad del login, bloquearlo y activar recuperación operativa antes de restaurar el servicio. Solo revertir binarios sin tráfico/colas Microsoft pendientes; conservar 075, vínculos y auditoría, sin relajar guardas. | Bajar solo la UI o quitar variables sin salvaguarda podría bloquear cuentas solo-Microsoft; no revertir esquema ni borrar vínculos para salir del incidente. |
| **D8. E2E:** un recorrido en `public` desde contexto limpio: alta por Microsoft, confirmación explícita y reentrada sin duplicado; el resto en pruebas focalizadas. Usar un proveedor simulado que firma tokens y emula canje/JWKS, inyectado por el entrypoint de pruebas con captura de correo aislada. | Sin proveedor real, sin nuevo proyecto, sin flags de emisor/JWKS de prueba en producción, y sin aumentar 360 s por vista ni 900 s por corrida. |

## 5. Pruebas y cobertura

| Alcance | Evidencia prevista |
|---|---|
| RF-001–RF-002, RNF-001–RNF-002 | Pruebas de configuración y canje; firmas de prueba para cuentas laborales, educativas y personales; error de firma, audiencia, tenant/emisor o nonce, expiración, rotación y cruce Google/Microsoft sin nueva sesión. |
| RF-003–RF-004, RF-008, RNF-001–RNF-002 | PostgreSQL real y worker con correo capturado: alta sin cuenta previa, vínculo incluso con buzón ya verificado, enlace de otro intento o expirado, doble confirmación, concurrencia de unicidad y fallo del worker sin escritura parcial. |
| RF-005–RF-007, RF-009, RNF-003 | PostgreSQL con `bracket_app`, reto y rol efectivo en HTTP y tiempo real, sesiones/pruebas revocadas, contraseña alternativa, borrado y regresiones Google, local e invitaciones; dos organizaciones. |
| RF-001, RF-003–RF-008, RNF-004 | Componentes con estados normal, vacío/error y foco; teclado y axe en ES/EN y claro/oscuro, 390 px y escritorio. E2E navegador con backend real y transporte simulado; medir arnés integral y por vista (360/900 s). |

El entrypoint se extiende bajo `backend/tests/`, como `realtime_e2e_server.py`: rechazo fuera de `DEVELOPMENT_ENVS`, inyección de transporte solo desde el override de pruebas, claves/códigos sintéticos y destinatarios aislados, sin traces ni artefactos con pruebas. La API valida la firma y ejecuta la persistencia real; el mock no sustituye esas guardas.

## 6. Verificación constitucional

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1–2.2 RLS/rol de aplicación | Sí | Cuenta y proveedores no dan permisos tenant; RLS transaccional para membresías y pruebas con `bracket_app`, grants estrechos, sin BYPASSRLS. |
| §2.3 Inmutabilidad | Sí | No se escriben actas, resultados ni versiones. |
| §2.4 Esquema append-only | Sí | 075 nueva; sin editar 001–074, sin revertir ni reescribir identidades previas. |
| §2.5 Proyección mínima | Sí | Solo disponibilidad a público; no identificadores, correos ni credenciales. |
| §2.6 Secretos | Sí | Inyección solo API; sin defaults de secreto y sin fixtures funcionales fuera de desarrollo. |
| §2.7 Plataforma separada y auditada | Sí | No introducir facultades globales ni de organización; auditoría separada de Cuenta. |
| §2.8–2.9 Verificación y demo | Sí | Evidencia rojo→verde, CI y fixtures aislados en desarrollo. |
| §4 CI, pruebas, datos y documentación | Sí | Jobs aplicables y runbook; no se registran datos personales ni pruebas en repositorio/evidencia. |
| §4 BD | Sí | PostgreSQL limpio/incremental, reejecución, checksums y `sh -n infra/postgres/migrate.sh`; no hay tablas tenant nuevas. |
| §4 API/backend | Sí | Router montado en el existente, RLS en transacción, `pytest -q`, Ruff, Bandit y `python -m compileall -q app`. |
| §4 Frontend | Sí | `useApi`, lint, test, typecheck, typecheck:e2e y build. |
| §4 Infra/despliegue | Sí | Validar Compose base y producción, contrato de variables, ausencia de valores de desarrollo y bloqueo de arnés en producción. |
| §4 Dependencias y auditorías | Sí | Actualizar requisitos de firma según convención, sin cambios frontend de dependencias; pip-audit, filtro pnpm constitucional, Gitleaks y escaneo CI. |

## 7. Desviaciones y bloqueos de implementación

- Bloque A: el filtro de dependencias del PR documental #162 también rechaza el manifiesto y el lockfile de frontend, idénticos en `main`: `ws` < 8.23.0 (GHSA-37g9-w4hg-h9qr) y `minimatch` < 11.0.7 (GHSA-cf2h-pxjq-68xw). Se deja su actualización fuera del bloque A; CI no se considera verde.
