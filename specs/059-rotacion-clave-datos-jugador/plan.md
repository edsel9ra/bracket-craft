# Plan — Spec 059: Rotación de la clave de datos de jugador

Fecha: 2026-12-03. Estado: aprobado el 2026-12-03 («Apruebo el plan y las tareas»). La spec 059 se aprobó el 2026-12-03. Las decisiones de este plan no amplían el alcance a TOTP ni a webhooks.

## 1. Alcance y bloques

- **Bloque A — CLI, BD y verificación:** entrada privilegiada one-off, recifrado y HMAC atómicos, verificación antes y después del commit, regresiones de aislamiento y de los flujos existentes.
- **Bloque B — Operación, recuperación y documentación:** cierre y reapertura, inventario y restauración, ensayo aislado, README/AGENTS/runbook y controles de entrega. No hay pantallas, rutas HTTP, eventos, cambios de worker ni permisos de producto nuevos.

## 2. Archivos y responsabilidades

### Base de datos — sin migración 079

- En `origin/main` (`04d26fbc`), la siguiente numeración libre es 079 tras `078_account_preferences.sql`. **No se usa 079**: no cambian formato, columnas, índices, RLS, grants ni funciones persistentes. PostgreSQL ya tiene `pgcrypto`. No se añade ninguna función `SECURITY DEFINER` para la rotación.
- Se actualizan únicamente `players.{national_id_encrypted,national_id_hmac,birth_date_encrypted}` y `player_privacy_requests.recipient_email`; la restricción de anonimización y el índice único por organización/tipo/país/HMAC permanecen activos. `privacy_export_player` de la 073 conserva su contrato y sus guardas. Las tablas conservan `FORCE ROW LEVEL SECURITY`.
- La CLI se conecta con una credencial administrativa existente capaz de operar sobre ambas tablas con RLS forzada (como el administrador usado por el backfill de la 002). Es distinta de la credencial de runtime. No se cambia el rol `bracket_app`, ni se añaden credenciales administrativas a procesos de larga duración. La CLI rechaza una conexión no administrativa; el acceso al entorno one-off y a los secretos se restringe a Operación de infraestructura.

### CLI y verificación

- `backend/scripts/rotate_player_data_key.py`: módulo de la imagen backend ejecutado una sola vez, sin levantar sus dependencias de Compose. Provee `rotate` y `verify`; usa SQL parametrizado en una conexión administrativa dedicada y no usa la sesión de aplicación, el router ni el worker. Reutiliza PostgreSQL y el driver ya instalados.
- `backend/tests/test_player_data_key_rotation.py`: contrato de entrada/salida (sin BD) e integración con PostgreSQL de los dos comandos. Los tests de alta/importación, permisos y exportación de la 055 prueban el comportamiento con el rol real de runtime.
- `docs/rotacion-clave-datos-jugador.md`, README y AGENTS: procedimientos y referencias para la prevalidación, el corte, la decisión de recuperación, la gestión de copias y la reapertura. Los identificadores de ejecución y las pruebas de restauración se conservan fuera del repositorio, sin material secreto. `MEMORY.md` se actualiza en las fases SDD correspondientes.

## 3. Algoritmo y contratos

### Contrato de la CLI

| Modo | Entradas y restricciones | Resultado observable |
|---|---|---|
| `python -m scripts.rotate_player_data_key rotate` | Conexión administrativa explícita (`DATABASE_ADMIN_URL`, sin fallback a `DATABASE_URL`) y dos secretos externos efímeros de solo lectura, anterior y nuevo. Sin claves en argumentos, sin fallback de desarrollo, sin aceptar la misma clave como anterior y nueva. | Cero solo tras confirmar la transacción, con totales verificados por tipo y nulos preservados. Sin datos que acrediten la clave anterior, no hay escritura ni rotación acreditada. Entradas inválidas, bloqueos, errores de integridad y commit incierto son resultados no exitosos, con diagnóstico saneado; un commit incierto no autoriza otro intento a ciegas. |
| `python -m scripts.rotate_player_data_key verify` | La misma vía administrativa, pero solo con la clave que se quiere activar. Lee una imagen consistente sin escribir; valida los campos y el HMAC de todos los registros en alcance. | Recoge totales para cotejar con `rotate`. Sin datos en alcance, informa «sin datos para validar la clave»; no acredita una clave por un conteo vacío. |

La salida no contiene valores, filas, HMAC, textos cifrados, DSN ni excepciones crudas del driver. Las dos claves juntas se montan solo para el proceso `rotate`; no se publican en el archivo de ejemplo ni se ponen a disposición de herramientas de CI. El runbook exige comprobar que la sesión y la infraestructura no registran parámetros, errores detallados de SQL ni trazas que puedan exponer claves o datos antes de efectuar la operación; la validación usa valores ficticios. La transformación no depende del calendario ni recalcula edad o caducidades.

### Transformación y comprobaciones

1. Con API y worker detenidos y el tráfico cerrado, iniciar **una sola transacción** y tomar bloqueos exclusivos sobre las dos tablas en un orden fijo, con espera acotada. Si no se consiguen, abortar; no competir con un escritor que siga activo. La prevalidación, la escritura y la comparación comparten la misma imagen bloqueada.
2. Antes de escribir, recorrer todos los valores no nulos con la clave anterior, verificar formato de fecha y que el HMAC almacenado concuerda con el texto exacto del documento. Validar nulos y consistencia de las filas sin sacar texto claro de PostgreSQL. No se convierte un fallo de descifrado en un nulo. Para cotejar después, conservar en estructuras temporales privadas de la transacción solo identificadores, valores cifrados originales, HMAC y metadatos mínimos de comprobación; no persistir texto en claro.
3. Para cada documento válido, usar el texto descifrado **sin normalizarlo**: cifrarlo con la nueva clave y recalcular `encode(hmac(documento, clave_nueva, 'sha256'), 'hex')`, exactamente como la búsqueda de altas/importaciones. Comprobar que los nuevos HMAC no introducen conflictos por organización/tipo/país. El índice existente sigue activo durante el cambio: cualquier conflicto final o transitorio aborta sin cambiar su definición ni mezclar generaciones. Recifrar cada fecha y correo no nulos, aunque el expediente ya no esté vigente, con el mismo formato `BYTEA` OpenPGP de hoy; preservar los nulos. No tocar estado, credenciales de entrega ni caducidades de expedientes.
4. Antes del commit, comparar por fila el valor original descifrado con el valor nuevo descifrado y el HMAC recalculado. Cotejar llaves de filas, totales por campo y nulos; solo se actualizan las cuatro columnas indicadas. Cualquier diferencia revierte todo. Descartar las estructuras temporales al cerrar la transacción.
5. Tras confirmar el commit, ejecutar `verify` desde otra conexión con **solo** la clave nueva y cotejar los totales de `rotate` antes de sustituir o retirar secretos del runtime. Las pruebas funcionales de la entrega privada y la deduplicación se ensayan contra una pila aislada, no insertando jugadores ficticios en producción. Ante commit incierto, mantener el cierre y verificar cada clave por separado (sin asumir que el fallo fue antes del commit); si ninguna acredita un estado completo, escalar para recuperación aislada.

## 4. Decisiones del plan que la spec no fija

| Decisión propuesta | Alternativa descartada y motivo |
|---|---|
| **D1. Operación one-off con la vía administrativa existente**, sin migración 079 ni nuevos permisos de aplicación. | Crear un rol persistente y funciones nuevas de recifrado: aumenta la superficie de acceso para una operación excepcional y exige una migración sin necesidad de cambiar el esquema. |
| **D2. Una transacción para ambas tablas, con bloqueo acotado y el índice único siempre activo.** La duración se mide en el ensayo antes de autorizar la ventana. | Hacer commits por lotes: deja generaciones mezcladas ante una interrupción y obliga a reconstruir un progreso durable y coordinar más estados. |
| **D3. Secretos efímeros montados en lectura y dos modos separados:** rotación con ambas claves y verificación independiente solo con la que se activará. | Pasar claves en argumentos o confiar solo en la verificación interna previa al commit: expone secretos o no demuestra que el servicio pueda prescindir de la clave anterior. |
| **D4. Detener API y worker completos y cerrar el ingreso durante el corte.** Se recupera el servicio con procesos nuevos y una sola clave antes de reabrir. | Bloquear rutas de forma selectiva: podría dejar una réplica o un proceso de purga operando y obliga a mantener un catálogo de exclusiones. |
| **D5. Si ya hubo commit pero no se reabrió, reversión atómica solo tras verificar el estado y conservar ambas claves; una vez reabierto, corrección hacia delante.** Las copias solo se restauran en aislamiento para validar y decidir la recuperación. | Restaurar automáticamente una copia o arrancar con la clave vieja sobre el estado nuevo: puede reintroducir datos borrados, perder cambios o dejar datos ilegibles. |

## 5. Pruebas y cobertura

| Área | Prueba y evidencia esperada | Cobertura |
|---|---|---|
| CLI | Entradas faltantes, iguales o no autorizadas, errores saneados, códigos de salida, base vacía y modo `verify` sin escrituras. Capturar salida sin secretos de fixture ni datos en claro. | RF-001, RF-005, RF-006, RNF-001–002 |
| PostgreSQL 17 | Dos organizaciones con el mismo documento, varias fechas, un jugador anonimizado, correos conservados y nulos. Comparación completa en la transacción y verificación con solo la clave nueva; la anterior ya no verifica una base no vacía. Incluir HMAC divergente, dato corrupto, espera de bloqueo agotada y un fallo entre tablas con rollback completo. | RF-002–003, RF-005–006, RNF-001–003 |
| Sesión real de `bracket_app` | Probar sin el administrador de tests: conserva INSERT sin SELECT de cifrados ni UPDATE directo; no lee la tabla del correo; ejecución pública revocada; RLS no permite accesos cruzados. El alta y la importación reutilizan el jugador en cada organización con la clave nueva. `privacy_export_player` devuelve los mismos valores a una sesión de entrega válida y niega expediente ajeno, revocado o vencido. | RF-003–004, RNF-001, RNF-003 |
| Ensayo de corte y recuperación | Pila aislada con réplica de tamaño representativo y copias ficticias: ingreso cerrado, parada, respaldo verificable, rotación, fallo/reversión simulada, verificación y reapertura. Incluir una copia previa a 017 y una cifrada con clave anterior; no conectarlas a servicios activos. Medir duración, espacio temporal y WAL para dimensionar la ventana. | RF-005–006, RNF-002–004 |
| Gates | Backend con y sin PostgreSQL, runner de migraciones, configuración Compose dev/prod y escaneos de seguridad habituales. Sin E2E nuevo: ejecutar la vista existente de `workspace` para alta/privacidad y el gate integral del PR; 360 s por vista y 900 s por corrida sin cambios. | Criterios de finalización y constitución |

## 6. Despliegue y rollback

1. Preparar la imagen con la CLI, comprobar la configuración prevista de una sola clave y ensayar en aislamiento. Identificar y catalogar copias anteriores a 017 como potencialmente en claro, y copias cifradas o cadenas de recuperación que necesiten una clave anterior. Registrar ámbito, custodia, versión de clave como referencia no secreta, vencimiento aplicable y prueba de restauración. Mantenerlas segregadas con acceso restringido; no purgar lo sujeto a retención. No copiar secretos al inventario.
2. Cerrar el ingreso, detener y drenar réplicas API y workers, suspender otros escritores operativos y comprobar que no quedan procesos capaces de iniciar flujos afectados. Capturar un respaldo consistente antes del cambio y verificar que se puede restaurar con su clave en un entorno sin tráfico ni efectos externos. No ejecutar migraciones ni volver a levantar dependencias por el one-off.
3. Ejecutar `rotate`, luego `verify` con la clave nueva y cotejar recuentos. Con la entrada aún cerrada, actualizar las referencias externas a `PLAYER_DATA_KEY`, recrear API y worker solo con la clave nueva y comprobar configuración y salud. Retirar el acceso de runtime a la anterior, conservar únicamente custodia separada según la retención y abrir tráfico. Vigilar errores y entregas sin registrar datos personales.
4. **Antes del commit**, el aborto de transacción conserva los datos viejos: verificar con la clave anterior antes de reiniciar o reintentar. **Tras el commit y antes de reabrir**, si procede, verificar qué clave protege el conjunto y ejecutar la misma rotación en sentido inverso con tráfico cerrado; verificar de nuevo antes de volver a servir. **Después de reabrir**, no hacer rollback automático ni restaurar sobre el servicio: detener los flujos y corregir hacia delante; cualquier recuperación desde copia se decide tras restaurarla en aislamiento y reconciliar cambios, borrados y revocaciones posteriores. Para copias pre-017, mantener aislada la fecha en claro y no conectar servicios hasta que se complete la protección 017/backfill/018 y se verifiquen las supresiones pertinentes. No editar ni revertir migraciones.

## 7. Verificación de constitución

| Principio o criterio | Aplica | Cómo se cumple |
|---|---|---|
| §2.1 Aislamiento tenant | Sí | RLS y unicidad por organización intactas; ensayar dos organizaciones y la autorización existente. |
| §2.2 Aplicación sin bypass | Sí | Solo la operación administrativa existente accede al conjunto; sin grants, `BYPASSRLS` ni lectura nueva para `bracket_app`. |
| §2.3 Inmutabilidad | Sí | Cambian solo protecciones de datos personales, no identificadores, actas ni historial deportivo. |
| §2.4 Esquema append-only | Sí | Sin migración ni edición del historial; comprobar esquema limpio y actualizado hasta 078 y runner intacto. |
| §2.5 Proyección mínima | Sí | Sin campos públicos nuevos ni cambios en el acceso privado de la 055. |
| §2.6 Secretos | Sí | Claves externas, sin defaults productivos ni copias en logs; no se reutilizan claves de TOTP/webhooks. |
| §2.7 Plataforma separada | Sí | Operación de infraestructura fuera de `/admin`; no se cambian roles ni se registran secretos en auditoría. |
| §2.8 Verificación | Sí | Evidencia antes de reabrir y de cada tarea, con CI aplicable antes de declarar terminada la entrega. |
| §2.9 Desarrollo fuera de producción | Sí | Fixtures, datos de ensayo y restauraciones de prueba solo en una pila aislada. |
| §4 General | Sí | Checks de CI, regresiones, README/AGENTS/runbook; no publicar claves ni datos reales. |
| §4 BD y §3.1 | Sí para regresión; sin esquema nuevo | Sin nueva tabla persistente ni migración; pruebas de RLS y permisos sobre PostgreSQL real, `sh -n infra/postgres/migrate.sh` y runner existente. |
| §4 Backend/HTTP y §3.2 | Sí para backend; no para nuevo router | CLI asíncrona aislada; no cambia consultas tenant HTTP, proyecciones ni outbox. `pytest -q` y compilación de `app` y `scripts`. |
| §4 Frontend y §3.3 | No para código; sí como regresión | Sin cambios de UI o contratos; E2E existente y checks del PR mantienen el flujo de registro y privacidad. |
| §4 Infraestructura y §3.4–3.5 | Sí | Compose dev/prod válido, sin defaults nuevos ni cambios de herramientas; auditar secretos y ejecutar controles de seguridad. |
| §4 Dependencias | No hay cambios | Sin dependencias ni lockfiles nuevos; no se alteran filtros ni escaneos del CI. |
