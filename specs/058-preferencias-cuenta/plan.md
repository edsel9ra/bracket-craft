# Plan — Spec 058: Tema y preferencias sincronizados con la cuenta (F23)

Estado: aprobado el 2026-12-03 («Apruebo el plan y las tareas»). La spec se aprobó el 2026-12-03.

## 1. Alcance y bloques

- **Bloque A — BD y backend:** migración 078 (siguiente número libre en `origin/main` al redactar, después de 077); persistencia personal, exportación/borrado 055 y API privada sin membresía obligatoria.
- **Bloque B — frontend, E2E y documentación:** separar presentación local y de cuenta, gestionar el ciclo de sesión, ofrecer guardado explícito y verificar navegación privada y pública. Sin sincronización en vivo ni cambios de permisos, sesiones de autenticación, contenido público o diseño de la 032.

## 2. Archivos y responsabilidades

### Base de datos — `infra/postgres/migrations/078_account_preferences.sql`

- Crear `public.account_preferences` con `user_id UUID` como PK y FK a `users`, `theme` nullable limitado a `dark|light|system` y `locale` nullable limitado a `es|en`. Exigir al menos un valor no nulo por fila. Sin prefijar valores, sin backfill desde cookies, sin organización, histórico, marcas de sincronización ni datos de dispositivo.
- Habilitar y forzar RLS con política de titular basada en `app.current_user_id` (lectura y escritura). Revocar acceso directo de `PUBLIC` y `bracket_app`; exponer solo rutinas de lectura y merge acotadas al dueño de una sesión válida, con ejecución solo para `bracket_app`. Usar `SECURITY DEFINER` en esas rutinas para reutilizar el bloqueo existente sin ampliar permisos directos a tablas ni al bloqueo interno: fijar `search_path` seguro, cualificar nombres y filtrar explícitamente por el titular resuelto y autenticado, incluso si el dueño de la rutina puede saltar RLS. No conceder al rol de aplicación privilegios de propietario, superusuario ni `BYPASSRLS`.
- Reusar `lock_account_totp_session` para revalidar el titular activo y la sesión, y tomar los bloqueos existentes de cuenta/sesión en el mismo orden que la 055. El nombre de esa función no implica pedir TOTP adicional. Actualizar solo claves presentes mediante un merge atómico en SQL; resolver dos escrituras del mismo campo por orden de confirmación en BD, no por reloj del cliente ni por orden de llegada de las respuestas (RF-003, RF-006, RF-007, RNF-001).
- Redefinir en 078 las versiones vigentes de `privacy_export_account` y `privacy_erase_account` de la 075, conservando firmas, pruebas por proveedor, permisos y condiciones de la 055/057. Añadir únicamente las preferencias confirmadas al JSON que ya está autorizado y eliminarlas dentro de la misma transacción de borrado. La 055 anonimiza la fila de usuario en vez de eliminarla; una FK no sustituye ese borrado explícito. La serialización con el guardado impide recrear datos tras borrar la cuenta (RF-010).

### Backend

- `backend/app/modules/account_preferences/{router,schemas,service}.py` y registro en `backend/app/main.py`: contrato privado y cerrado, modelos estrictos, manejo de sesión inválida y error de contexto. Usar `get_current_user_id`, `get_session_id` y `set_rls_context(db, None, user_id)` dentro de cada transacción, antes de llamar a SQL. No usar resolución de membresía ni aceptar un ID de cuenta como objetivo de la operación. `X-Organization-ID`, si llega por `useApi`, no selecciona ni autoriza al titular.
- Reutilizar middleware CSRF. Añadir las escrituras al inventario de esquemas estrictos si corresponde. Mantener sin cambios los contratos de sesión, login, TOTP y rutas públicas, y el flujo HTTP de privacidad. Sin eventos, outbox, worker, Socket.IO, dependencias, variables ni secretos nuevos.

### Frontend y documentación

- `frontend/app/composables/useAccountPreferences.ts` y `utils/accountPreferences.ts`: API vía `useApi`, resolución pura por campo y estado de guardado. `app.vue` inicia, tras hidratar, la lectura no bloqueante cuando se conoce la sesión fuera del ámbito público. Reutilizar el indicador de identidad de `stores/auth.ts` solo como pista: confirmar el dueño con la respuesta privada de la API y vigilar la identidad y la generación de sesión, no la organización. Sin sondeo, listeners de foco ni eventos entre pestañas. Nunca iniciar esa lectura desde una vista pública ni incluir preferencias de cuenta en su hidratación. Si se pasa de público a una ruta no pública en un documento nuevo, cargar entonces. Retirar la capa privada al vencer el plazo confirmado o al observar pérdida de sesión (incluido 401), sin sondear revocaciones remotas.
- `useTheme.ts` y `useI18n.ts` conservan las cookies `bc_theme` y `bc_locale` como origen local y primera presentación; la capa de cuenta confirmada solo vive en memoria y se aplica fuera de vistas públicas. Separar estado/resolución de las peticiones, sin dependencias circulares con auth. Mantener sincronizados el tema declarado, la etiqueta de color y `lang` con el valor efectivo; el modo Sistema sigue el esquema de cada dispositivo. En `ThemeSwitcher.vue`, `LanguageSwitcher.vue`, `PublicPreferences.vue` y `WorkspaceShell.vue`, distinguir controles locales y de cuenta sin cambiar la disposición de la 032; conservar el foco al cambiar valor.
- `frontend/app/pages/account/preferences.vue` usa el middleware de sesión (no el de Workspace). Añadir acceso «Preferencias» desde Cuenta en escritorio/móvil y desde el alta inicial `organization.vue` para titulares sin membresía. Formulario con valores etiquetados, estado efectivo y de guardado por campo, confirmación explícita, errores ES/EN y reintento manual. Los cambios sin confirmar no se muestran como sincronizados.
- `README.md`, `AGENTS.md`, `docs/manual-usuario.md`, `docs/despliegue-preferencias-cuenta.md` y `MEMORY.md` al cerrar la implementación: explicar ámbitos, fallos y recuperación, orden de despliegue y procedimiento de vuelta atrás.

## 3. Algoritmo y contratos

```text
lectura/escritura API:
  validar sesión; en PATCH validar CSRF, cuerpo y coincidencia del titular esperado
  comenzar transacción, fijar RLS con cuenta autenticada y sin organización
  comprobar de nuevo titular y sesión activa mediante el bloqueo de cuenta/sesión
  GET: leer solo la fila del titular, o devolver ambos campos sin guardar
  PATCH: fusionar las claves presentes; devolver el estado confirmado tras commit

presentación:
  en público o sin sesión reconocida, por campo: local válido > valor por defecto
  fuera de público, con lectura confirmada del titular: cuenta > local válido > valor por defecto
  cargar al iniciar/restaurar sesión o al entrar por primera vez en ámbito no público
  antes de aplicar una respuesta, comprobar identidad y generación de sesión
  descartar respuestas obsoletas (incluidas lecturas iniciadas antes de un guardado confirmado)
  al salir o perder sesión, retirar la capa privada y conservar los valores locales
  al guardar, enviar solo campos editados; aplicar respuesta confirmada, no el borrador
  al fallar, conservar el último valor confirmado al escribir o usar el local al leer
```

La resolución, validación y combinación de campos no leen el reloj. La API calcula el tiempo restante con el menor vencimiento entre sesión y credencial verificada, pasando el instante actual como argumento a la función pura. El cliente programa un único vencimiento local, descontando la espera de la petición, sin refresco automático; las comparaciones aceptan el tiempo transcurrido como argumento para probarlas sin esperas. No se añaden marcas de última escritura. Cada documento recupera la cuenta al reabrirse o recargarse fuera de vistas públicas; cambiar de organización o volver a primer plano no desencadena una sincronización.

| Interfaz | Contrato previsto |
|---|---|
| `GET /api/v1/account/preferences` | Solo sesión propia, sin membresía. 200 `{user_id, theme, locale, session_remaining_ms}`; un ajuste no guardado vale `null`. El cliente verifica `user_id` y usa la vigencia solo para retirar la capa privada; no se devuelve identificador de sesión ni credencial. 401 si la sesión no es válida. |
| `PATCH /api/v1/account/preferences` | Cuerpo estricto `{expected_user_id, theme?, locale?}`, al menos un ajuste; se rechazan campos extra, nulos explícitos y valores fuera de catálogo (422, sin reflejar el cuerpo recibido). `expected_user_id` es una precondición antisesión obsoleta, no el destino del cambio: 409 `ACCOUNT_PREFERENCES_CONTEXT_CHANGED` si no coincide con el titular autenticado. 200 con el mismo contrato de GET tras el commit; 401 sin sesión y 403 si falla CSRF. En todos los rechazos no se escribe. Las respuestas privadas llevan `Cache-Control: no-store`; ni errores ni logs incluyen los valores de presentación de la cuenta. |
| `/account/preferences` y controles existentes | En Cuenta, guardar solo los campos seleccionados explícitamente, incluso si coinciden con un valor local que aún no está guardado. Mostrar guardado, error y reintento sin escribir cookies de preferencias locales. Los controles existentes de una superficie autenticada no pública usan guardado explícito de cuenta según D2. En público o sin sesión, conservan el cambio local. |
| Exportación/borrado 055 | El JSON autorizado conserva `schema_version: 1` y añade `account.preferences` si existe al menos un valor guardado; dentro solo figuran las claves guardadas `theme` y/o `locale`. El borrado retira la fila sin tocar cookies locales ni historial deportivo. Las proyecciones públicas no añaden campos. |

Las lecturas se deduplican durante una misma sesión del documento; el cliente serializa los guardados en ese documento y descarta respuestas de otro titular o sesión. En dos documentos concurrentes el merge no pierde cambios en campos distintos. Si el contexto de titular no coincide, no reenviar automáticamente al nuevo titular; si la respuesta se pierde, permitir reintento explícito sin anunciar éxito.

## 4. Decisiones del plan que la spec no fija

| Propuesta | Alternativa descartada y motivo |
|---|---|
| **D1. Pantalla «Preferencias» en Cuenta**, con botón «Guardar» y acceso desde el menú de cuenta y desde la pantalla de alta inicial de organización. | Integrarlo solo en el menú de Workspace dejaría fuera a quien no tenga organización; mezclarlo en Privacidad confundiría presentación con exportación y borrado. |
| **D2. Selectores existentes:** en una superficie no pública con sesión confirmada, indicar que cambian la cuenta; elegir explícitamente un valor guarda solo ese ajuste. En público o sin sesión, conservan su función local. | Mantenerlos siempre locales haría que parecieran no responder si la cuenta ya tiene un valor prioritario. Quitarlos o trasladarlos cambiaría el diseño de la 032. |
| **D3. Sin acción de borrar un ajuste guardado individualmente en esta entrega.** En Cuenta se puede reemplazar cada valor, y si aún no hay valor se puede guardar el que ya se ve. | Añadir «Volver a usar este navegador» exigiría decidir y probar el significado de borrar un campo en todos los dispositivos; la spec no lo solicita. |
| **D4. Presentación inicial local en una apertura nueva**, también fuera de las vistas públicas; una vez confirmada la sesión y leídos los ajustes, se aplica la cuenta sin bloquear el acceso. Ante fallo de guardado se mantiene el último valor confirmado y se ofrece reintento manual. | Esperar antes de mostrar la pantalla convertiría la sincronización en requisito de acceso; persistir una copia privada en el navegador arriesga mostrarla a otra persona. |
| **D5. Exportación:** las preferencias se añaden al JSON de cuenta existente y solo aparecen los ajustes efectivamente guardados. | Exportar valores locales/predeterminados los presentaría como datos de cuenta; un archivo nuevo o romper la versión del formato no es necesario para una adición. |
| **D6. Si la cuenta cambia en otra pestaña antes de guardar, rechazar el cambio y no trasladar el borrador a la cuenta nueva.** | Guardar sobre la cuenta de la cookie actual sin comprobar el titular que abrió el formulario podría aplicar preferencias a una persona distinta. |

## 5. Pruebas y cobertura

| Requisitos | Evidencia prevista |
|---|---|
| RF-001, RF-005, RF-009; RNF-002–RNF-004 | Unitarias de valores locales válidos, ausentes e inválidos, ruta/sesión públicas, ausencia de consultas privadas, primer render local y Sistema por dispositivo. E2E con vista pública anónima y autenticada, sin cambios de contenido. |
| RF-002–RF-003, RF-006, RF-008; RNF-001–RNF-002 | PostgreSQL 17 con `bracket_app`: dos titulares y dos organizaciones, sin membresía, admin sin acceso ajeno, sesión revocada, merge concurrente y rechazo inválido. API con sesión y CSRF reales, contratos privados y sin cambios en login/Workspace. Frontend: estado vacío, guardado por campo, error y reintento. |
| RF-004, RF-006–RF-008; RNF-002–RNF-004 | Composables: prioridad por campo, fallo no bloqueante, recarga/reapertura, cambios de organización sin relectura, ninguna actualización en directo, cuenta alterna y resultados tardíos. E2E: la segunda sesión no cambia sin recargar; al recargar recupera lo guardado. |
| RF-010; RNF-001–RNF-002 | Suites 055/057 en PostgreSQL: JSON privado compatible con cuenta vacía/parcial/completa, eliminación atómica y carrera guardado/borrado, sin afectar a otra cuenta, cookies o historial deportivo. |

Probar migración real limpia, incremental 077 → 078 y reejecución sin cambios en checksums existentes. Unitarias rojo→verde por tarea; E2E de un recorrido en el proyecto `workspace` existente con dos contextos, cuenta/organización aisladas y pila local del arnés. Comprobar teclado/axe y 390/800/1440 px con cobertura focalizada y pruebas existentes. No subir límites de 360 s por vista ni 900 s por corrida. Registrar status por vista y total; ejecutar los checks agregados de backend, frontend, infraestructura, seguridad y E2E.

## 6. Despliegue y rollback

1. Aplicar 078 antes de desplegar la API, luego desplegar el frontend. No hay cambio de worker ni transformación de cookies. Verificar una cuenta sin preferencias, un guardado y recarga, y los flujos autorizados de exportación/borrado.
2. Para retirar la sincronización, volver primero al frontend anterior y después a la API anterior si hace falta. Mantener 078: los procedimientos conservan firmas para que la API anterior pueda exportar y borrar preferencias guardadas, aunque no ofrezca edición. No revertir migraciones, borrar configuraciones ni alterar la sesión o el historial deportivo; si el defecto está en SQL, corregir con una migración posterior. La 032 sigue disponible localmente.

## 7. Verificación de constitución

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 Aislamiento tenant | Sí | Preferencias de cuenta sin ámbito organizativo; RLS de titular y pruebas de dos cuentas/organizaciones sin privilegios cruzados. |
| §2.2 Rol sin bypass | Sí | `bracket_app` no cambia de privilegios globales y no recibe acceso directo a la tabla. Rutinas acotadas a titular/sesión, sin ejecución pública. |
| §2.3 Inmutabilidad | Sí | No se escriben actas, clasificaciones ni proyecciones deportivas. La regresión 055 preserva su historial. |
| §2.4 Esquema append-only | Sí | Solo 078 nueva; se verifica 077→078, limpia y reejecución con checksums anteriores intactos. |
| §2.5 Proyección mínima | Sí | No se añade ningún campo público ni se personaliza con identidad; la presentación pública es local. |
| §2.6 Secretos | Sí | Sin configuraciones nuevas ni defaults de desarrollo en producción. |
| §2.7 Plataforma separada | Sí | Sin nuevo permiso ni operación de plataforma; el ajuste personal no abre acceso ajeno ni cambia auditoría. |
| §2.8 Verificación | Sí | Evidencia reproducible por tarea; no declarar listo sin CI, revisión humana y aprobación. |
| §2.9 Datos demo y desarrollo | Sí | Fixtures aisladas del arnés de pruebas, no código ni datos de prueba accesibles en producción. |
| §4 General: CI, secretos, documentación y pruebas | Sí | Jobs backend/frontend/infraestructura/seguridad/E2E; sin datos reales, actualizar docs y registrar pruebas funcionales, errores y regresiones. |
| §4 BD: número, RLS, limpia/incremental y sintaxis | Sí | 078, política instalada en la misma migración, PostgreSQL real y `sh -n infra/postgres/migrate.sh`. |
| §4 API: contexto, exposición, router y suites | Sí | Contexto en transacción, API privada `no-store`, registro del router, `pytest -q` y `python -m compileall -q app`. |
| §4 Frontend: cliente y checks | Sí | `useApi`; `pnpm test`, lint, typecheck, build y typecheck E2E. |
| §4 Despliegue y configuración | Sí | Validar `docker compose config -q` en desarrollo y producción; sin defaults ni variables nuevas. Verificar orden y vuelta atrás. |
| §4 Dependencias y auditoría (§3.4/§3.5) | Sí, auditoría; no cambios de dependencias | Mantener lockfiles, versiones y auditorías del CI; no excluir hallazgos ni cambiar filtros. |
