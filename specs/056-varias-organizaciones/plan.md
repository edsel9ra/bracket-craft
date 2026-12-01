# Plan — Spec 056: Crear y cambiar entre organizaciones (F21)

Estado: aprobado el 2026-12-01 («Apruebo el plan y las tareas.»). La spec se aprobó el 2026-11-30.

## 1. Alcance y bloques

- **Bloque A:** migración 074, alta adicional autenticada, límites y regresión de identidad y acceso.
- **Bloque B:** formulario y selección, aislamiento en el cambio, un recorrido de navegador y documentación de despliegue.

El 409 «La cuenta ya tiene una organización» pertenece al handler de `POST /organizations` de la spec 013. No es una guarda de la migración 013 ni de `create_organization_with_owner`, que ya admite más de una organización por cuenta. La 074 amplía esa función con una sobrecarga específica para el alta adicional, sin editar la 013 ni cambiar la firma de tres argumentos que usan el alta inicial y el registro local.

## 2. Archivos y responsabilidades

### Base de datos — `infra/postgres/migrations/074_additional_organization.sql`

- Definir con `CREATE OR REPLACE FUNCTION` la sobrecarga `public.create_organization_with_owner(p_org_name TEXT, p_org_slug TEXT, p_owner_id UUID, p_session_id UUID)`, sin argumentos por defecto. La identidad y la sesión proceden del token validado por la API, no del cuerpo. En SQL, exigir coincidencia del titular con el contexto de usuario y con la sesión; revalidar cuenta y sesión activas y una membresía activa en alguna organización activa, no necesariamente la seleccionada. Mantener estables las filas que acreditan esos estados hasta confirmar la transacción, sin exigir fila de rol en el origen.
- Delegar la creación atómica de organización, membresía y rol a la firma de tres argumentos. Fijar `search_path` seguro, revocar ejecución a `PUBLIC` y concederla solo a `bracket_app`, sin acceso directo nuevo, tablas nuevas, cambio de políticas RLS ni `BYPASSRLS`. Mantener el índice `uq_organizations_slug_ci`. Probar la 074 limpia, incremental desde 073 y reejecutada, con los checksums anteriores intactos (RF-001–RF-004, RNF-001–RNF-002).

### Backend

- `backend/app/modules/organizations/router.py`, `schemas.py` y `errors.py`: añadir el alta adicional al router existente, ya registrado en `backend/app/main.py`. Reusar `OrganizationCreateRequest`, `OrganizationSummaryResponse`, `OrganizationSlugTaken` y `ordered_organizations` donde corresponda; no cambiar `POST /organizations`, `GET /organizations` ni las respuestas de sesión (RF-001–RF-005, RF-008).
- Reusar `get_current_user_id` y `get_session_id` de `backend/app/core/security.py`, `set_rls_context` de `database.py` y `enforce_rate_limit` de `rate_limit.py`; mantener CSRF del middleware global de `main.py` antes de escribir. No depender de `get_auth_context` para crear: eso exigiría un rol en el origen y podría bloquear por TOTP. Sí mantener las comprobaciones de membresía y TOTP de la 054 al acceder al Workspace por HTTP y al establecer o autorizar el tiempo real privado (RF-001–RF-002, RF-006–RF-008).
- La 053 no exige correo confirmado para el registro, el login, el alta inicial, el Workspace ni las invitaciones; condiciona los avisos opcionales por correo. El alta adicional tampoco consultará ni cambiará el estado de verificación; no emitirá pruebas de correo o sesiones nuevas ni cambiará la entrega de avisos de la 046. No hacen falta trabajos diferidos, eventos de dominio ni cambios de worker.

### Frontend y documentación

- `frontend/app/pages/organization/new.vue`, `pages/organization.vue`, `pages/account/totp.vue`, `components/WorkspaceShell.vue` y `composables/useI18n.ts`: añadir «Crear otra organización» al Workspace y a la pantalla de configuración cuando TOTP bloquea el Workspace. Aplicar el middleware de sesión al formulario (no el de Workspace) y ofrecer la acción si la lista propia no está vacía, sin sustituir la comprobación del servidor. Reutilizar formulario y validación sin quitar la guarda del alta inicial. Usar componentes UI con import explícito, Composition API y ES/EN (RF-001, RF-004–RF-005, RNF-003).
- `frontend/app/stores/auth.ts`, `composables/useOrganizationSwitch.ts` y `composables/useRealtime.ts`: enviar el alta por `useApi`, refrescar la lista sin seleccionar primero otro tenant, y pasar el nuevo UUID al mismo flujo que usa el selector. Reutilizar su limpieza y validación del Workspace y `totpRedirect` de la 054. Renovar la conexión privada mediante el observador de contexto existente, invalidar respuestas o eventos tardíos del origen y no cargar su estado con el UUID del destino. Distinguir alta rechazada de alta confirmada seguida de un fallo de acceso, para no pedir un segundo envío. Conservar la selección recordada y el flujo inicial (RF-004–RF-008, RNF-001–RNF-004).
- Actualizar `README.md`, `AGENTS.md`, `docs/manual-usuario.md` y `MEMORY.md` al cerrar la implementación; documentar límites, relación con la 053/054 y cómo desplegar o volver atrás.

## 3. Algoritmo y contratos

```text
validar identidad de sesión, CSRF y cuerpo
limitar intentos por cuenta e IP fuera de la transacción de escritura
en transacción:
  fijar contexto RLS de cuenta (sin organización)
  revalidar sesión, cuenta y una membresía activa elegible
  crear organización, membresía y rol de propietario, todo o nada
  fijar contexto RLS de la organización creada y leer su resumen desde la lista propia
tras commit: devolver resumen privado
cliente: incorporar el resultado, actualizar lista y seleccionar por UUID
  acceso permitido → Workspace de la nueva organización
  TOTP_REQUIRED → configuración de la 054, sin acceso privado previo
```

Reutilizar la normalización, validación de identificador y selección como funciones puras; no añadir relojes al cliente ni a la lógica pura. Los límites y la vigencia usan el reloj del mecanismo de seguridad existente.

| Interfaz | Contrato previsto |
|---|---|
| `POST /api/v1/organizations/additional` | Sesión propia, cuerpo cerrado `{name, slug}`; 201 `{id, name, slug, organization_user_id}` con `Cache-Control: no-store`. 401 sesión inválida, 403 si falla CSRF o falta membresía elegible, 409 de slug con `ORGANIZATION_SLUG_TAKEN`, 422 datos inválidos. 429 con `Retry-After` o 503 si no se puede limitar. Los rechazos no escriben datos y los fallos transaccionales se revierten. Si se pierde la respuesta, no anunciar éxito ni reenviar automáticamente; comprobar la lista propia antes de reintentar. |
| `/organization/new` | Formulario autenticado, estados de envío, error y resultado; no requiere Workspace para abrirlo. TOTP solo en el destino cuando se exige por rol. |
| Rutas existentes | Login local, Google, segundo paso, sesión, lista, selección, primer alta e invitaciones mantienen sus contratos. Plataforma y proyección pública no cambian. |

## 4. Decisiones del plan que la spec no fija

| Decisión propuesta | Alternativa descartada y motivo |
|---|---|
| **D1. Rutas:** `/organization/new` y `POST /api/v1/organizations/additional`, en el router existente; la 074 añade una sobrecarga SQL específica. | Reusar el mismo POST ampliaría silenciosamente el contrato de la 013 y dificultaría revertir solo el alta adicional. |
| **D2. Límite:** 5 intentos por 3600 s tanto por ID de cuenta como por IP, bucket exclusivo, con 429 y `Retry-After`; 503 si Redis no puede limitar. | Una cuota restringiría el total; un contador local a la instancia o al tenant sería eludible al cambiar de contexto. El limitador existente comparte la cifra entre las dos claves; no requiere variables nuevas. |
| **D3. Nombre y slug:** ambos de 2–100 caracteres; se permiten nombres repetidos y se mantiene el slug explícito, letras minúsculas ASCII, dígitos y guiones, único sin distinguir mayúsculas. Reutilizar validación y código de colisión existentes. | Un slug automático o un nombre único impondrían restricciones y contratos nuevos. |
| **D4. Auditoría:** no incorporar un evento nuevo a la auditoría de organización ni a la de plataforma. Conservar los registros operativos existentes sin payload ni datos sensibles. | No es una actuación de plataforma y no hay un nuevo requisito de auditoría de negocio; no publicar identidades o datos operativos en catálogos de otros tenants. |
| **D5. Despliegue:** 074 → API → frontend; sin cambio de worker, variables o dependencias. Escalonar y verificar primer alta, alta adicional y entrada con/sin TOTP. | Publicar el formulario antes de la API o la API antes de la función SQL deja una ruta inoperante. |
| **D6. Rollback:** si falla la validación, cerrar el POST adicional durante el corte; retirar la UI y volver a la API anterior, conservando la 074 y el acceso autorizado a las organizaciones confirmadas por el selector existente. No relajar TOTP, CSRF ni los límites para recuperar el servicio. | Desaplicar una migración o borrar organizaciones perdería historial y datos legítimos. |
| **D7. E2E:** un solo recorrido nuevo en la vista existente `workspace` con la sesión preparada; matriz de límites y roles en suites focalizadas. | Multiplicar proyectos o recorrer todos los casos en navegador pone en riesgo el presupuesto sin mejorar la cobertura del contrato. |

## 5. Pruebas y cobertura

| Alcance | Evidencia prevista |
|---|---|
| RF-001–RF-004, RNF-001–RNF-002 | `test_migration_074.py` y `test_organizations_additional*.py`: PostgreSQL real con `bracket_app`, permisos, titular sin rol privilegiado, sesión revocada, organización/membresía inactivas, correo pendiente, colisión concurrente, transacción sin residuos y no alterar el origen. Dos pruebas de límite independientes, Redis indisponible, CSRF y cuerpos inválidos. |
| RF-005–RF-008, RNF-001–RNF-004 | Regresiones `test_organizations_create*.py`, `test_totp_role_gates.py` y `test_organizations_order.py`; pruebas frontend de acceso normal, lista vacía, alta rechazada y recuperación tras alta confirmada, TOTP, ida/vuelta entre organizaciones, respuestas tardías y conexión privada. Reusar `organization-create.test.ts`, `organization-selection.test.ts`, `totp-management.test.ts` y `realtime-private-context.test.ts` como regresiones. |
| RNF-003–RNF-004 | `frontend/e2e/additional-organization.spec.ts` en el proyecto `workspace`: alta, nueva seleccionada y regreso a la anterior, usando nombre/slug sintéticos y sesión del setup. Comprobar teclado y axe; cubrir ES/EN, ambos temas y 390 px/escritorio con comprobaciones focalizadas. Medir la corrida integral con el arnés actual, topes de **360 s por vista y 900 s por corrida**, sin tocar workflow, timeouts ni reintentos. |

## 6. Verificación constitucional

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1–2.2 RLS y rol de aplicación | Sí | Contexto transaccional y chequeo de identidad/membresía; grants estrechos, sin `BYPASSRLS`. |
| §2.3 Inmutabilidad | Sí | No escribir torneos, actas, versiones ni resultados. |
| §2.4 Esquema append-only | Sí | 074 nueva; no modificar 001–073 ni revertir sus datos. |
| §2.5 Proyección pública mínima | Sí | No ampliar campos ni rutas públicas. |
| §2.6 Secretos | Sí | No introducir variables, secretos o defaults. |
| §2.7 Plataforma separada y auditada | Sí | Alta propia sin permisos de plataforma; sus rutas y auditoría quedan intactas. |
| §2.8 Verificación y §2.9 demo | Sí | Pruebas y CI; datos sintéticos solo en entornos de prueba. |
| §4 CI, pruebas, documentación y privacidad | Sí | Backend, Frontend, Infrastructure, Security y E2E aplicables; documentación de usuario, sin secretos, PII ni sesión en artefactos. |
| §4 BD | Sí | Comparar limpia e incremental, reejecución y checksums; sin tablas tenant nuevas; `sh -n infra/postgres/migrate.sh`. |
| §4 API/backend | Sí | Transacción con `set_rls_context`, router ya registrado, sin campos públicos nuevos; pytest con y sin opt-in de BD, Ruff, Bandit y `compileall`. |
| §4 Frontend | Sí | `useApi`, lint, test, typecheck, typecheck:e2e y build. |
| §4 Infra/despliegue | Sí | `docker compose config -q` y `docker compose -f docker-compose.yml -f docker-compose.production.yml config -q` con el entorno de verificación correspondiente; orden y rollback en D5–D6, sin defaults nuevos. |
| §4 Dependencias y auditorías | Sí | Sin cambios de lockfiles; comprobar pip-audit, auditoría frontend constitucional, Gitleaks y Trivy. |
