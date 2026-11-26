# MYMANAGERH Hardening Audit

## Alcance y conclusión

La revisión inicial fue estática sobre el commit `3fd7ce52fb0213d92fb4ef0be98ca4722f23bd39` (`main`). El seguimiento de estados y remediaciones debajo refleja el worktree actual, no un despliegue.

Se confirman **77 hallazgos** en las áreas revisadas: los 50 documentados previamente y 27 hallazgos adicionales con evidencia estática. No se afirma que 77 sea el total de brechas del sistema ni que la revisión sea exhaustiva. Esta revisión **no constituye una auditoría exhaustiva de los 498 archivos rastreados**: no se revisaron todos los módulos, la configuración efectiva de producción, los datos reales ni el estado de la base productiva. Los hallazgos condicionados a infraestructura indican esa limitación expresamente. No se ejecutaron pruebas contra servicios o datos reales; las pruebas propuestas son locales y aisladas.

La clasificación refleja el impacto potencial según el código; no presupone que una configuración opcional esté activa en producción.

## Seguimiento de remediación H-01–H-25

En esta ronda quedaron **19 hallazgos corregidos en código**, **3 mitigados con validaciones de despliegue pendientes** (H-09, H-19 y H-23) y **3 pendientes** (H-06, H-15 y H-22). El responsable informó que TLS termina antes de Nginx; queda confirmar el cifrado del salto interno. Se hizo un preflight de solo lectura en producción sobre revisión Alembic y metadatos del esquema; no se consultó contenido de datos personales, no se aplicaron migraciones ni se reinició o desplegó la aplicación. La validación local focalizada terminó con 17 pruebas aprobadas; también pasaron `py_compile`, comprobación del diff y verificación de una sola cabeza Alembic. H-06 requiere aplicar y probar la migración en un entorno aislado; H-15 y H-22 requieren comprobar respectivamente PostgreSQL/RLS y compatibilidad CSP en staging.

## Seguimiento de remediación H-26–H-77

Se corrigieron en código los problemas de OTP, selección de cuenta, borrado masivo de recibos, claves PKI, rotación, scripts destructivos/de despliegue y aislamiento de pruebas que aparecen marcados individualmente abajo. H-30 ahora cifra PDFs laborales nuevos y descifra a temporales auditados para descarga, firma y email; la migración de archivos anteriores y la validación con KMS siguen pendientes. H-41 cifra nuevas imágenes de firma y descifra temporales al usarlas; las imágenes legacy requieren migración. H-36 registra versión y SHA-256 del texto publicado, con una migración aditiva aún no aplicada. H-57 está implementado en código y probado localmente; su activación requiere aplicar la migración y configurar operadores PKI. H-58, H-60 y H-61 requieren revisar bases ya migradas antes de definir reconciliaciones seguras. H-63 requiere revocar/verificar el token expuesto y limpiar el historial/clones. El preflight de producción consultó solo metadatos del esquema y conteos agregados; no se leyeron contenidos personales, no se aplicaron migraciones y no se reinició ni desplegó la aplicación. Las validaciones locales focalizadas de esta ronda aprobaron 28 pruebas Python y 4 pruebas Node; los servicios externos, el KMS y los datos legacy siguen sin validarse.

## Hallazgos

### H-01 — La verificación OTP permite intentos repetidos sin límite efectivo

- **Severidad:** Alta.
- **Estado:** CORREGIDO en código: los fallos y la auditoría se confirman antes de responder, con límite de frecuencia por IP.
- **Evidencia:** `api/verification.py:120-157` no aplica limitador a `/verify`; al fallar, registra el evento y lanza `HTTPException` dentro de `safe_transaction`. `services/verification_service.py:238-260` incrementa `verification_codes.attempts` en una transacción anidada. `payroll_core.py:350-385` revierte la transacción externa cuando se propaga la excepción.
- **Impacto:** La actualización del contador de intentos y el evento de auditoría se revierten junto con la respuesta de error. El límite `OTP_MAX_ATTEMPTS` puede no persistir, y el endpoint de verificación carece de limitación de frecuencia. Un código activo puede recibir intentos repetidos mientras siga vigente; el alcance depende de que se conozcan el correo y el contexto/token del flujo.
- **Causa raíz:** Se devuelve el error dentro de la transacción que contiene la actualización del contador.
- **Remediación:** Confirmar y persistir el fallo antes de construir la respuesta de error; añadir limitación de frecuencia por IP y por contexto/identidad, con respuesta no reveladora.
- **Prueba y aceptación:** En una base aislada, enviar códigos incorrectos hasta el umbral; cada fallo debe incrementar el contador de forma durable, el siguiente intento debe rechazarse y debe existir un evento de auditoría persistido. Verificar que solicitudes concurrentes no superen el umbral.
- **Rollback:** Si el cambio causa regresiones, revertirlo manteniendo un limitador temporal en el proxy o deshabilitando el endpoint afectado hasta restablecer el control de intentos.
- **Dependencias:** Persistencia transaccional y configuración del limitador.
- **Confianza:** Alta.

### H-02 — La API de legajos permite operaciones administrativas a cualquier usuario autenticado

- **Severidad:** Alta.
- **Estado:** CORREGIDO: las operaciones masivas requieren administrador y la vista de ejecución valida la organización del trabajo.
- **Evidencia:** `api/legajo.py:73-219` protege preview, lectura de trabajos/filas, ejecución y exportación con `require_auth`, no con `require_admin`. `payroll_core.py:669-715` distingue autenticación de rol administrador. `services/legajo/import_service.py:396-431` exporta los registros de todos los empleados activos de la organización y mapea columnas del modelo salvo una lista limitada de exclusiones. Además, `api/legajo.py:193-208` calcula el resumen de ejecución por `job_id` sin comprobar que el trabajo pertenezca a la organización del usuario.
- **Impacto:** Un usuario con rol de empleado puede leer filas de importación, exportar datos de legajo de toda su organización y solicitar la ejecución de importaciones si conoce un trabajo válido. El resumen de ejecución tampoco tiene una comprobación explícita de organización para el identificador consultado.
- **Causa raíz:** Las rutas asumen que estar autenticado equivale a tener permisos de RR. HH. o administración.
- **Remediación:** Exigir rol administrativo en las operaciones masivas y de exportación; validar organización y permiso del creador/administrador en toda operación por `job_id`, incluido `preview-execution`.
- **Prueba y aceptación:** Con usuarios aislados de rol empleado y administrador, verificar que el empleado reciba `403` en exportación, lectura de filas y ejecución; un administrador de la organización propietaria debe poder operar; un identificador de otra organización no debe revelar ni siquiera el resumen.
- **Rollback:** Revertir la política de autorización solo si rompe un flujo administrativo legítimo, manteniendo entretanto bloqueadas las rutas afectadas para roles no administrativos.
- **Dependencias:** Modelo de roles, alcance multiempresa y posible autorización delegada de RR. HH.
- **Confianza:** Alta.

### H-03 — La descarga del comprobante de pago solo exige pertenecer a la organización

- **Severidad:** Alta.
- **Estado:** CORREGIDO: los empleados solo descargan comprobantes de sus recibos; administradores conservan acceso dentro de su organización.
- **Evidencia:** `api/receipts.py:1865-1896` resuelve el comprobante por `receipt_id` y `organization_id`, y la dependencia es `require_auth`. No se comprueba que un empleado sea propietario del recibo; la subida correspondiente sí requiere `require_admin` en `api/receipts.py:1765-1771`.
- **Impacto:** Cualquier usuario autenticado de la organización que obtenga o adivine el ID de otro recibo puede descargar su comprobante de pago.
- **Causa raíz:** La descarga valida el límite de organización, pero no el rol ni la propiedad individual del documento.
- **Remediación:** Para administradores, conservar el acceso dentro de su organización. Para empleados, exigir la relación empleado-recibo correspondiente antes de servir el archivo.
- **Prueba y aceptación:** Un empleado no debe descargar el comprobante de otro empleado de su organización ni el de otra organización; el propietario autorizado y el administrador de la organización deben conservar el acceso previsto.
- **Rollback:** Revertir solo la nueva regla si bloquea un rol legítimo, sustituyéndola por una política explícita y probada; no volver a una autorización basada únicamente en organización.
- **Dependencias:** Relación entre recibos, usuarios y empleados, incluida la tabla legacy.
- **Confianza:** Alta.

### H-04 — La evidencia de auditoría de recibos no aplica propiedad del empleado

- **Severidad:** Media.
- **Estado:** CORREGIDO: la evidencia se limita al administrador de la organización o al empleado propietario.
- **Evidencia:** `api/audit.py:18-44` permite descargar el PDF de evidencia a cualquier usuario autenticado de la misma organización. `api/audit.py:48-88` filtra la consulta de firmas por `organization_id`, pero no por empleado propietario ni rol.
- **Impacto:** Un empleado de una organización puede consultar evidencia de firmas de recibos de otros empleados, incluidos datos del firmante y metadatos de validación/certificado.
- **Causa raíz:** Las rutas implementan autorización por organización aunque el acceso al recibo subyacente puede ser individual.
- **Remediación:** Reutilizar la política de propiedad de recibos aplicada a su descarga y reservar el acceso completo a evidencia para administradores autorizados.
- **Prueba y aceptación:** Probar, con dos empleados de una misma organización, que cada uno solo consulta evidencia de sus propios recibos; probar también acceso administrativo y aislamiento entre organizaciones.
- **Rollback:** Revertir el cambio de autorización si afecta una integración legítima, sustituyéndolo por permisos documentados y específicos; no quitar el límite de organización.
- **Dependencias:** Fuente del recibo (legacy/enterprise) y política de acceso a evidencia legal.
- **Confianza:** Alta.

### H-05 — La caché Redis puede aceptar sesiones eliminadas de la base de datos

- **Severidad:** Alta si Redis está habilitado; de lo contrario, no aplica.
- **Estado:** CORREGIDO: la sesión en caché se valida contra `user_sessions` y se elimina de Redis cuando fue revocada.
- **Evidencia:** `payroll_core.py:541-575` acepta una sesión Redis consultando el usuario, pero no comprueba que el token siga presente en `user_sessions`. `api/auth.py:606-609` elimina sesiones anteriores del usuario en la base de datos al iniciar sesión y crea una nueva, sin invalidar allí las entradas Redis. El servicio sí dispone de `delete_sessions_for_user` (`services/redis_service.py:60-75`), pero ese flujo no lo invoca.
- **Impacto:** Un token previamente almacenado en Redis puede seguir autenticando hasta su expiración, aunque haya sido eliminado de la tabla de sesiones. Esto puede frustrar la revocación por nuevo inicio de sesión o por otros flujos que solo limpian la tabla.
- **Causa raíz:** Se trata la caché como fuente válida de sesión sin confirmar revocación en la tabla, y no todos los flujos sincronizan ambas capas.
- **Remediación:** Invalidar Redis de forma atómica/lógica al revocar sesiones o validar la existencia de la sesión en DB en la ruta de caché. Centralizar todas las revocaciones en un helper común.
- **Prueba y aceptación:** Crear una sesión, poblar Redis, revocarla desde login/reset/logout y verificar que el mismo token sea rechazado inmediatamente, también durante una falla o indisponibilidad de Redis.
- **Rollback:** Si la validación DB afecta latencia, revertirla solo junto con una invalidación Redis fiable y pruebas que demuestren revocación inmediata.
- **Dependencias:** Redis habilitado, TTL de sesión y flujos de recuperación/logout.
- **Confianza:** Alta en la ruta de caché; exposición efectiva condicionada a Redis.

### H-06 — El estado `otp_session` se escribe y consulta como `user_status`, pero el esquema no lo define

- **Severidad:** Alta.
- **Estado:** PENDIENTE de aplicar y validar la migración aditiva en PostgreSQL de prueba; la migración usa el bloque de autocommit de Alembic para añadir el valor del enum.
- **Evidencia:** `modules/digital_signature.py:1351` inserta `'otp_session'` en `users.user_status`; `main.py:800` también filtra `user_status = 'otp_session'`. `models/enums.py:32-42` no incluye ese valor en `UserStatus`; las migraciones de `user_status` crean/amplían los valores `full`, `lightweight`, `pending_verification` y `active` (`alembic/versions/gap_closure_005_user_status.py:22-35`, `gap_closure_006_otp_verification.py:21-22`). En cambio, `migrations/v3_hardening.sql:7` lo añade a `employee_status`.
- **Impacto:** En una base creada conforme a estas migraciones, el flujo de firma que crea una sesión OTP puede fallar al insertar el valor. La consulta de mantenimiento que usa ese valor también puede fallar en PostgreSQL y abortar las operaciones que compartan la transacción del ciclo.
- **Causa raíz:** Confusión entre el enum de estado del usuario y el enum de estado del empleado.
- **Remediación:** Determinar si el estado pertenece a `users.user_status` o a otra columna; alinear modelo, código y migraciones. No asumir que una migración manual de producción lo corrigió.
- **Prueba y aceptación:** Aplicar migraciones desde una base vacía y desde una base de actualización en PostgreSQL de prueba; verificar creación y limpieza de la sesión OTP, y que el ciclo de mantenimiento complete sin error.
- **Rollback:** Preparar una migración reversible y de despliegue compatible; si la migración falla, detener el rollout y volver al artefacto previo sin modificar manualmente enums productivos.
- **Dependencias:** Estado real del esquema en cada entorno y semántica prevista de `otp_session`.
- **Confianza:** Alta respecto del código y las migraciones versionadas; el estado de producción no fue comprobado.

### H-07 — La descarga de PDF sin cifrado no valida el hash esperado

- **Severidad:** Media.
- **Estado:** CORREGIDO: el flujo sin cifrado verifica SHA-256 cuando el registro aporta un hash esperado.
- **Evidencia:** `api/receipts.py:112-153` acepta `expected_plaintext_sha256`, pero cuando no hay metadatos de cifrado solo comprueba que el archivo contenga `%PDF-` en los primeros 1024 bytes. `api/receipts.py:1438` pasa el hash esperado del documento a este helper; la comprobación de hash se delega únicamente a la ruta de descifrado.
- **Impacto:** Si un PDF almacenado sin cifrado fue alterado conservando una cabecera PDF reconocible, puede descargarse sin detectar que su contenido ya no coincide con el hash asociado al registro.
- **Causa raíz:** La verificación de integridad está condicionada a que exista metadata de cifrado.
- **Remediación:** Cuando se disponga de un hash esperado, comparar el SHA-256 del archivo en claro antes de servirlo, tanto en el camino cifrado como en el no cifrado.
- **Prueba y aceptación:** En pruebas locales, cambiar bytes de un PDF sin alterar su cabecera y comprobar que la descarga falle; el PDF intacto debe seguir descargándose. No usar documentos productivos.
- **Rollback:** Revertir la validación solo si hay incompatibilidad demostrada con registros legacy; para esos registros, aplicar una política explícita de hash ausente, sin aceptar silenciosamente una discrepancia.
- **Dependencias:** Presencia y calidad de hashes históricos en `DocumentRepository`.
- **Confianza:** Alta.

### H-08 — Un error de cifrado puede dejar un comprobante subido en claro en almacenamiento

- **Severidad:** Media; condicionado a `APP_ENCRYPTION_ENABLED`.
- **Estado:** CORREGIDO: los errores de KMS y de cifrado eliminan el archivo temporal/no registrado antes de responder.
- **Evidencia:** `api/receipts.py:208-252` elimina el archivo únicamente al capturar `KmsError`. `services/encryption_service.py:490-542` puede convertir otros fallos durante el cifrado en `EncryptionError("file_encryption_failed")`. Ese error se propaga sin borrar el archivo original escrito por `upload_payment_receipt` (`api/receipts.py:1799-1811`), y la escritura a la base se realiza después.
- **Impacto:** Si falla el cifrado por una causa distinta de KMS, la petición falla pero puede quedar en disco un comprobante en texto claro y sin registro/metadata asociada.
- **Causa raíz:** Limpieza de fallo incompleta en el wrapper de subida.
- **Remediación:** Limpiar el archivo en cualquier fallo posterior a su creación y asegurar el registro de error; preservar el original únicamente cuando se confirme que quedó cifrado y que metadata fue persistida correctamente.
- **Prueba y aceptación:** Simular en entorno aislado tanto `KmsError` como `EncryptionError`; después de cada fallo, verificar que no quede archivo en claro ni una referencia incoherente en DB.
- **Rollback:** Si la nueva limpieza afecta reintentos, revertir solo con un mecanismo de staging que mantenga los archivos no servibles y garantice su eliminación o cifrado.
- **Dependencias:** Flag de cifrado, proveedor KMS y transacción de persistencia de metadata.
- **Confianza:** Alta en la ruta de error; exposición condicionada al flag y al tipo de error.

### H-09 — Las cargas de archivos pueden consumir memoria antes de aplicar el límite

- **Severidad:** Media.
- **Estado:** Mitigado en código: los endpoints de legajo, recibos, notificaciones, firmas, lotes e imágenes DNI leen como máximo el límite configurado más un byte; Nginx limita cuerpos a 50 MiB. Falta validar que proxy/parser y límites de concurrencia sean efectivos en el despliegue.
- **Evidencia:** Los endpoints afectados ahora limitan la lectura con `UploadFile.read(límite + 1)` y rechazan el exceso antes de guardar/procesar; por ejemplo `api/legajo.py`, `api/notifications.py`, `api/signatures.py`, `api/batches.py` y `api/employees.py`. El límite del proxy está en `deployment/nginx/payroll_nginx.conf`.
- **Impacto:** El consumo está acotado por request en la aplicación, pero solicitudes multipart concurrentes pueden usar buffers/spool del parser hasta el máximo del proxy antes de llegar al endpoint.
- **Causa raíz:** La materialización completa precede al control de tamaño y varios endpoints no imponen un máximo.
- **Remediación:** Mantener límites acumulados durante lectura y el límite de proxy; validar el comportamiento del parser ASGI y ajustar cuotas de concurrencia si es necesario. No confiar solo en `Content-Length` ni en el MIME declarado.
- **Prueba y aceptación:** Probar archivos justo debajo y arriba del máximo y cuerpos multipart concurrentes en staging; los grandes deben rechazarse sin almacenarse ni procesarse.
- **Rollback:** Si el procesamiento por bloques rompe formatos, revertirlo solo con un límite efectivo de proxy y control de concurrencia.
- **Dependencias:** Límites del proxy, servidor ASGI y comportamiento del parser multipart.
- **Confianza:** Alta.

### H-10 — `time.sleep` bloquea el event loop en un endpoint `async`

- **Severidad:** Baja.
- **Estado:** CORREGIDO: la demora de `login_empresa` ahora es asíncrona.
- **Evidencia:** `api/auth.py:134-162` declara `login_empresa` como `async` y ejecuta `time.sleep(0.5)` en el camino de clave inválida. El endpoint tiene un limitador de cinco solicitudes por minuto, pero el bloqueo es síncrono.
- **Impacto:** Cada intento inválido bloquea el event loop del worker durante medio segundo, demorando solicitudes concurrentes servidas por ese worker.
- **Causa raíz:** Se implementa una demora de protección temporal con una espera bloqueante dentro de una coroutine.
- **Remediación:** Usar `await asyncio.sleep(...)` o mover la espera a una capa no bloqueante; conservar el limitador y revisar el comportamiento bajo concurrencia.
- **Prueba y aceptación:** Prueba async con solicitudes concurrentes: una solicitud inválida no debe impedir que otra solicitud del mismo worker avance durante la espera.
- **Rollback:** Revertir el cambio si altera la protección temporal, manteniendo un mecanismo no bloqueante equivalente.
- **Dependencias:** Configuración ASGI y limitación de solicitudes.
- **Confianza:** Alta.

### H-11 — El listado de recibos pendientes expone datos de toda la organización a empleados

- **Severidad:** Alta.
- **Estado:** CORREGIDO: el listado requiere rol administrador.
- **Evidencia:** `api/receipts.py:332-397` protege `/pending` con `require_auth`, no `require_admin`, y devuelve todos los recibos de la organización con nombre, DNI, período y estado. En cambio, `/history` sí exige administrador (`api/receipts.py:399-402`).
- **Impacto:** Un empleado autenticado puede consultar el estado de pago/firma y datos identificatorios de compañeros.
- **Causa raíz:** La ruta aplica el límite de organización, pero no la autorización por rol.
- **Remediación:** Exigir rol administrativo o separar un endpoint de empleado que filtre por su `employee_id`.
- **Prueba y aceptación:** Un empleado no debe obtener datos ajenos; un administrador debe conservar el listado organizacional.
- **Rollback:** Restaurar temporalmente el acceso solo mediante una política explícita y probada para roles autorizados.
- **Dependencias:** Roles de RR. HH. adicionales, si existen.
- **Confianza:** Alta.

### H-12 — La firma de recibos y la descarga de imágenes no limitan el firmante a la organización

- **Severidad:** Alta.
- **Estado:** CORREGIDO: la imagen se resuelve únicamente para firmantes activos de la organización solicitante.
- **Evidencia:** `api/company_signers.py:217-244` obtiene la imagen por ID sin validar `organization_id`; `payroll_core.py:849-865` también consulta `company_signers` solo por ID. En firma individual, `api/receipts.py:1614-1617` carga la imagen por ese ID y no verifica organización ni `is_active`. La ruta de firma masiva sí filtra ambas condiciones (`api/receipts.py:1723`).
- **Impacto:** Un administrador que conozca otro ID de firmante puede recuperar esa imagen y usarla para firmar recibos de su propia organización; también puede reutilizar un firmante desactivado.
- **Causa raíz:** La ruta individual omite la validación multiempresa y de estado que sí está presente en el flujo masivo.
- **Remediación:** Resolver el firmante con `id`, `organization_id` e `is_active` en una única consulta y rechazar la operación si no hay coincidencia. Aplicar la misma validación a la descarga de imagen.
- **Prueba y aceptación:** Un ID de otra organización o de un firmante inactivo debe producir rechazo tanto en descarga como en firma; el firmante activo de la organización debe seguir funcionando.
- **Rollback:** Revertir solo ante regresión demostrada, manteniendo una validación de pertenencia equivalente.
- **Dependencias:** IDs de firmantes conocidos y política de revocación.
- **Confianza:** Alta.

### H-13 — Las notificaciones permiten stored XSS en las vistas de empresa y empleado

- **Severidad:** Alta.
- **Estado:** CORREGIDO en las vistas revisadas: el mensaje y los nombres interpolados se escapan antes de insertarse como HTML.
- **Evidencia:** `api/notifications.py:18-100` acepta y persiste `message` de un usuario autenticado. `ui/pages/empresa-notificaciones.js:249-255` y `ui/pages/empleado-notificaciones.js:120-126` interpolan ese contenido dentro de `innerHTML`; el widget de `ui/pages/empresa-dashboard.js` también lo hace. La CSP está en modo `Report-Only` (H-26).
- **Impacto:** Un empleado puede guardar HTML activo en un mensaje dirigido a la empresa; al abrirlo, un administrador puede ejecutar código en el origen autenticado de la aplicación.
- **Causa raíz:** Contenido no confiable se trata como markup en vez de texto.
- **Remediación:** Renderizar el mensaje mediante `textContent` o un escape contextual probado; no permitir HTML salvo sanitización estricta con lista permitida.
- **Prueba y aceptación:** Un mensaje con etiquetas y manejadores de evento debe mostrarse literalmente, sin crear elementos activos ni ejecutar código en ambas vistas.
- **Rollback:** No volver a la interpolación directa; si se necesita formato, habilitar únicamente un sanitizador mantenido y configurado para texto permitido.
- **Dependencias:** Política de formato de notificaciones y pruebas del frontend.
- **Confianza:** Alta.

### H-14 — Las notificaciones no aplican de forma consistente organización y destinatario

- **Severidad:** Alta.
- **Estado:** CORREGIDO: destinatarios, listados, lectura, borrado y adjuntos se restringen a organización y participantes autorizados.
- **Evidencia:** `api/notifications.py:48-62` resuelve `User` y `Employee` por ID sin filtrar por la organización del administrador. `api/notifications.py:222-252` carga notificaciones por ID para marcar o borrar sin comprobar `company_id`; `api/notifications.py:258-277` limita la descarga de adjuntos a la organización, pero no al remitente o destinatario.
- **Impacto:** Un administrador puede dirigir una notificación a un usuario de otra organización. Si se conoce el ID de una notificación, un usuario de la misma empresa puede descargar adjuntos de conversaciones ajenas; además, un administrador puede marcar o borrar una notificación general de otra organización porque esas operaciones no comparan `company_id`.
- **Causa raíz:** El acceso se decide con identificadores globales sin aplicar conjuntamente tenant y relación de conversación.
- **Remediación:** Resolver destinatarios dentro de `organization_id`; exigir en lectura, borrado y descarga que el solicitante sea remitente, destinatario o administrador autorizado de una notificación de su organización.
- **Prueba y aceptación:** IDs de otros tenants y de conversaciones ajenas deben devolver `404/403`; no debe generarse correo a usuarios fuera de la organización remitente.
- **Rollback:** Revertir solo ante regresión demostrada en un flujo empresarial documentado; nunca retirar el filtro de organización.
- **Dependencias:** Política para mensajes empresa-empleado y notificaciones generales a administradores.
- **Confianza:** Alta.

### H-15 — RLS no es una frontera multiempresa confiable y puede fallar en modo abierto

- **Severidad:** Alta si RLS se considera control de aislamiento; el estado efectivo de producción no se verificó.
- **Estado:** PENDIENTE de validar rol PostgreSQL y despliegue de políticas; el contexto RLS ahora falla cerrado si no puede establecerse.
- **Evidencia:** `scripts/setup_rls.sql:5-13` habilita RLS solo en nueve tablas; tablas sensibles como `notifications`, `company_documents`, `signature_evidence`, `import_jobs` y `labor_model_documents` no aparecen. Los bloques de creación de políticas silencian todos los errores (`scripts/setup_rls.sql:33-81`) y solo se usa `FORCE ROW LEVEL SECURITY` para `organizations` y `users` (`:85-86`). `require_auth` registra y continúa si falla la inicialización de contexto (`payroll_core.py:701-708`).
- **Impacto:** Si la aplicación depende de RLS, una política ausente, un error de contexto o el uso del propietario de tablas sin `FORCE` puede dejar tablas sin aislamiento efectivo. No se comprobó el rol de base de datos de producción.
- **Causa raíz:** La instalación no verifica que las políticas se hayan aplicado y el middleware no falla cerrado si no establece el contexto.
- **Remediación:** Fallar el despliegue ante errores de política, cubrir tablas multiempresa, aplicar `FORCE` donde corresponda y hacer que la inicialización del contexto falle cerrado. Preferir contexto de transacción y limpiar/resetear el estado al devolver conexiones al pool.
- **Prueba y aceptación:** En PostgreSQL aislado, probar como rol real de aplicación: sin contexto no debe haber acceso, cada tenant solo ve sus filas, y el error de inicialización impide continuar. Confirmar el estado de políticas/propietario en cada entorno.
- **Rollback:** Desplegar primero en staging; ante regresión, retirar la dependencia de RLS solo después de comprobar filtros de tenant en todas las rutas afectadas.
- **Dependencias:** Rol/propietario efectivo de PostgreSQL, migraciones y configuración del pool.
- **Confianza:** Alta sobre las omisiones del código versionado; impacto condicionado al rol y al estado real de producción.

### H-16 — Endpoints de telemetría exponen métricas y errores internos

- **Severidad:** Media.
- **Estado:** CORREGIDO: `/metrics`, `/api/admin/metrics` y `/health/deep` requieren administrador; `/health` mantiene solo liveness.
- **Evidencia:** `/health/deep` no tiene dependencia de autenticación (`main.py:343-414`) y devuelve recuentos de la cola, métricas de almacenamiento y texto de errores de DB/Redis. `/metrics` y `/api/admin/metrics` se restringen por `request.client.host` (`main.py:324-341`), pero el Nginx rastreado reenvía todo mediante `location /` al proceso local (`deployment/nginx/payroll_nginx.conf:5-15`), de modo que el control basado en la IP del peer puede ver el proxy como localhost.
- **Impacto:** Un visitante externo puede obtener estado operativo, capacidad de disco, recuentos internos y, en fallos, detalles de infraestructura. La exposición de métricas depende del proxy y de `PRODUCTION`.
- **Causa raíz:** La autorización se basa en una propiedad de red que cambia al atravesar el proxy; readiness y diagnóstico detallado comparten una ruta pública.
- **Remediación:** Mantener un health check mínimo sin datos internos; exigir autenticación o restringir por red en proxy para telemetría detallada y no devolver excepciones crudas.
- **Prueba y aceptación:** Desde una red externa, las métricas detalladas deben dar `401/403`; health público solo debe devolver estado genérico. Simular errores DB/Redis sin revelar mensajes internos.
- **Rollback:** Si un monitor legítimo pierde acceso, permitir su identidad/red específica en proxy, no confiar en `request.client.host` de una conexión proxificada.
- **Dependencias:** Topología de producción, Nginx externo y consumidores de monitoreo.
- **Confianza:** Alta para `/health/deep`; media-alta para el bypass de métricas, condicionado a que se despliegue el Nginx rastreado.

### H-17 — El borrado lógico de una organización no bloquea autenticación ni links de firma

- **Severidad:** Alta.
- **Estado:** CORREGIDO: el borrado desactiva usuarios y sesiones; autenticación y links de firma rechazan organizaciones inactivas.
- **Evidencia:** `api/organizations.py:211-238` marca usuarios `is_deleted=true` y la organización `is_active=false`, pero no desactiva usuarios ni revoca sesiones o solicitudes de firma. `api/auth.py:561-605` no filtra `is_deleted` ni el estado de la organización; `payroll_core.py:559-562, 600-608` tampoco los filtra al validar sesiones. `validate_and_fetch_signature_request` obtiene la organización sin exigir que siga activa (`services/signature_service.py:112-145`).
- **Impacto:** Un usuario de una cuenta eliminada puede iniciar sesión o conservar una sesión vigente. Un link de firma pendiente también puede continuar accediendo al documento mientras sea válido.
- **Causa raíz:** Los flags de borrado/inactividad no participan en los controles de autenticación ni de tokens.
- **Remediación:** Excluir usuarios eliminados y organizaciones inactivas de login y de cada validación de sesión; revocar sesiones y solicitudes pendientes al borrar la organización.
- **Prueba y aceptación:** Tras el borrado, rechazar login, cookie y token de firma existentes; verificar también que caché Redis no permita recuperar la sesión.
- **Rollback:** Si el borrado debe ser recuperable, implementar una restauración explícita que reactive únicamente cuentas autorizadas, no permitir acceso mientras estén eliminadas.
- **Dependencias:** Semántica de restauración y política de conservación de documentos legales.
- **Confianza:** Alta.

### H-18 — Tokens de firma y encabezados de sesión pueden quedar en logs

- **Severidad:** Alta si los logs son accesibles a personal o sistemas no autorizados.
- **Estado:** CORREGIDO para logs de aplicación y Gunicorn: se redactan tokens de ruta y se excluyen encabezados de sesión.
- **Evidencia:** `main.py:202` registra `request.url.path`; el token bearer aparece en rutas como `/api/signature-requests/{token}/...` (`modules/digital_signature.py:1116` y siguientes). Gunicorn registra la línea de solicitud completa por defecto (`gunicorn.conf.py:58-68`). Además, `DiagnosticLogoMiddleware` no excluye `X-Session-Token` ni `X-Auth-Token` (`main.py:63-75`), aunque `require_auth` acepta ambos (`payroll_core.py:682-689`).
- **Impacto:** Quien accede a logs puede reutilizar links bearer de firma o tokens de sesión antes de su expiración.
- **Causa raíz:** La redacción cubre `Cookie` y `Authorization`, pero no tokens en rutas ni los encabezados alternativos aceptados por autenticación.
- **Remediación:** Redactar tokens en URL y encabezados antes de cualquier logging; evitar tokens bearer en rutas si se puede usar un intercambio de un solo uso; limitar retención y acceso a logs.
- **Prueba y aceptación:** Emitir solicitudes de prueba con tokens ficticios y verificar que no aparezcan completos en logs de app, Gunicorn ni proxy.
- **Rollback:** No restaurar logging de secretos; sustituirlo por IDs de correlación no sensibles.
- **Dependencias:** Formatos y destinos de logs de aplicación, proxy y sistema.
- **Confianza:** Alta.

### H-19 — Los controles de frecuencia basados en IP son evadibles o no separan usuarios

- **Severidad:** Media.
- **Estado:** Parcial: la autenticación ahora propaga el usuario a `request.state`, de modo que la clave del limitador puede separar usuarios autenticados. El proxy aún usa `$proxy_add_x_forwarded_for`; sin conocer la cadena real no puede verificarse si un XFF del cliente se conserva.
- **Evidencia:** `deployment/nginx/payroll_nginx.conf` agrega la IP al encabezado existente con `$proxy_add_x_forwarded_for`; `payroll_utils.get_real_ip` toma el primer elemento cuando el peer es loopback. `payroll_core.require_auth` sí asigna `request.state.user`; `user_ip_key` lo incorpora cuando existe.
- **Impacto:** La cuota por usuario funciona después de autenticar, pero IP y auditoría pueden ser manipulables o colapsar a la IP del proxy si el salto previo no valida y sobrescribe el encabezado correctamente.
- **Causa raíz:** La cadena de confianza de proxies no está declarada ni validada en código/configuración versionada.
- **Remediación:** Configurar rangos de proxies confiables desde la topología real y hacer que el proxy de borde sobrescriba el XFF entrante; evitar aceptar encabezados arbitrarios.
- **Prueba y aceptación:** Alterar XFF desde un cliente y verificar que no cambie la IP atribuida; probar cuotas concurrentes con varios usuarios detrás del mismo proxy y con un usuario que rote IP.
- **Rollback:** Si cambia la atribución de IP, revertir solo la configuración de proxy con una lista confiable explícita; no aceptar encabezados arbitrarios.
- **Dependencias:** Proxies reales, Uvicorn `proxy_headers` y configuración de rate limiting.
- **Confianza:** Alta en la composición versionada; impacto condicionado al proxy desplegado.

### H-20 — Algunas rutas OTP aceptan enviar el código a un teléfono no vinculado al usuario

- **Severidad:** Media; afecta al endpoint genérico, no al flujo actual `signature_frictionless`, que usa el contacto del legajo.
- **Estado:** CORREGIDO: SMS usa el teléfono asociado a la cuenta; sin teléfono registrado se usa email.
- **Evidencia:** `api/verification.py:43-61` acepta `phone` del solicitante y lo utiliza como destino SMS. `VerificationService.create_code` localiza al usuario por email y solo guarda un hash del destino, sin comparar ese teléfono con el número del usuario/empleado (`services/verification_service.py:123-127, 160-172`).
- **Impacto:** El endpoint no demuestra posesión del teléfono registrado: quien controle el flujo de esa dirección de email puede pedir que el OTP se entregue a otro número. Cualquier consumidor que trate `verified=true` como verificación del canal telefónico queda debilitado.
- **Causa raíz:** Identidad del usuario y destino del segundo factor son parámetros independientes controlados por quien llama.
- **Remediación:** Resolver el destino desde el registro verificado del usuario; permitir cambiarlo solo después de comprobar el canal anterior y completar un flujo de actualización autenticado.
- **Prueba y aceptación:** Un teléfono arbitrario debe rechazarse; un número registrado debe recibir OTP y la verificación debe quedar ligada a ese destino.
- **Rollback:** Mantener deshabilitado el canal SMS genérico si el nuevo vínculo causa problemas; no volver a enviar OTP a destinos arbitrarios.
- **Dependencias:** Uso efectivo de `/api/verification/send` y destino de contacto verificado.
- **Confianza:** Alta sobre la falta de vínculo; impacto condicionado a consumidores de este endpoint.

### H-21 — La respuesta de reenvío OTP permite enumerar usuarios

- **Severidad:** Baja.
- **Estado:** CORREGIDO en la respuesta observable: identificadores existentes e inexistentes reciben el mismo estado y mensaje.
- **Evidencia:** `api/verification.py:166-193` devuelve `404 usuario_no_encontrado` si el identificador no existe y `200` si programa un reenvío. El comentario indica que el fallo podría ser silencioso, pero la respuesta actual es explícita.
- **Impacto:** Se puede comprobar si un email, teléfono o DNI está asociado a un usuario, dentro de los límites de frecuencia por IP.
- **Causa raíz:** Respuestas distintas para identificadores existentes e inexistentes en una ruta no autenticada.
- **Remediación:** Responder con el mismo estado y mensaje genérico, con tiempos razonablemente uniformes.
- **Prueba y aceptación:** Consultas para identificadores presentes y ausentes deben tener respuesta indistinguible desde el cliente.
- **Rollback:** No volver a respuestas enumerables; ajustar únicamente el texto genérico si hay necesidades de UX.
- **Dependencias:** Requisitos de soporte y registro de eventos internos.
- **Confianza:** Alta.

### H-22 — La política CSP está en modo de reporte y no contiene XSS

- **Severidad:** Media como defensa en profundidad.
- **Estado:** PENDIENTE: no se impuso CSP sin validar primero compatibilidad de scripts inline en staging.
- **Evidencia:** `main.py:115-120` establece `Content-Security-Policy-Report-Only`, que informa violaciones pero no las bloquea; además, la política propuesta permite scripts inline.
- **Impacto:** La política no mitiga la ejecución de contenido activo; el stored XSS de H-13 no tiene esta capa de contención.
- **Causa raíz:** El encabezado de observación se usa como si fuera una política de seguridad aplicada.
- **Remediación:** Tras analizar reportes y compatibilidad de la UI, desplegar CSP en modo de aplicación con nonces/hashes y retirar gradualmente `unsafe-inline`.
- **Prueba y aceptación:** En staging, una carga inline no autorizada debe bloquearse sin romper rutas críticas del frontend.
- **Rollback:** Volver temporalmente a `Report-Only` ante regresión de UI, sin presentarlo como mitigación activa.
- **Dependencias:** Inventario de scripts inline, recursos externos y estrategia de nonce/hash.
- **Confianza:** Alta.

### H-23 — La configuración Nginx versionada no termina TLS

- **Severidad:** Alta si este archivo es el proxy público de borde; no se verificó si existe un terminador TLS anterior.
- **Estado:** MITIGADO según la topología informada: TLS termina antes de Nginx. Falta confirmar que el salto hasta Nginx esté protegido o aislado conforme al diseño.
- **Evidencia:** `deployment/nginx/payroll_nginx.conf:1-15` declara únicamente `listen 80` y reenvía solicitudes; no configura certificado, listener 443 ni HSTS. Esto contradice el comentario de arquitectura en `gunicorn.conf.py` que atribuye TLS a Nginx.
- **Impacto:** Si se publica directamente esta configuración, credenciales, cookies y documentos transitan sin cifrado de transporte.
- **Causa raíz:** El archivo desplegable solo define HTTP y no evidencia una terminación TLS alternativa.
- **Remediación:** Configurar TLS en Nginx con certificados vigentes y redirección HTTP→HTTPS, o documentar y verificar el terminador TLS externo y el tramo cifrado hasta Nginx.
- **Prueba y aceptación:** Desde fuera, HTTPS debe validar certificado/cadena; HTTP debe redirigir y HSTS debe aparecer solo después de confirmar HTTPS integral.
- **Rollback:** Mantener un rollback de certificados/configuración ensayado; no retirar TLS para resolver errores de despliegue.
- **Dependencias:** Topología pública, proveedor TLS y gestión/renovación de certificados.
- **Confianza:** Alta sobre el archivo versionado; exposición condicionada al despliegue real.

### H-24 — Los PDFs de modelos laborales se sirven sin verificar el hash registrado

- **Severidad:** Media.
- **Estado:** CORREGIDO: descarga, firma y email verifican el hash del PDF almacenado.
- **Evidencia:** `services/labor_model_service.py:518-526` calcula y persiste hashes de PDF, pero `api/labor_models.py:270-276, 358-370` sirve el archivo directamente en descarga o email sin comparar el contenido con `rendered_pdf_sha256` o `final_pdf_sha256`. `DocumentService.get_document_file` sí realiza comprobación de integridad para documentos del hub.
- **Impacto:** Una modificación en disco puede entregarse como documento laboral válido sin detectar la divergencia con el hash guardado.
- **Causa raíz:** El flujo de modelos laborales evita el servicio común de lectura con verificación de integridad.
- **Remediación:** Verificar el hash correspondiente antes de descargar o adjuntar; fallar de forma explícita y registrar un evento de integridad.
- **Prueba y aceptación:** Alterar un byte en un PDF de prueba y comprobar que descarga y email se bloqueen; el archivo intacto debe seguir disponible.
- **Rollback:** Si hay PDFs legacy sin hash, aplicar una migración/control explícito para esos registros; no omitir silenciosamente un hash existente que no coincide.
- **Dependencias:** Calidad de hashes históricos y almacenamiento local.
- **Confianza:** Alta.

### H-25 — Se puede editar un modelo laboral ya renderizado y luego firmar el PDF obsoleto

- **Severidad:** Alta para integridad documental.
- **Estado:** CORREGIDO: editar o autocompletar invalida ruta/hash renderizados y vuelve el documento a borrador; render y edición serializan el acceso al registro.
- **Evidencia:** `api/labor_models.py:204-218, 239-249` permite PATCH/autofill mientras el documento está `LISTO_PARA_FIRMAR` y actualiza `fields` sin borrar `rendered_pdf_path`/hash ni volver a borrador. `api/labor_models.py:279-351` firma el PDF ya renderizado según estado y ruta, sin comparar sus datos con los campos actuales.
- **Impacto:** La representación de campos en la base puede no coincidir con el PDF que se firma y distribuye, debilitando evidencia y trazabilidad legal.
- **Causa raíz:** Editar no invalida el artefacto renderizado y la firma no verifica que se haya vuelto a renderizar.
- **Remediación:** Bloquear cambios después del render o invalidar ruta/hash y regresar el estado a borrador; antes de firmar, exigir un render vigente ligado al hash de los campos.
- **Prueba y aceptación:** Renderizar, modificar un campo y tratar de firmar; debe bloquearse o firmar exclusivamente un PDF regenerado que refleje el valor actualizado.
- **Rollback:** Si se requiere editar borradores listos, permitirlo solo mediante invalidación y regeneración atómica del PDF.
- **Dependencias:** Máquina de estados de modelos laborales y formato de hash de los campos.
- **Confianza:** Alta.

### H-26 — El registro de cambios de modelos laborales omite ediciones, autofill y eliminación

- **Severidad:** Media.
- **Estado:** Corregido en código; pendiente de validar la atomicidad en una base aislada.
- **Evidencia:** `api/labor_models.py:204-235, 239-253` actualiza campos y `api/labor_models.py:224-237` elimina lógicamente un documento, pero esos flujos no llaman a `audit`; creación, render, firma y email sí generan eventos.
- **Impacto:** No queda evidencia atribuible de quién cambió o eliminó un documento laboral ni de la transición de sus campos.
- **Causa raíz:** El registro de auditoría no cubre todas las mutaciones del ciclo de vida.
- **Remediación:** Registrar en la misma transacción actor, organización, acción, documento, campos modificados (sin datos innecesarios) y hashes antes/después.
- **Prueba y aceptación:** PATCH, autofill y delete deben producir un único evento durable; fallas deben revertir tanto la mutación como el evento.
- **Rollback:** Si el esquema de auditoría necesita cambios, mantener las mutaciones deshabilitadas hasta que el registro sea confiable.
- **Dependencias:** Esquema de auditoría y política de minimización de datos.
- **Confianza:** Alta.

### H-27 — Rechazar una firma no verifica el tenant del usuario autenticado

- **Severidad:** Media; requiere un token de solicitud válido y una cuenta autenticada con el mismo email en otro tenant.
- **Estado:** Corregido en código; pendiente de prueba con dos tenants.
- **Evidencia:** `modules/digital_signature.py:1786-1800` verifica que el email coincida, pero no compara `user.organization_id` con `data["organization_id"]`. La ruta de aceptación sí realiza explícitamente esa comparación (`modules/digital_signature.py:1583-1588`). El modelo permite email único por organización, no necesariamente global (`models/tables.py:86-88`).
- **Impacto:** Una sesión de otra organización con el mismo email puede rechazar una solicitud si obtiene el token bearer, mientras que la aceptación equivalente aplica también el control de organización.
- **Causa raíz:** Validaciones de identidad distintas entre aceptar y rechazar.
- **Remediación:** Aplicar al rechazo el mismo control de organización y propiedad usado en aceptación, además de conservar la validación del token.
- **Prueba y aceptación:** Con dos organizaciones y el mismo email, una sesión ajena no debe rechazar; la cuenta propietaria debe poder hacerlo.
- **Rollback:** No quitar la comprobación de tenant; si hay cuentas legítimas sin organización, definir un caso explícito y acotado.
- **Dependencias:** Política para usuarios empresariales compartidos entre organizaciones.
- **Confianza:** Alta sobre la diferencia de controles; explotación condicionada a la posesión del token.

### H-28 — La protección de intentos OTP de firma se reinicia al solicitar nuevos códigos

- **Severidad:** Media.
- **Estado:** Corregido en los flujos OTP comunes y frictionless: los intentos recientes se heredan al reenviar y un advisory lock serializa emisión/verificación; falta validación concurrente en PostgreSQL aislado.
- **Evidencia:** `modules/digital_signature.py:1116-1177` permite solicitar OTP repetidamente y solo invalida códigos anteriores de más de 30 segundos. `modules/digital_signature.py:1225-1298` aplica `OTP_MAX_ATTEMPTS` por fila y al fallar incrementa solo la fila más reciente consultada; el limitador de envío es por solicitud/IP, no un máximo acumulado por token/destinatario.
- **Impacto:** Quien tenga el token bearer puede solicitar códigos sucesivos y obtener nuevos grupos de intentos; el máximo configurado por código no representa un máximo acumulado por solicitud de firma.
- **Causa raíz:** El contador se reinicia por código y no existe cuota durable por token/destinatario para el ciclo completo.
- **Remediación:** Mantener un contador y cooldown por solicitud/destinatario que sobrevivan a reenvíos; serializar solicitudes concurrentes y limitar el envío en servidor.
- **Prueba y aceptación:** Reenviar códigos después de agotar intentos no debe aumentar el total permitido de pruebas; solicitudes concurrentes tampoco deben exceder el límite acumulado.
- **Rollback:** Si el límite bloquea usuarios legítimos, ajustar la cuota y cooldown con evidencia, sin volver a intentos ilimitados por reenvío.
- **Dependencias:** Política de recuperación y rate limiting detrás del proxy.
- **Confianza:** Alta.

### H-29 — El borrado de un firmante deja su archivo de firma en almacenamiento

- **Severidad:** Baja; el acceso por API deja de funcionar al borrarse el registro.
- **Estado:** Corregido en código; falta probar la limpieza y su ruta de error.
- **Evidencia:** `api/company_signers.py:153-179` elimina la fila después de validar la organización, pero no obtiene ni elimina el archivo de `signature_image_path`. La creación guarda ese archivo en disco y también la imagen en la fila (`api/company_signers.py:136`); al borrar la fila, la copia DB desaparece, pero el archivo queda huérfano.
- **Impacto:** La firma permanece como dato huérfano en disco después de eliminarse el firmante, contrariando la expectativa de borrado y aumentando el riesgo de exposición por acceso directo al almacenamiento o backups.
- **Causa raíz:** La eliminación de la entidad no tiene limpieza de sus artefactos asociados.
- **Remediación:** Eliminar o poner en cuarentena el archivo asociado de forma segura y auditar los fallos de limpieza.
- **Prueba y aceptación:** Tras eliminar un firmante de prueba, confirmar que no queda la fila ni el archivo físico; un fallo de limpieza debe ser visible y reintentable.
- **Rollback:** Si la eliminación física falla, conservar un estado de cuarentena no servible y una tarea de reintento; no restaurar exposición pública.
- **Dependencias:** Backups, política de conservación y consistencia DB/FS.
- **Confianza:** Alta sobre la ausencia de limpieza en la ruta examinada.

### H-30 — El render y la firma de modelos laborales evitan controles del servicio documental

- **Severidad:** Media; impacto de cifrado condicionado a `APP_ENCRYPTION_ENABLED` y a que no exista cifrado externo del volumen.
- **Estado:** Mitigado en código para archivos nuevos: render y PDF firmado se cifran con metadata/auditoría; descarga, firma y email descifran en temporales eliminados al terminar. Los archivos históricos aún requieren migración.
- **Evidencia:** `services/labor_model_service.py:495-516` guarda el PDF renderizado directamente en `storage/labor_models/...`; `api/labor_models.py:343-351` guarda la salida firmada y actualiza la ruta sin llamar a `encrypt_signed_pdf_result` ni a `persist_signed_pdf_encryption_metadata`. En contraste, `DocumentService.save_document` llama al servicio de cifrado cuando la opción está habilitada (`services/document_service.py:72-111`).
- **Impacto:** Los PDFs laborales con CUIL/DNI, domicilio y condiciones laborales quedan en texto claro y sin metadata de cifrado de aplicación cuando el resto de la plataforma opera con cifrado habilitado.
- **Causa raíz:** El flujo de documentos laborales escribe y firma archivos fuera del servicio común de cifrado.
- **Remediación:** La ruta de render cifra el PDF antes de persistir la ruta y la de firma cifra el PDF final y la imagen probatoria en la misma transacción de metadata. Los lectores verifican el hash y el propósito, auditan el descifrado y limpian temporales; el acceso legacy en claro queda explícitamente registrado mientras se migran datos anteriores.
- **Prueba y aceptación:** Las pruebas locales verifican cifrado/metadata, verificación hash y temporales. Antes del despliegue, probar con KMS y PostgreSQL aislados, migrar/conciliar PDFs históricos y comprobar limpieza de temporales tras éxito y error.
- **Rollback:** Mantener el despliegue en staging hasta verificar lectura de documentos históricos; no desactivar el descifrado de archivos ya cifrados ni servir archivos corruptos como fallback.
- **Dependencias:** KMS, migración de PDFs existentes, política de backups y cifrado externo.
- **Confianza:** Alta sobre el bypass en código; exposición en claro condicionada a controles externos.

### H-31 — El alta de empleado permite apropiarse de legajos preinscritos o auto-vincularse a una organización

- **Severidad:** Alta.
- **Estado:** Mitigado en código: exige un legajo preinscripto y el email ya registrado, cuya posesión se confirma por OTP; el camino con token exige vigencia y uso único. Pruebas de flujo pendientes.
- **Evidencia:** `api/auth.py:290-298` permite seleccionar un empleado preinscrito por DNI y organización cuando no se envía `invite_token`; `api/auth.py:310-328` reemplaza sus datos y elimina el token de invitación. Además, `register-lightweight` (`api/auth.py:432-514`) confía en el `organization_id`, DNI, CUIL y email del solicitante; cuando no encuentra empleado inserta uno nuevo como `pre_registered` (`:449-468`) y crea o vincula la cuenta. Envía OTP al email elegido por el solicitante (`:514-520`), y verificar el OTP cambia el usuario a `active` (`services/verification_service.py:298`).
- **Impacto:** Quien conozca identificadores personales y la organización puede vincular una cuenta a un legajo ajeno y recibir el OTP en un contacto que él mismo proporcionó. En la rama sin coincidencia, basta un `organization_id` válido para crear un empleado y una cuenta asociados a esa organización sin una aprobación empresarial comprobada.
- **Causa raíz:** Los identificadores de legajo se aceptan como prueba suficiente de posesión, sin exigir invitación válida ni verificar un canal previamente registrado.
- **Remediación:** Exigir invitación de un solo uso y vigencia, o una prueba de control de un canal ya verificado; no reemplazar datos existentes hasta completar esa prueba.
- **Prueba y aceptación:** Sin invitación ni acceso al contacto preexistente, no debe poder activarse ni modificarse un legajo ni crear un vínculo de empleado a una organización. Probar los casos de empleado preinscrito y de DNI/CUIL sin coincidencia.
- **Rollback:** Deshabilitar temporalmente el auto-match si la verificación nueva afecta altas legítimas; no restaurar el vínculo basado solo en DNI/CUIL.
- **Dependencias:** Política de invitaciones, contactos verificados y procedimiento de alta asistida.
- **Confianza:** Alta sobre la ausencia de prueba de posesión en los caminos indicados.

### H-32 — El borrado masivo de empleados elimina dependencias antes de validar el tenant

- **Severidad:** Alta; requiere que el administrador conozca IDs de empleados ajenos.
- **Estado:** Corregido en código; pendiente prueba de tenant cruzado en base aislada.
- **Evidencia:** `api/employees.py:1347-1360` borra dependencias por IDs recibidos sin `organization_id`; la restricción de organización solo se aplica después, al actualizar `employees` (`:1371-1375`). El borrado permanente repite el patrón en `:1458-1468`, incluyendo la desvinculación de recibos sin filtro de organización.
- **Impacto:** Un administrador puede eliminar datos dependientes de empleados de otra organización sin que se borre el empleado propietario; el borrado permanente además puede dejar recibos ajenos sin empleado.
- **Causa raíz:** La lista de IDs se usa para mutaciones globales antes de comprobar que cada empleado pertenece al tenant solicitante.
- **Remediación:** Resolver y bloquear primero los empleados dentro de la organización; derivar de esa consulta los IDs autorizados y usar esos IDs en todas las limpiezas.
- **Prueba y aceptación:** En una base aislada, enviar IDs propios y ajenos juntos; solo deben alterarse filas del tenant solicitante y los resultados deben informar los IDs rechazados sin mutarlos.
- **Rollback:** Si el cambio afecta una eliminación legítima, revertir únicamente la lógica de selección, manteniendo el filtro de tenant antes de cualquier mutación dependiente.
- **Dependencias:** Integridad referencial y política de borrado de recibos asociados.
- **Confianza:** Alta.

### H-33 — El borrado masivo puede cambiar recibos firmados a `pending_match`

- **Severidad:** Alta para la integridad documental.
- **Estado:** Corregido en código; pendiente prueba de recibos firmados con y sin evidencia.
- **Evidencia:** `_has_signed_receipts` solo cuenta recibos con una fila en `signature_evidence` (`api/employees.py:249-257`); el borrado lógico usa ese resultado como única barrera (`:1351-1359`) y luego cambia a `pending_match` todos los recibos del empleado (`:1380-1384`) sin excluir `status='signed'` ni fechas de firma. El borrado permanente también restablece el estado (`:1463-1467`) sin comprobación equivalente.
- **Impacto:** Un recibo marcado como firmado pero sin fila de evidencia puede perder su estado y vínculo con el empleado durante una operación masiva.
- **Causa raíz:** Se equipara “tiene evidencia registrada” con “está firmado”; los flujos masivos no preservan incondicionalmente los estados terminales.
- **Remediación:** Bloquear por estado y timestamps de firma, no solo por existencia de evidencia; compartir la misma política de protección usada por el borrado individual.
- **Prueba y aceptación:** Probar recibos firmados con y sin `signature_evidence`; el borrado masivo debe bloquearlos y conservar estado, propietario y archivo.
- **Rollback:** Deshabilitar el borrado masivo ante una regresión; no reparar el flujo revirtiendo recibos firmados a estado pendiente.
- **Dependencias:** Estados legacy, evidencia histórica y reglas de conservación legal.
- **Confianza:** Alta sobre las mutaciones; la afectación depende de la presencia de registros firmados sin evidencia.

### H-34 — El rematching por DNI no excluye recibos firmados ni eliminados

- **Severidad:** Alta para la integridad y atribución de documentos.
- **Estado:** Corregido en código; pendiente prueba de estados firmados, pendientes y eliminados.
- **Evidencia:** Al cambiar el DNI, `api/employees.py:956-974` asocia todo recibo huérfano que coincida con el nuevo DNI y asigna `pending_employer_signature`; la consulta no filtra estado, `signed_at`, `employee_signed_at` ni `is_deleted`.
- **Impacto:** Un recibo histórico o firmado que haya quedado sin empleado puede vincularse a otra persona por coincidencia de DNI y perder su estado terminal.
- **Causa raíz:** La asociación automática trata el DNI extraído como prueba suficiente y no limita el conjunto a documentos vigentes y pendientes.
- **Remediación:** Limitar el rematching a recibos activos, pendientes y sin evidencia/fechas de firma; los casos restantes deben requerir revisión administrativa y quedar auditados.
- **Prueba y aceptación:** Preparar recibos pendientes, firmados y eliminados con el mismo DNI; solo el pendiente activo debe ser asociado automáticamente.
- **Rollback:** Deshabilitar el rematching automático si aparecen falsos positivos; resolver los casos manualmente sin alterar el estado de los firmados.
- **Dependencias:** Calidad del OCR, unicidad del DNI por organización y reglas de migración legacy.
- **Confianza:** Alta.

### H-35 — Un empleado puede obtener un token o descargar un recibo legacy de otro tenant

- **Severidad:** Alta; depende de coincidencia de DNI/email con los metadatos de un recibo legacy ajeno.
- **Estado:** Corregido en código: rutas y helper validan tenant, propietario y borrado lógico; pendiente prueba multi-tenant.
- **Evidencia:** `api/receipts.py:1259-1317` obtiene el documento mediante `DocumentRepository.get_document`, que busca por ID y no filtra por organización (`services/document_repository.py:22-62`). Para legacy, tanto esa ruta como `download_receipt` aceptan DNI/email de metadata (`api/receipts.py:1280-1307, 1402-1422`), pero no comparan la organización del documento con la del usuario. `create_signature_request` usa el `org_id` del usuario sin cotejarlo con el tenant del recibo (`payroll_core.py:1165-1225`).
- **Impacto:** La ruta puede emitir una solicitud de firma asociada a un recibo de otra organización cuando coinciden datos personales, y la descarga puede revelar directamente el PDF de ese recibo; la solicitud también puede quedar asociada a tenant/empleado distintos al documento.
- **Causa raíz:** La búsqueda global por ID y el fallback por metadata sustituyen el control de tenant.
- **Remediación:** Buscar el documento dentro de `user.organization_id` y exigir una relación de empleado inequívoca; el helper de creación debe verificar que organización y empleado coincidan con el recibo.
- **Prueba y aceptación:** Un empleado de una organización no debe obtener token para un recibo de otra aunque coincidan DNI o email; probar también IDs inexistentes y recibos eliminados.
- **Rollback:** Deshabilitar temporalmente la generación self-service legacy si afecta casos legítimos; no retirar el filtro multiempresa.
- **Dependencias:** Resolución de identidad legacy, vínculos de empleados y tabla dual de recibos.
- **Confianza:** Alta sobre la omisión; explotación condicionada a una coincidencia de identidad.

### H-36 — La aceptación de TOS confía en la versión enviada por el cliente

- **Severidad:** Media.
- **Estado:** Corregido en código: el servidor exige la versión vigente y el hash SHA-256 configurado del contenido publicado, y persiste ambos. La migración aditiva que agrega el campo aún no fue aplicada.
- **Evidencia:** `AcceptTOSRequest` recibe `tos_version` del cliente y `/api/auth/accept-tos` la persiste directamente como la versión aceptada (`api/auth.py:682-710`). El frontend compara esa versión con su constante (`ui/tos-acceptance.js:22-24`), pero el servidor no comprueba cuál es la versión vigente.
- **Impacto:** Un cliente puede registrar aceptación para una versión arbitraria; además, los registros dejan de ser evidencia fiable de qué texto vigente aceptó cada usuario.
- **Causa raíz:** La versión contractual se trata como dato aportado por el cliente y no como configuración/versionado del servidor.
- **Remediación:** Se fijó la versión `1.0`, se calculó el SHA-256 sobre título, versión, fechas y HTML público, y se sincronizaron backend/frontend. La aceptación compara ambos valores, registra el hash en usuarios y auditoría y fuerza reaceptación cuando cambian.
- **Prueba y aceptación:** Pruebas locales rechazan hashes obsoletos y verifican que el hash/version de backend y frontend coincidan con el texto publicado. Pendiente aplicar la migración en PostgreSQL aislado y verificar registros históricos, cuyo hash queda nulo porque no puede reconstruirse qué texto aceptaron.
- **Rollback:** Mantener temporalmente la versión vigente anterior si hay divergencia de despliegue; no aceptar un valor arbitrario del cliente.
- **Dependencias:** Versionado y publicación de TOS, contenido histórico y política de reaceptación.
- **Confianza:** Alta.

### H-37 — El borrado individual puede eliminar físicamente un recibo con evidencia legal

- **Severidad:** Alta para conservación de evidencia.
- **Estado:** Corregido en código: recibos firmados o con evidencia se rechazan antes de borrar archivo o registro; pendiente prueba de integración.
- **Evidencia:** `api/receipts.py:976-1040` marca el recibo como eliminado mediante `UPDATE ... SET is_deleted = true`; después intenta borrar el PDF y el directorio de firmas (`:1042-1058`). El comentario asume que la FK `RESTRICT` impedirá borrar recibos con evidencia, pero un `UPDATE` no activa esa restricción y no hay consulta previa a `signature_evidence`.
- **Impacto:** El registro de evidencia puede permanecer en DB mientras se elimina el PDF firmado al que corresponde, impidiendo verificar o recuperar el documento.
- **Causa raíz:** Se confunde una restricción de borrado físico de fila con el borrado lógico y la eliminación independiente del archivo.
- **Remediación:** Bloquear explícitamente el borrado lógico/archivo si hay evidencia legal; si se necesita ocultar el recibo, conservar el artefacto y su cadena de custodia.
- **Prueba y aceptación:** Con un recibo firmado y evidencia, la ruta debe rechazar el borrado y mantener archivo, hash y evidencia; un recibo no firmado debe seguir el flujo permitido.
- **Rollback:** Restaurar el archivo desde backup solo como recuperación controlada y registrar su hash; no borrar evidencia para permitir la operación.
- **Dependencias:** Backups, almacenamiento y política de retención legal.
- **Confianza:** Alta.

### H-38 — El PDF de auditoría convierte estados desconocidos en resultados favorables

- **Severidad:** Alta para la confianza del informe.
- **Estado:** Corregido en código: estados ausentes, desconocidos o fuera de catálogo se muestran como indeterminados.
- **Evidencia:** `modules/pdf_reports.py:18-30` reemplaza `None`, `pending` y `unknown` por `VALID`, `GOOD` y `NOT REVOKED` en los estados de validación, OCSP y CRL.
- **Impacto:** El PDF puede afirmar que la firma es válida y no revocada cuando la comprobación está pendiente, desconocida o no disponible.
- **Causa raíz:** Los valores ausentes/desconocidos se normalizan como éxito en vez de un estado indeterminado.
- **Remediación:** Usar un estado explícito `UNKNOWN`/`NOT CHECKED`; el informe no debe convertir ausencia de evidencia en resultado positivo.
- **Prueba y aceptación:** Para cada campo ausente, desconocido o pendiente, el PDF debe mostrar indeterminado; solo estados validados explícitamente pueden aparecer como favorables.
- **Rollback:** No revertir a valores favorables por defecto; si hay incompatibilidad, omitir la afirmación y mostrar que no se pudo validar.
- **Dependencias:** Semántica de los estados que proveen PyHanko/OCSP/CRL.
- **Confianza:** Alta.

### H-39 — Valores de legajo controlados por usuarios se interpretan como markup al generar el PDF

- **Severidad:** Media.
- **Estado:** Corregido en código y cubierto por una prueba unitaria de escape.
- **Evidencia:** `EmployeePDFService._create_matrix_section` inserta `str(value)` directamente en `Paragraph` (`services/employee_pdf_service.py:132-146`); se usa para datos personales, laborales y bancarios (`:503-537`). Otras secciones sí escapan valores (`:243-251`), lo que confirma que el tratamiento no es consistente.
- **Impacto:** Un valor con etiquetas puede alterar el contenido/formato del legajo o provocar errores durante la generación; no se afirma SSRF ni ejecución de código del servidor.
- **Causa raíz:** Datos dinámicos no confiables se pasan al parser de markup de ReportLab.
- **Remediación:** Escapar todo texto dinámico en `Paragraph` mediante el helper ya usado en el servicio y mantener markup solo en etiquetas estáticas.
- **Prueba y aceptación:** Ingresar valores con `<`, `&`, etiquetas y markup malformado; el PDF debe mostrar texto literal y generarse sin fallar.
- **Rollback:** Si el escape afecta caracteres legítimos, ajustar el helper de escape; no volver a interpolar datos crudos.
- **Dependencias:** Formatos de salida PDF y caracteres permitidos en legajos.
- **Confianza:** Alta.

### H-40 — Los errores de validación registran valores de entrada sensibles

- **Severidad:** Media; el impacto depende del acceso y retención de logs.
- **Estado:** Corregido en código: respuesta y log conservan ubicación/tipo sin incluir entrada ni mensaje potencialmente sensible.
- **Evidencia:** El handler global registra `exc.errors()` completo y lo devuelve al cliente (`main.py:541-547`). Los errores de validación de Pydantic incluyen el valor recibido, que puede contener contraseñas, OTP y datos personales.
- **Impacto:** Los secretos enviados en una solicitud inválida pueden quedar en logs de aplicación y sistemas de observabilidad; además, la respuesta devuelve detalles de entrada innecesarios.
- **Causa raíz:** Se registran y serializan los errores sin eliminar el campo `input`.
- **Remediación:** Redactar los valores de entrada antes de registrar/devolver errores; conservar ubicación y tipo de error sin copiar datos sensibles.
- **Prueba y aceptación:** Enviar valores ficticios de contraseña/OTP inválidos y comprobar que no aparecen en respuesta ni logs, mientras el cliente recibe un error útil.
- **Rollback:** Si la respuesta pierde información diagnóstica, conservar códigos de campo/tipo, nunca el valor sensible.
- **Dependencias:** Configuración de logging, telemetría y retención.
- **Confianza:** Alta sobre el registro completo; exposición condicionada al tipo de error y al destino de logs.

### H-41 — Las firmas de usuario se guardan fuera del cifrado de aplicación

- **Severidad:** Media; exposición condicionada a almacenamiento externo cifrado.
- **Estado:** Mitigado en código para nuevas firmas cuando `APP_ENCRYPTION_ENABLED` está activo: se cifra y persiste metadata/auditoría; las rutas autorizadas descifran en temporales limpiados. Las firmas históricas sin metadata permanecen legacy y se registran al leerse; requieren migración.
- **Evidencia:** `api/signatures.py:247-292` escribe la imagen optimizada en el directorio persistente y registra la ruta en `user_signatures`; no llama al servicio de cifrado usado por otros archivos.
- **Impacto:** La imagen de firma queda legible para quien obtenga acceso al volumen/backups, incluso cuando el cifrado de aplicación esté habilitado para otros documentos.
- **Causa raíz:** El flujo de firma persiste imágenes directamente en disco y no integra metadata/cifrado.
- **Remediación:** Las nuevas imágenes se cifran con propósito `user_signature_image`; el descifrado verifica el hash y audita la lectura. El acceso a firmas legacy sin metadata se registra explícitamente y debe eliminarse tras migrarlas.
- **Prueba y aceptación:** Pruebas locales verifican propósito/tenant, hash y uso de temporales. Pendiente validar con KMS/PostgreSQL aislados y migrar firmas históricas antes de retirar el acceso legacy.
- **Rollback:** No exponer ciphertext como imagen ni borrar metadata de archivos cifrados; mantener el acceso legacy solo hasta completar una migración controlada.
- **Dependencias:** KMS, migración de firmas históricas y políticas de backups.
- **Confianza:** Alta sobre la omisión en esta ruta; exposición en claro condicionada a controles de infraestructura.

### H-42 — Cada carga de firma puede dejar una copia temporal permanente

- **Severidad:** Baja; aumenta con cargas repetidas.
- **Estado:** Corregido en código: el archivo temporal de origen se elimina en todas las salidas; falta probar el pipeline de errores en entorno aislado.
- **Evidencia:** `api/signatures.py:250-257` crea `tmp_path` dentro del directorio persistente del usuario y procesa una copia. En la ruta de duplicado solo elimina `opt_path` (`:271-275`); en la ruta normal reemplaza `opt_path` por la versión, pero tampoco elimina `tmp_path` (`:277-292`).
- **Impacto:** Las imágenes originales se acumulan fuera del control de versiones/pruning de `user_signatures`, incluso después de que se borren las versiones registradas.
- **Causa raíz:** La limpieza cubre el archivo optimizado, no el temporal fuente.
- **Remediación:** Usar `try/finally` para eliminar el origen temporal en todas las rutas, incluida duplicación y error; auditar fallos de limpieza.
- **Prueba y aceptación:** Tras carga nueva, duplicada y fallida, el directorio debe contener solo archivos registrados y vigentes.
- **Rollback:** Si el pipeline requiere conservar temporalmente el origen, moverlo a staging con TTL y limpieza comprobable.
- **Dependencias:** Política de retención de firmas y tareas de limpieza de almacenamiento.
- **Confianza:** Alta.

### H-43 — Un webhook puede firmarse con una clave HMAC vacía

- **Severidad:** Media; aplica si se configura una URL de webhook sin secreto.
- **Estado:** Corregido en código: el envío y la firma fallan cerrados si el secreto tiene menos de 32 caracteres; cubierto por prueba unitaria.
- **Evidencia:** `services/webhook_service.py:29-30` permite `WEBHOOK_SECRET=""`; `_sign_payload` usa ese valor directamente (`:47-52`) y el emisor solo comprueba que exista `WEBHOOK_URL` (`:71-74`).
- **Impacto:** El receptor no puede distinguir de forma fiable los eventos legítimos de solicitudes falsificadas si acepta la firma HMAC con clave vacía.
- **Causa raíz:** La configuración no valida que un secreto fuerte exista cuando el webhook está habilitado.
- **Remediación:** Rechazar el inicio o deshabilitar el envío si falta un secreto aleatorio suficiente; permitir rotación documentada.
- **Prueba y aceptación:** URL configurada sin secreto debe fallar cerrado; con secreto configurado, la firma debe validar y una clave incorrecta debe rechazarse.
- **Rollback:** Deshabilitar el webhook hasta configurar un secreto; no volver a HMAC con clave vacía.
- **Dependencias:** Configuración efectiva y validación que implemente el receptor.
- **Confianza:** Alta sobre la configuración; impacto condicionado a habilitar el webhook y a la validación del receptor.

### H-44 — El login empresarial ignora vencimiento y límite de uso de la clave

- **Severidad:** Media; aplica a claves configuradas con vencimiento o límite finito.
- **Estado:** Corregido en código: vencimiento y usos finitos se validan bajo bloqueo; claves `max_uses = -1` conservan su semántica ilimitada.
- **Evidencia:** `registration_keys` define `max_uses`, `current_uses` y `expires_at` (`models/registration_key.py:30-34`). `login_empresa` solo consulta `is_active`, `is_revoked` y `used_by_org_id` (`api/auth.py:147-154`) y no actualiza ni valida los otros campos.
- **Impacto:** Una clave marcada como vencida o agotada puede seguir creando sesiones empresariales mientras permanezca activa y no revocada.
- **Causa raíz:** El endpoint de autenticación no aplica todos los controles que expone el modelo de claves.
- **Remediación:** Validar expiración y límite de usos atómicamente; documentar explícitamente las claves permanentes y representarlas con valores sin límite.
- **Prueba y aceptación:** Claves vencidas y agotadas deben rechazarse incluso bajo solicitudes concurrentes; una clave permanente autorizada debe seguir funcionando.
- **Rollback:** Para claves empresariales permanentes, fijar un estado ilimitado explícito; no ignorar expiración/límite en registros que los tengan configurados.
- **Dependencias:** Uso previsto de claves employer y valores efectivos en producción.
- **Confianza:** Alta sobre los campos omitidos; impacto condicionado a que se configuren límites.

### H-45 — La configuración SMTP permite enviar credenciales sin TLS

- **Severidad:** Media; condicionada a `SMTP_SECURITY=none` o `GMAIL_FALLBACK_SECURITY=none`.
- **Estado:** Corregido en código: `none` se rechaza en producción antes de iniciar sesión SMTP.
- **Evidencia:** `services/email_service.py:252-267` acepta `none`, configura `use_tls=False` y `start_tls=False`, y luego inicia sesión SMTP. `config.py:186` usa STARTTLS por defecto, pero no hay una prohibición para producción.
- **Impacto:** En esa configuración, credenciales SMTP y contenido de correos —incluidos OTP— pueden viajar sin protección de transporte.
- **Causa raíz:** El modo sin cifrado se acepta sin distinguir desarrollo de producción.
- **Remediación:** Rechazar `none` en producción y exigir TLS; si se necesita un servidor local de pruebas, limitarlo explícitamente a desarrollo sin credenciales reales.
- **Prueba y aceptación:** La configuración productiva sin TLS debe impedir el envío antes de iniciar sesión; SSL/STARTTLS válidos deben seguir funcionando.
- **Rollback:** Corregir el endpoint SMTP para soportar TLS; no habilitar texto claro para restaurar el servicio.
- **Dependencias:** Variables de entorno y proveedor SMTP efectivo.
- **Confianza:** Alta sobre la opción permitida; exposición condicionada a su configuración.

### H-46 — Cambiar el email de la organización también cambia el login de todos sus administradores

- **Severidad:** Media.
- **Estado:** Corregido en código: los endpoints de organización ya no sincronizan el email de contacto con las cuentas admin.
- **Evidencia:** `api/organizations.py:179-185` sincroniza el email organizacional con todos los usuarios `admin` del tenant; `api/admin.py:319-340` repite el cambio en otro endpoint. No se verifica control del nuevo email antes de modificar las identidades de acceso.
- **Impacto:** Una actualización de contacto puede cambiar los correos de login de administradores que no iniciaron la operación y dirigir recuperaciones futuras a un buzón no verificado.
- **Causa raíz:** Se confunden el email de contacto empresarial y las credenciales de cada administrador.
- **Remediación:** Mantener esos datos separados; cambiar el email de login solo para el usuario que lo solicita y después de verificar el nuevo canal.
- **Prueba y aceptación:** Actualizar el email empresarial no debe cambiar la identidad de login de ningún usuario; el cambio individual debe requerir verificación.
- **Rollback:** Revertir los emails afectados usando un proceso verificado y auditable; no sincronizar automáticamente ambos campos.
- **Dependencias:** Recuperación de contraseña, unicidad de email y política de administradores múltiples.
- **Confianza:** Alta.

### H-47 — El login permite bloquear cuentas mediante intentos no autenticados

- **Severidad:** Media.
- **Estado:** Mitigado en código: se eliminó el bloqueo por intentos anónimos y se conserva el rate limit por IP; no hay aún limitación distribuida por identidad.
- **Evidencia:** `/login` acepta email, DNI o teléfono (`api/auth.py:561-572`); tras cinco fallos incrementa el contador y bloquea la cuenta por 15 minutos (`:585-597`). La limitación configurada es por solicitud/IP (`:549-551`), no impide que terceros distribuyan intentos contra una identidad conocida.
- **Impacto:** Un tercero que conozca el identificador de una persona puede provocar bloqueos repetidos sin autenticarse, afectando su disponibilidad de acceso.
- **Causa raíz:** El bloqueo permanente de la cuenta depende de errores controlables por un atacante anónimo.
- **Remediación:** Usar retraso progresivo y límites por identidad/IP combinados, CAPTCHA o desafío equivalente; evitar bloqueos prolongados que terceros puedan activar indefinidamente.
- **Prueba y aceptación:** Intentos desde distintas IP contra una cuenta no deben mantenerla bloqueada indefinidamente; el propietario debe poder recuperar acceso de forma segura.
- **Rollback:** Ajustar umbrales y recuperación ante falsos positivos sin eliminar controles contra fuerza bruta.
- **Dependencias:** Rate limiter distribuido, proxies confiables y canal de recuperación.
- **Confianza:** Alta sobre el bloqueo; abuso efectivo condicionado a conocer un identificador.

### H-48 — El token bearer de firma se almacena en claro junto al OTP

- **Severidad:** Media; impacto condicionado a lectura no autorizada de la tabla.
- **Estado:** Corregido en escritores/lectores; se añadió una migración de hash para filas existentes, aún no ejecutada.
- **Evidencia:** El envío OTP inserta el token crudo en `verification_codes.signature_token` (`modules/digital_signature.py:1181-1198`); la columna es `Text` (`models/tables.py:100-106`) y se consulta por igualdad en la verificación (`modules/digital_signature.py:1253-1259`). La tabla de solicitudes de firma, en cambio, conserva `token_hash`.
- **Impacto:** Una lectura de `verification_codes` revela tokens bearer activos que permiten consultar o firmar los documentos asociados, hasta su expiración/revocación.
- **Causa raíz:** El flujo de OTP guarda el token original como clave de asociación, pese a que puede buscarse mediante un hash.
- **Remediación:** Persistir un digest del token y consultar por digest; migrar/eliminar filas históricas en claro y limitar acceso a la tabla.
- **Prueba y aceptación:** Los tokens crudos no deben aparecer en filas ni logs; la verificación OTP debe continuar ligada a la solicitud correcta usando su digest.
- **Rollback:** Si la migración requiere compatibilidad temporal, admitir la columna antigua solo en lectura de filas históricas con caducidad breve y plan de eliminación.
- **Dependencias:** Migración de esquema, retención de OTP y revocación de solicitudes.
- **Confianza:** Alta.

### H-49 — La vista previa inline acepta documentos sin validar que sean PDF

- **Severidad:** Baja; requiere que un archivo activo sea cargado como `UNEMPLOYMENT` y abierto por un usuario.
- **Estado:** Corregido en código: la carga y la vista previa verifican la firma `%PDF-` antes de procesarlo o servirlo inline.
- **Evidencia:** `api/batches.py:37-43` solo exige extensión PDF para `PAYROLL`; los otros tipos aceptan cualquier extensión. `api/documents.py:142-166` permite preview inline de `UNEMPLOYMENT` y deja que `FileResponse` deduzca el tipo por nombre, sin validar contenido PDF ni forzar una descarga.
- **Impacto:** Un archivo activo como HTML, si se carga bajo ese tipo, puede servirse inline desde el origen de la aplicación en vez de como documento pasivo. La carga rastreada requiere administrador (`api/batches.py:16-17`), por lo que el riesgo depende de esa confianza.
- **Causa raíz:** La validación de formato no coincide con la ruta que presenta el archivo inline.
- **Remediación:** Restringir `UNEMPLOYMENT` a PDF real validado por contenido; usar `Content-Disposition: attachment` para formatos no previsualizables y separar documentos activos de un origen autenticado.
- **Prueba y aceptación:** Rechazar HTML/formatos no permitidos incluso con extensión o MIME falsos; los PDFs válidos deben previsualizarse sin contenido activo externo.
- **Rollback:** Deshabilitar preview hasta desplegar validación de contenido; no servir formatos arbitrarios inline.
- **Dependencias:** Tipos documentales permitidos y confianza del rol que carga documentos.
- **Confianza:** Alta sobre la falta de validación; exposición condicionada al archivo cargado.

### H-50 — La firma simple no excluye recibos eliminados lógicamente

- **Severidad:** Media.
- **Estado:** Corregido en código: las consultas de firma excluyen recibos eliminados lógicamente en ambas tablas.
- **Evidencia:** `simple_sign_receipt` consulta `receipts` por ID/usuario y `payroll_receipts` por ID/organización (`api/receipts.py:715-740`), pero no agrega `is_deleted = false` a ninguna consulta; luego permite firmar según estado (`:750-755`).
- **Impacto:** Un empleado que conozca el ID puede iniciar el flujo de firma de un recibo marcado como eliminado si conserva estado pendiente y el archivo todavía está disponible.
- **Causa raíz:** La ruta de firma consulta directamente las tablas y evita el filtro de eliminación que sí aplica `DocumentRepository`.
- **Remediación:** Excluir recibos eliminados al adquirir/bloquear el registro y volver a comprobar su estado antes de finalizar la firma.
- **Prueba y aceptación:** El mismo recibo pendiente debe firmarse antes de eliminarse y rechazarse después de `is_deleted=true`, tanto en legacy como en enterprise.
- **Rollback:** Si hay una recuperación legítima, restaurar primero el recibo mediante el flujo autorizado; no permitir firmar mientras esté eliminado.
- **Dependencias:** Semántica de borrado lógico y estado de archivos físicos.
- **Confianza:** Alta.

### H-51 — El login selecciona una cuenta sin resolver identificadores duplicados entre tenants

- **Estado:** Corregido en código: los identificadores ambiguos se rechazan con HTTP 409 y se excluyen usuarios/empleados eliminados.

- **Severidad:** Media; requiere identificadores de empleado duplicados entre organizaciones o colisiones entre email, DNI y teléfono.
- **Evidencia:** `/api/auth/login` busca por `u.email = :identifier OR e.dni = :identifier OR e.phone = :identifier` y toma una fila con `fetchone()` sin tenant ni orden (`api/auth.py:565-572`). DNI y legajo solo son únicos dentro de la organización, y el teléfono no tiene unicidad global (`models/tables.py:231, 305-307`). La unicidad de email no es uniforme: el modelo usa `(email, organization_id)` (`models/tables.py:87-88`), pero las migraciones del head añaden una restricción global sensible a mayúsculas (`18213eaa5dbc_add_employee_legajo_fields_v4.py:140`, `e468b5e58daf_add_unique_email_constraint_to_users.py:29-30`).
- **Impacto:** Cuando varias filas satisfacen el `OR`, la cuenta seleccionada depende del plan/orden de la consulta. La contraseña se compara solo con esa fila: las credenciales reutilizadas pueden abrir la cuenta inesperada y, de otro modo, el login falla de forma no determinista.
- **Causa raíz:** El endpoint trata identificadores que no son globalmente únicos como una clave global de login.
- **Remediación:** Exigir un identificador de tenant cuando haya colisiones o resolver cuentas mediante una identidad global inequívoca; rechazar resultados ambiguos en vez de aceptar la primera fila.
- **Prueba y aceptación:** Crear cuentas de prueba en dos organizaciones con el mismo email y, por separado, con DNI/teléfono coincidentes; cada intento debe seleccionar solo la cuenta solicitada o responder con ambigüedad, nunca emitir una sesión de otro tenant.
- **Rollback:** Si el cambio afecta cuentas legítimas compartidas, restablecer temporalmente el login solo mediante un selector explícito de organización; no volver a elegir una fila arbitraria.
- **Dependencias:** Política de unicidad de email, DNI y teléfono entre organizaciones y UX de selección de tenant.
- **Confianza:** Alta sobre la selección ambigua; impacto condicionado a identificadores duplicados y reutilización de credenciales.

### H-52 — La recuperación por OTP no vincula el código a una cuenta inequívoca

- **Estado:** Corregido en código: OTP y cambio de contraseña quedan ligados al mismo `user_id`; emails ambiguos se rechazan.

- **Severidad:** Media; requiere direcciones que difieran solo en mayúsculas/minúsculas o un esquema creado desde el modelo, donde emails repetidos por tenant están permitidos.
- **Evidencia:** `VerificationService.create_code` y `verify_code` buscan `users.id` con `email ILIKE` y `fetchone()` sin organización ni orden (`services/verification_service.py:123-126, 191-195`). El alta conserva el casing enviado por el usuario (`api/auth.py:341-343`), mientras que la unicidad global introducida por migraciones es sensible a casing (`18213eaa5dbc_add_employee_legajo_fields_v4.py:140`, `e468b5e58daf_add_unique_email_constraint_to_users.py:29-30`). Después, `/reset-password` vuelve a seleccionar la cuenta por `ILIKE` (`api/password_reset.py:145-148`); `/reset-clave-empresa` selecciona una cuenta admin con `ILIKE ... LIMIT 1` (`api/password_reset.py:199-202`).
- **Impacto:** El OTP acredita control del buzón, pero no identifica cuál de las cuentas que coinciden sin distinguir casing se pretende recuperar. El código puede quedar asociado a una fila mientras la mutación posterior selecciona otra, o una cuenta admin distinta puede ser objetivo de la recuperación de clave empresarial.
- **Causa raíz:** El flujo usa email como selector de cuenta y factor de recuperación sin vincular de forma durable el OTP y la operación al mismo `user_id` y organización.
- **Remediación:** Resolver la cuenta de forma inequívoca antes de emitir el código, persistir esa identidad junto al desafío y usar ese mismo `user_id` en la verificación y actualización; rechazar emails ambiguos.
- **Prueba y aceptación:** Con el mismo email en dos organizaciones y con cuentas admin/empleado, emitir y consumir OTP para ambos contextos; ninguna operación debe alterar otra cuenta que no sea la identidad a la que se vinculó el desafío.
- **Rollback:** Si la vinculación nueva bloquea recuperaciones legítimas, deshabilitar temporalmente el reset ambiguo y ofrecer recuperación asistida; no volver a elegir una fila por `LIMIT 1`.
- **Dependencias:** Unicidad/normalización de emails, esquema de códigos OTP y política de cuentas compartidas.
- **Confianza:** Alta sobre la falta de vínculo explícito; la selección cruzada depende de colisiones reales y del orden no garantizado de las consultas.

### H-53 — Los intentos fallidos concurrentes pueden evadir el contador de bloqueo

- **Estado:** No aplicable al login actual: el endpoint ya no usa el contador de bloqueo susceptible a carrera; queda un script de migración legacy sin uso en el endpoint.

- **Severidad:** Media.
- **Evidencia:** `/api/auth/login` obtiene `failed_login_attempts` sin bloqueo (`api/auth.py:565-572`). Ante contraseña incorrecta, calcula `attempts` en memoria y actualiza la columna con ese valor absoluto (`api/auth.py:585-592`); el limitador de ruta es por solicitud/IP (`api/auth.py:549-551`), no serializa los intentos por cuenta.
- **Impacto:** Varias solicitudes concurrentes pueden leer el mismo contador y escribir el mismo siguiente valor, de modo que un grupo de intentos incremente el contador una sola vez. Un atacante distribuido puede hacer más intentos de contraseña antes de activar el bloqueo que lo que su umbral pretende permitir.
- **Causa raíz:** El contador se actualiza mediante lectura-modificación-escritura no atómica, sin bloqueo de fila ni incremento SQL atómico.
- **Remediación:** Incrementar el contador atómicamente en SQL y establecer el bloqueo en la misma sentencia/transacción; considerar un control adicional distribuido por identidad.
- **Prueba y aceptación:** Partiendo de cero, disparar intentos inválidos concurrentes para una cuenta en una base aislada; el contador durable debe reflejar todos los intentos y el bloqueo debe activarse al alcanzar el umbral.
- **Rollback:** Si el bloqueo genera falsos positivos, ajustar umbral/cooldown manteniendo el incremento atómico y un control por identidad.
- **Dependencias:** Semántica de bloqueo en PostgreSQL y limitador distribuido/proxy.
- **Confianza:** Alta.

### H-54 — La cuota OTP por email se puede eludir variando mayúsculas

- **Estado:** Corregido en código: conteo por email y resolución de cuenta usan una forma normalizada.

- **Severidad:** Baja; requiere que el servicio de correo trate como equivalentes las variantes de mayúsculas y minúsculas.
- **Evidencia:** El control por email cuenta códigos con igualdad exacta (`email = :email`) en `services/verification_service.py:78-83`, pero `create_code` normaliza el email y busca la cuenta con `ILIKE` (`services/verification_service.py:123-125`). Así, distintas variantes de casing pueden apuntar al mismo usuario sin coincidir con el contador exacto; el control por IP es separado.
- **Impacto:** El máximo de envíos por email puede no acumularse entre variantes del mismo email, facilitando spam de OTP si además se rotan IPs o el límite por IP no es confiable.
- **Causa raíz:** El valor usado para limitar no comparte la normalización del identificador usado para localizar la cuenta.
- **Remediación:** Aplicar una normalización canónica idéntica antes del conteo y de la búsqueda, y limitar por `user_id` en vez del email recibido.
- **Prueba y aceptación:** Solicitar OTP usando variantes de mayúsculas del mismo email; todas deben consumir una única cuota por usuario y el umbral debe mantenerse con IPs distintas.
- **Rollback:** Si la normalización afecta direcciones legítimamente distintas, conservar el límite por `user_id` y revisar explícitamente la política de casing; no volver a contar el valor crudo.
- **Dependencias:** Semántica de casing del proveedor de correo y confiabilidad del límite por IP.
- **Confianza:** Alta sobre la discrepancia; impacto condicionado a la equivalencia del buzón y a la configuración del límite por IP.

### H-55 — El borrado masivo no protege recibos firmados solo por el empleado

- **Estado:** Corregido en código: bloqueo de filas, revisión de todas las señales de firma y limpieza física solo de filas efectivamente marcadas; falta prueba concurrente en PostgreSQL aislado.

- **Severidad:** Alta para la conservación de evidencia documental.
- **Evidencia:** `/api/receipts/bulk-delete` consulta `status` y `employer_signed_at`, pero no `employee_signed_at`, `signed_at` ni `processing_signature`, y no bloquea la fila con `FOR UPDATE` (`api/receipts.py:1075-1082`). Solo bloquea filas con `signature_evidence` o `employer_signed_at` (`api/receipts.py:1090-1110`); las demás se marcan eliminadas por ID sin revalidar su estado y sus archivos se borran (`api/receipts.py:1115-1129`). En contraste, el flujo de firma bloquea la fila con `FOR UPDATE` y marca `processing_signature` (`modules/digital_signature.py:278-292, 354-355`).
- **Impacto:** Un recibo firmado por el empleado, pero sin fila en `signature_evidence` ni firma patronal, se clasifica como seguro y puede perderse junto con su PDF. Además, una firma que comience después de la clasificación puede competir con el borrado: el borrado no toma el mismo bloqueo ni condiciona la actualización al estado observado.
- **Causa raíz:** La comprobación de firma es incompleta y no queda serializada con la mutación ni con la limpieza física.
- **Remediación:** Bloquear y volver a validar estado, fechas de firma y `processing_signature` dentro de la misma transacción; condicionar la mutación a ese estado y borrar el archivo solo después de confirmar el resultado.
- **Prueba y aceptación:** En una base aislada, probar recibos firmados por empleado con evidencia presente/ausente y ejecutar una firma en paralelo con bulk-delete; todo recibo firmado o en proceso debe quedar intacto y reportarse como bloqueado.
- **Rollback:** Deshabilitar el borrado masivo si aparece una regresión; no eliminar la condición sobre recibos firmados para recuperar disponibilidad.
- **Dependencias:** Estados legacy, integridad de `signature_evidence` y política de retención legal.
- **Confianza:** Alta.

### H-56 — La emisión PKI guarda una clave de firma sin cifrar sobre la ruta de la clave raíz

- **Estado:** Corregido en código: rutas por defecto separadas, no se escribe PEM privado legacy y archivos de clave/P12 reciben permisos restrictivos. Revisar archivos preexistentes antes del despliegue.

- **Severidad:** Media; afecta al ejecutar el inicializador PKI con las rutas por defecto.
- **Evidencia:** `X509_KEY_PATH` y `ROOT_KEY_PATH` tienen ambos por defecto `certs/root_key.pem` (`config.py:366-368`). `issue_signing_cert()` guarda el bundle P12, pero después escribe también la clave privada del firmante en `config.KEY_PATH` con `serialization.NoEncryption()` cuando la ruta difiere de la P12 (`services/pki_service.py:230-239`). La ruta de llamada encontrada en el repositorio es el script de inicialización de prueba (`tools/test_pki_flow.py:40-41`); no se comprobó su uso en producción.
- **Impacto:** Con los valores por defecto, ejecutar el inicializador reemplaza el archivo de la clave privada raíz cifrada por la clave privada del firmante en claro. Además de permitir falsificar firmas a quien pueda leer el archivo, la clave raíz deja de estar disponible para operaciones PKI posteriores.
- **Causa raíz:** Las rutas de las claves raíz y de firma comparten el mismo valor por defecto, y la compatibilidad legacy escribe la clave de firma sin cifrado ni control explícito de permisos.
- **Remediación:** Separar las rutas por defecto, impedir el reemplazo de la clave raíz y no persistir claves privadas legacy sin cifrar; aplicar permisos de archivo restrictivos y mantener la P12 cifrada.
- **Prueba y aceptación:** En un directorio temporal con configuración por defecto, ejecutar el inicializador y verificar que la clave raíz no se sobrescriba, que el PEM de firma esté cifrado o no se genere y que los permisos sean privados.
- **Rollback:** No restaurar la escritura en la ruta compartida; si una integración necesita el PEM legacy, usar una ruta dedicada, cifrada y con permisos restrictivos.
- **Dependencias:** Configuración efectiva de rutas, uso del script de inicialización y controles de acceso al filesystem.
- **Confianza:** Alta sobre la colisión y la escritura en claro; exposición operativa condicionada a ejecutar el inicializador y a los permisos reales del archivo.

### H-57 — La PKI anuncia revocación, pero el CRL generado siempre está vacío

- **Estado:** Implementado en código y probado localmente; despliegue pendiente de aplicar `20261029_pki_certificate_revocations` y configurar `PKI_REVOCATION_OPERATOR_USER_IDS`. La migración no se ejecutó.

- **Severidad:** Media; aumenta a alta si se compromete la clave de firma.
- **Evidencia:** Los certificados de firma publican extensiones CRL y OCSP (`services/pki_service.py:180-209`). `generate_crl()` genera una lista sin certificados revocados (`services/pki_service.py:93-114`), y el endpoint OCSP responde `tryLater`, delegando la comprobación al CRL (`api/pki.py:55-69`). La validación consumidora interpreta cualquier certificado ausente del CRL como válido (`services/x509_service.py:183-191`). Aunque existe un campo `status` con valor posible `revoked` en `pki_key_metadata`, no se encontró un flujo que lo use para poblar el CRL.
- **Impacto:** No hay un mecanismo funcional para invalidar una clave/certificado de firma comprometido antes de su vencimiento; la distribución anuncia comprobación de revocación, pero la respuesta disponible seguirá considerando válido el certificado.
- **Causa raíz:** El CRL tiene implementación de solo emisión y carece de fuente de revocaciones; OCSP no ofrece respuestas de estado y remite al mismo CRL vacío.
- **Remediación:** Se agregó persistencia de revocaciones por emisor/serial, huella de certificado, motivo y actor; el endpoint autenticado `POST /pki/revocations` permite revocar solo a IDs configurados explícitamente. El CRL firmado se regenera al revocar y se publica únicamente si coincide con la base y está vigente. La firma X.509 mantiene un advisory lock mientras firma y falla cerrada ante certificado revocado o estado no disponible. El verificador CRL comprueba emisor, firma y vigencia; OCSP conserva `tryLater` y delega en el CRL.
- **Prueba y aceptación:** `tests/test_pki_revocation.py` valida persistencia, duplicados, rechazo de certificados de otra CA, firma/serial del CRL, detección de revocados, rechazo de CRL alterado, autorización fail-closed y revocación/publicación por API. Las siete pruebas locales pasan. En staging/PostgreSQL se debe aplicar la migración, configurar operadores, revocar un certificado de prueba y verificar que el CRL servido y los flujos de firma reflejen la revocación; no habilitar el endpoint antes de esos pasos.
- **Rollback:** No retirar los puntos de distribución existentes hasta que la verificación de revocación esté implementada y desplegada; coordinar el cambio con consumidores de certificados.
- **Dependencias:** Migración PostgreSQL, lista `PKI_REVOCATION_OPERATOR_USER_IDS`, acceso cifrado a la clave raíz y política de validación de firma.
- **Confianza:** Alta sobre que el CRL está vacío y OCSP no resuelve estados; la consecuencia práctica depende del uso de esos certificados y de la exposición de la clave.

### H-58 — La migración de legajos elimina tablas con datos sin migrarlos

- **Estado:** Parcial: se retiraron los `DROP ... CASCADE` del archivo de migración para futuras instalaciones; una base que ya marcó esa revisión aplicada requiere inspección/recuperación desde backup.

- **Severidad:** Alta si las tablas de origen contienen registros.
- **Evidencia:** La versión anterior de `18213eaa5dbc` ejecutaba `DROP TABLE IF EXISTS ... CASCADE` sobre cuatro tablas auxiliares sin backfill. Esas instrucciones se retiraron del archivo fuente; una base que ya aplicó y registró esa revisión no vuelve a ejecutarla ni recupera los datos perdidos. La revisión está en la cadena que alcanza el head `20261025_employee_legajo_signatures`.
- **Impacto:** Una actualización de una base que tenga datos en esas tablas descarta información de perfil, familiares, condiciones laborales, salud y datos bancarios/CBU; `CASCADE` puede además borrar objetos dependientes. No se puede recuperar desde la migración.
- **Causa raíz:** El cambio reemplaza el modelo de tablas auxiliares con columnas en `employees`, pero elimina el esquema anterior sin etapa de backfill ni verificación de conteos.
- **Remediación:** Migrar y validar cada dato en el nuevo esquema antes de borrar las tablas; preservar datos que no tengan destino mediante tablas versionadas/archivadas y evitar `CASCADE` no justificado.
- **Prueba y aceptación:** En una base aislada con filas representativas en cada tabla y objetos dependientes, ejecutar el upgrade y comprobar que todos los datos permanezcan accesibles y que los conteos/hashes coincidan; el despliegue debe abortar si falla el backfill.
- **Rollback:** No intentar restaurar solo el esquema anterior después de perder los datos; recuperar desde backup verificado y corregir el procedimiento con migración de datos reversible.
- **Dependencias:** Esquema real previo al despliegue, existencia/contenido de las tablas auxiliares y política de respaldo.
- **Confianza:** Alta sobre la eliminación sin backfill; la pérdida efectiva depende de que esas tablas contengan datos al ejecutar el upgrade.

### H-59 — La cadena hash de auditoría se bifurca con inserciones concurrentes

- **Estado:** Corregido en código y nueva migración correctiva con advisory lock; pendiente aplicar y validar en PostgreSQL aislado.

- **Severidad:** Media para la confiabilidad de la evidencia de auditoría.
- **Evidencia:** El trigger de inserción lee `chain_hash` de la fila con mayor `id` (`alembic/versions/72d2ed2c2f0b_gap_closure_008_industrial_hardening.py:110`) y calcula el hash nuevo, pero no bloquea la fila/encabezado ni serializa escritores (`:109-117`). `audit_log.id` es autoincremental (`models/tables.py:745`), y las inserciones provienen de la aplicación (`payroll_core.py:788-809`).
- **Impacto:** Dos transacciones simultáneas pueden leer el mismo hash previo y anexar filas distintas que apuntan al mismo predecesor; la secuencia deja de ser una cadena única y pierde capacidad de demostrar el orden íntegro de los eventos.
- **Causa raíz:** El trigger implementa el encadenamiento como una lectura del último registro visible sin exclusión mutua ni una fila/cursor de cabeza que serialice las inserciones.
- **Remediación:** Serializar la asignación del hash previo con un bloqueo transaccional compartido por todos los escritores (por ejemplo, una fila de cabeza bloqueada) y definir una secuencia verificable, incluyendo una rutina de validación que detecte bifurcaciones.
- **Prueba y aceptación:** En PostgreSQL aislado, coordinar dos inserciones concurrentes y verificar que cada fila nueva encadene exactamente con la anterior en el orden definido, sin hashes predecesores repetidos para ramas distintas.
- **Rollback:** Desactivar la presentación de la cadena como evidencia verificable si se detectan bifurcaciones; conservar los registros y reparar/verificar la secuencia sin reescribir evidencia silenciosamente.
- **Dependencias:** Nivel de concurrencia de inserciones y forma en que el producto expone o verifica la cadena.
- **Confianza:** Alta sobre la carrera en el trigger; el impacto depende de inserciones concurrentes y de que se use la cadena como garantía de integridad.

### H-60 — La migración de sincronización de esquema no ejecuta su DDL

- **Estado:** Parcial: se corrigió la indentación para nuevas ejecuciones; bases que ya registraron la revisión requieren una migración correctiva específica, no generada por depender del esquema real. La generación offline (`alembic upgrade head --sql`) también se detiene en esta revisión porque intenta inspeccionar un `MockConnection`; la validación requiere PostgreSQL aislado y su esquema de partida.

- **Severidad:** Media para la consistencia de las restricciones de esquema.
- **Evidencia:** La revisión fuente tenía las operaciones de DDL indentadas dentro de un guard que retornaba si faltaba `audit_log`, lo que hacía que nunca se ejecutaran. Se corrigió la indentación, pero una base que ya marcó esa revisión aplicada no vuelve a ejecutarla; el estado real de esas columnas y restricciones debe revisarse antes de preparar una migración correctiva.
- **Impacto:** La migración queda marcada como aplicada sin realizar los cambios esperados. La base puede conservar columnas anulables o roles sin la restricción prevista, en divergencia con el modelo y las migraciones posteriores; el `downgrade()` intenta revertir cambios que este `upgrade()` nunca hizo.
- **Causa raíz:** El bloque autogenerado quedó indentado dentro del guard después del `return`.
- **Remediación:** Mover el DDL fuera del guard, comprobar cada tabla/columna requerida individualmente y hacer el `downgrade()` coherente con los cambios realmente aplicados.
- **Prueba y aceptación:** Ejecutar la migración en PostgreSQL aislado con `audit_log` presente y ausente; verificar los cambios previstos y comparar el esquema resultante con el modelo, además de probar upgrade/downgrade.
- **Rollback:** No ejecutar el `downgrade()` actual en producción sin revisar el esquema real y respaldar datos; reparar la migración mediante una nueva revisión correctiva.
- **Dependencias:** Esquema de baseline, tablas preexistentes y migraciones posteriores.
- **Confianza:** Alta en que el `upgrade()` no ejecuta su DDL; el impacto operativo depende del esquema de partida.

### H-61 — Dos migraciones importan cada recibo legado con IDs diferentes

- **Estado:** Parcial: la primera importación ahora conserva `payroll_receipts.id`; duplicados ya existentes no se reconciliaron porque hay que preservar sus referencias.

- **Severidad:** Media para la integridad y consistencia de los recibos migrados.
- **Evidencia:** `a119592bdd0f` ahora inserta `pr.id`, de modo que colisiona con la copia posterior de `72d2ed2c2f0b` y su `ON CONFLICT (id) DO NOTHING` evita duplicar filas en upgrades futuros. Bases que ya ejecutaron la versión anterior pudieron conservar IDs generados y duplicados; la reconciliación exige preservar referencias y no se hizo automáticamente.
- **Impacto:** La tabla `receipts` queda con filas redundantes por recibo legado. Algunas respuestas API deduplican por hash, pero eso no elimina las filas ni cubre consumidores que consultan por ID; las dos copias pueden divergir cuando se actualiza o firma solo una.
- **Causa raíz:** La segunda importación usa el ID de origen como clave de idempotencia, aunque la primera ya había importado los mismos registros con IDs generados.
- **Remediación:** Consolidar la migración en una sola importación o guardar una correspondencia única entre ID de origen y destino, y resolver los duplicados existentes con una migración revisada que preserve referencias y firmas.
- **Prueba y aceptación:** En PostgreSQL aislado, cargar recibos representativos, ejecutar la cadena desde `a119592bdd0f` hasta `72d2ed2c2f0b` y comprobar una sola fila destino por recibo fuente, con ID, organización, hash, metadatos y referencias conservadas.
- **Rollback:** No borrar filas por igualdad de hash sin validar la identidad de origen y las referencias asociadas; respaldar y reconciliar IDs antes de aplicar una limpieza.
- **Dependencias:** Datos existentes en `payroll_receipts`, existencia del usuario asociado y estado real de las referencias a recibos.
- **Confianza:** Alta sobre la importación doble con IDs diferentes; el impacto funcional depende de qué consumidores operen sobre ambas filas.

### H-62 — La rotación de claves omite registros al paginar sobre un conjunto que modifica

- **Estado:** Corregido en código: cursor estable por UUID, lote positivo y verificación final de filas con clave anterior; falta ejercicio con KMS/base aislados.

- **Severidad:** Alta si, tras la ejecución, se retira o deshabilita la clave anterior.
- **Evidencia:** La versión anterior de `scripts/rewrap_data_keys.py` usaba `LIMIT/OFFSET` mientras las filas procesadas salían del filtro `kms_key_id = :old_key_id`. Ahora itera por cursor UUID estable, rechaza tamaños de lote no positivos y consulta al final si quedaron filas con la clave anterior.
- **Impacto:** La rotación puede terminar con claves de datos todavía envueltas por la clave anterior. Si esta se deshabilita o elimina, los archivos correspondientes no podrán descifrarse. La condición no ocurre con `--dry-run`, ya que no modifica las filas.
- **Causa raíz:** Paginación por offset sobre un conjunto cuya cardinalidad disminuye dentro del mismo proceso.
- **Remediación:** Usar paginación por cursor estable, bloquear/capturar IDs antes de modificar o consumir siempre el primer lote pendiente; validar al final que no queden filas con la clave anterior y reportar el resultado como fallo si las hay.
- **Prueba y aceptación:** Con más de dos lotes de filas de prueba, ejecutar la rotación con actualización real y comprobar que todas cambian de clave, que no se omite ninguna y que todas se pueden descifrar con la nueva.
- **Rollback:** No retirar la clave anterior hasta verificar en base de datos que no quedan filas asociadas y hasta validar descifrado de muestra.
- **Dependencias:** Número de filas por encima de `--batch-size`, ejecución sin `--dry-run` y ciclo de vida de la clave anterior.
- **Confianza:** Alta; la paginación y la mutación del filtro son visibles en el mismo ciclo.

### H-63 — Hay un token de firma bearer incrustado en herramientas de diagnóstico

- **Estado:** El literal fue retirado y el diagnóstico exige `DEBUG_SIGNATURE_TOKEN` sin imprimirlo; la revocación del token y limpieza del historial requieren comprobación operativa.

- **Severidad:** Alta si el token todavía corresponde a una solicitud pendiente y no vencida; vigencia actual no verificada.
- **Evidencia:** Las versiones anteriores de `scripts/debug_409.py` y `scripts/debug_409_v2.py` contenían el mismo token literal; el literal se retiró y ambos scripts ahora requieren `DEBUG_SIGNATURE_TOKEN` sin imprimirlo. La validación busca por hash y rechaza solicitudes vencidas (`services/signature_service.py:117-155`); la ruta pública de vista usa el token como autorización y entrega el PDF (`modules/digital_signature.py:1432-1464`).
- **Impacto:** Cualquier persona con acceso al código puede reutilizar el token durante su vigencia para ver el documento laboral asociado, sin iniciar sesión. No se comprobó si la solicitud sigue activa.
- **Causa raíz:** Credencial temporal realista almacenada en claro en scripts de diagnóstico versionados y además impresa en salida.
- **Remediación:** Revocar la solicitud asociada si aún está activa, retirar el secreto del historial del repositorio y usar identificadores de prueba no válidos para diagnósticos; rotar/invalidar tokens que hayan quedado expuestos.
- **Prueba y aceptación:** Confirmar por un canal administrativo que el token ya no valida; escanear el repositorio y su historial por el valor literal sin mostrarlo en logs y asegurar que no queden tokens operativos.
- **Rollback:** No reactivar el token expuesto; emitir uno nuevo solo mediante el flujo autorizado y con vencimiento limitado.
- **Dependencias:** Estado y vencimiento de la solicitud, acceso al repositorio y exposición de sus clones/logs.
- **Confianza:** Alta sobre la exposición del token y su función de bearer; desconocida sobre su vigencia actual.

### H-64 — La activación masiva establece el CUIL como contraseña y verifica la cuenta

- **Estado:** Corregido: la opción de ejecución ahora falla cerrada; no establece contraseñas ni activa cuentas.

- **Severidad:** Alta si se ejecuta contra usuarios reales.
- **Evidencia:** `scripts/migrations/activate_zedil_employees.py:131-140` calcula el hash de `cuil` y actualiza `password_hash`, `is_verified = true` y `user_status = 'active'`; el cambio se aplica con `--execute` (`:164-168`).
- **Impacto:** La identidad fiscal, que no es un secreto de autenticación y puede ser conocida por terceros, pasa a ser contraseña de acceso; además, la cuenta se activa sin una prueba de control del correo/teléfono ni un cambio obligatorio de contraseña.
- **Causa raíz:** Usar un identificador personal estable como contraseña inicial y mezclar activación administrativa con verificación de identidad.
- **Remediación:** Retirar el establecimiento de contraseñas basadas en CUIL; emitir un enlace de activación de un solo uso, con expiración, y exigir que el usuario establezca una contraseña propia antes de habilitar la cuenta.
- **Prueba y aceptación:** En un entorno aislado, ejecutar el flujo de alta y verificar que no se acepta CUIL/DNI como contraseña predeterminada, que la cuenta no queda verificada antes de completar el desafío y que el secreto inicial no se registra.
- **Rollback:** Invalidar las contraseñas emitidas por este script, revocar sesiones y forzar restablecimiento individual de las cuentas afectadas.
- **Dependencias:** Ejecución con `--execute`, cuentas reales vinculadas a la organización objetivo y disponibilidad/conocimiento de los CUIL.
- **Confianza:** Alta sobre el comportamiento del script; exposición efectiva condicionada a su ejecución.

### H-65 — El script de activación puede marcar usuarios verificados sin completar OTP

- **Estado:** Corregido: la opción de bypass falla cerrada; OTP normal sigue siendo obligatorio.

- **Severidad:** Media si se ejecuta para cuentas que todavía dependen de verificación.
- **Evidencia:** `scripts/migrations/skip_otp_zedil_users.py:57-67` selecciona usuarios `pending_verification`; con `--execute`, actualiza todos a `user_status = 'active'` e `is_verified = true` sin validar OTP o posesión del canal (`:90-106`, `:123-127`).
- **Impacto:** Las cuentas seleccionadas quedan habilitadas aunque el usuario no haya probado control del canal de contacto. El alcance se limita a la organización fijada en el script, pero incluye todos sus usuarios pendientes.
- **Causa raíz:** Un procedimiento operativo convierte un estado pendiente en verificado sin evidencia de verificación.
- **Remediación:** No omitir el desafío; usar un flujo de invitación/activación de un solo uso o exigir aprobación autenticada por usuario y registrar una excepción explícita con motivo y vencimiento.
- **Prueba y aceptación:** Verificar que la activación no modifique cuentas hasta validar un desafío, y que cualquier excepción deje evidencia individual, actor y motivo.
- **Rollback:** Revertir el estado de las cuentas habilitadas sin comprobación, revocar sus sesiones y solicitar una verificación de canal.
- **Dependencias:** Ejecución con `--execute`, usuarios pendientes en la organización y controles aplicados al iniciar sesión.
- **Confianza:** Alta sobre la omisión de OTP en el script; impacto condicionado a su uso.

### H-66 — La asignación de firmas vincula imágenes solo por nombre normalizado

- **Estado:** Corregido: nombres solo sugieren en dry-run; ejecución requiere mapping JSON revisado de `user_id` a filename, con IDs/archivos válidos y sin reutilización.

- **Severidad:** Alta para la integridad de firmas de legajos/recibos si hay nombres repetidos o un archivo mal nombrado.
- **Evidencia:** `scripts/migrations/assign_signatures_zedil.py:70-72` crea un mapa por nombre normalizado, y `:116-128` asigna la ruta encontrada a cada usuario solo por ese nombre; no compara DNI/CUIL, no rechaza colisiones ni consume cada firma una sola vez. Con `--execute` inserta la imagen como firma activa del usuario (`:139-168`). La aplicación luego usa esa firma almacenada para firmar como el usuario (`modules/digital_signature.py:1607-1621`).
- **Impacto:** Una colisión de nombres o un nombre de archivo incorrecto puede atribuir la firma manuscrita de otra persona y usarla en documentos legales desde la cuenta correspondiente. No se comprobó que ya haya ocurrido una asignación errónea.
- **Causa raíz:** Emparejamiento no verificado por nombre, sin unicidad, evidencia de identidad ni revisión individual.
- **Remediación:** No habilitar la asignación automática por nombre; requerir un identificador inequívoco verificado por RR. HH. y revisión previa, y abortar si hay múltiples candidatos o firmas repetidas.
- **Prueba y aceptación:** En fixtures locales con nombres duplicados, variantes normalizadas y archivos ambiguos, el proceso debe negarse a asignar hasta que cada asociación se valide individualmente; comprobar que una firma no pueda quedar activa en la cuenta equivocada.
- **Rollback:** Desactivar firmas asignadas por este proceso hasta reconciliar titularidad; revisar documentos firmados con ellas y preservar evidencia original.
- **Dependencias:** Ejecución con `--execute`, calidad/unicidad de nombres y nombres de archivos, y uso posterior de firmas almacenadas.
- **Confianza:** Alta sobre la debilidad del criterio de asignación; el impacto depende de que haya colisiones o errores de correspondencia.

### H-67 — El purgado total de base no tiene un guard de producción ni confirmación

- **Estado:** Corregido en código: dry-run por defecto, URL exclusiva, base local con nombre de test, rechazo en producción y confirmación exacta para ejecutar.

- **Severidad:** Alta si el script apunta a la base productiva.
- **Evidencia:** `scripts/purge_db.py:6-9` carga `DATABASE_URL` desde el entorno/.env y crea el engine sin validar entorno o destino; `:47-62` desactiva triggers, vacía todas las tablas enumeradas —incluidos auditoría, usuarios, recibos y organizaciones— y confirma la transacción, sin dry-run ni confirmación interactiva.
- **Impacto:** Una ejecución accidental con credenciales productivas borra de forma irreversible datos de todas las organizaciones y su evidencia asociada; el proceso desactiva además triggers de protección durante la operación.
- **Causa raíz:** El script de purgado opera sobre cualquier `DATABASE_URL` disponible sin un control explícito de entorno/destino ni una segunda confirmación.
- **Remediación:** Denegar por defecto bases productivas mediante configuración confiable del entorno, requerir una opción de confirmación que coincida con el nombre/host esperado y ofrecer solo una inspección `--dry-run` hasta la confirmación.
- **Prueba y aceptación:** En base efímera, confirmar que el modo normal no escribe, que un destino productivo/ambiguo se rechaza y que la operación solo procede tras validar la confirmación esperada.
- **Rollback:** No existe rollback tras el commit; restaurar únicamente desde backup probado y preservar copias de auditoría externas.
- **Dependencias:** Ejecución manual/automatizada del script, valor de `DATABASE_URL` y disponibilidad de backups.
- **Confianza:** Alta sobre el alcance destructivo y ausencia de guard; impacto condicionado a apuntar y ejecutarse contra producción.

### H-68 — El mantenimiento puede borrar archivos ajenos en `/tmp`

- **Estado:** Corregido: exportaciones usan el directorio restringido de la aplicación y la limpieza solo toca archivos con prefijo propio.

- **Severidad:** Media para disponibilidad y retención temporal.
- **Evidencia:** `scripts/maintenance.py:29` fija `/tmp` como directorio temporal; `:58-75` recorre recursivamente cualquier archivo con más de 24 horas y lo elimina si `DRY_RUN` está desactivado. `cleanup_temp_zips()` también selecciona ZIPs por antigüedad y extensión, sin comprobar que pertenezcan a MyManageRH (`:81-103`). `--execute` desactiva el dry-run (`:291-301`).
- **Impacto:** La tarea puede eliminar archivos temporales de otros procesos/usuarios y ZIPs ajenos o aún necesarios, si sus permisos permiten el borrado.
- **Causa raíz:** La limpieza usa el directorio temporal global y criterios genéricos de edad/tipo en vez de un subdirectorio y prefijos controlados por la aplicación.
- **Remediación:** Limitar el barrido a un directorio dedicado de la aplicación y nombres de archivos propios, verificar propietario y estado antes de borrar, y mantener el modo de simulación como valor por defecto.
- **Prueba y aceptación:** Crear archivos propios y ajenos en un `/tmp` temporal de prueba, ejecutar la limpieza y confirmar que solo se eliminan los marcados como huérfanos de la aplicación.
- **Rollback:** No existe restauración garantizada tras borrar; recuperar desde el proceso propietario o backup temporal.
- **Dependencias:** Ejecución con `--execute`, permisos del usuario y contenido del directorio temporal.
- **Confianza:** Alta en el alcance genérico de la búsqueda y borrado; impacto condicionado a los permisos y archivos presentes.

### H-69 — El aplicador de hardening retorna éxito incluso cuando revierte por error

- **Estado:** Corregido en código: faltantes y excepciones se propagan y producen salida no cero.

- **Severidad:** Media para la confiabilidad del despliegue de controles.
- **Evidencia:** `scripts/apply_hardening.py:57-62` captura cualquier excepción, ejecuta rollback, registra el error y cierra la sesión, pero no relanza la excepción ni termina con código distinto de cero. La ruta de archivo SQL faltante también retorna normalmente (`:15-18`).
- **Impacto:** Automatización o un operador que confíe en el código de salida puede asumir que triggers/RLS/inmutabilidad quedaron aplicados aunque la transacción completa haya sido revertida o falten archivos.
- **Causa raíz:** Errores de aplicación se convierten en mensajes de log sin estado de fallo para el proceso llamador.
- **Remediación:** Propagar la excepción o finalizar con código distinto de cero; comprobar explícitamente que cada archivo obligatorio existe y validar después que los controles quedaron instalados.
- **Prueba y aceptación:** Forzar un error SQL y un archivo requerido ausente; en ambos casos el comando debe salir distinto de cero y no reportar éxito.
- **Rollback:** Corregir el origen del error y volver a aplicar; no depender del estado de salida actual para certificar el hardening.
- **Dependencias:** Uso en despliegue manual/automatizado y lectura de sus logs/códigos de salida.
- **Confianza:** Alta; el flujo de excepción termina sin propagar fallo.

### H-70 — Un tamaño de lote cero deja la rotación de claves en un bucle infinito

- **Estado:** Corregido en código: `--batch-size` menor que uno se rechaza antes de abrir la base.

- **Severidad:** Baja para disponibilidad operativa.
- **Evidencia:** `scripts/rewrap_data_keys.py:69-73` acepta `--batch-size` como entero sin validar que sea positivo. Si existen registros, el bucle continúa mientras `offset < count_row` (`:139-153`); con `LIMIT 0` no devuelve filas y `offset += args.batch_size` no avanza (`:242`).
- **Impacto:** Una ejecución con `--batch-size 0` consume el proceso indefinidamente sin progresar ni terminar la rotación.
- **Causa raíz:** No se valida el parámetro que controla el límite y el avance del ciclo.
- **Remediación:** Rechazar tamaños menores que uno en el parseo de argumentos antes de abrir la base.
- **Prueba y aceptación:** `--batch-size 0` y valores negativos deben fallar inmediatamente con mensaje claro; un tamaño válido debe completar la paginación.
- **Rollback:** Detener el proceso afectado; no se esperan cambios de rewrap con `LIMIT 0`.
- **Dependencias:** Ejecución del script con al menos un registro pendiente y un tamaño de lote no positivo.
- **Confianza:** Alta; el ciclo no cambia offset para cero.

### H-71 — El despliegue de Nginx toma su configuración desde el directorio de trabajo

- **Estado:** Corregido: la configuración se resuelve desde la ubicación del propio script, no desde el CWD.

- **Severidad:** Alta si el script se ejecuta como root desde un directorio no confiable.
- **Evidencia:** `scripts/phase1/deploy_nginx.sh:6` construye `CONF_SRC` desde `$(pwd)` y `:8-17` copia ese archivo a `/etc/nginx/sites-available/payroll`, crea el enlace habilitado y recarga Nginx tras validar la configuración. El script exige root (`:9-12`) pero no resuelve la raíz desde la ubicación del propio script.
- **Impacto:** Si un operador lo invoca desde un directorio de trabajo controlado por un tercero que contiene esa ruta, el archivo no confiable puede instalarse como configuración del servicio con privilegios root.
- **Causa raíz:** El origen de configuración se confía al CWD, que no está vinculado al repositorio ni validado.
- **Remediación:** Resolver la raíz con la ubicación del script (`dirname "$0"`/ruta canónica), comprobar que el archivo pertenece al checkout esperado y revisar su propietario/permisos antes de instalarlo.
- **Prueba y aceptación:** Ejecutar el script desde otro CWD y verificar que siempre utilice únicamente el archivo del repositorio esperado; fallar de forma cerrada si el origen no existe o no es confiable.
- **Rollback:** Restaurar la copia previa de la configuración de Nginx y validar/reiniciar el servicio desde la configuración confiable.
- **Dependencias:** Ejecución con privilegios root y control del directorio de trabajo.
- **Confianza:** Alta sobre la fuente relativa al CWD y la copia privilegiada; la explotación depende del contexto de ejecución.

### H-72 — Pruebas integrales usan base y correo reales sin aislamiento obligatorio

- **Estado:** Corregido en código: opt-in explícito, `TEST_DATABASE_URL` local con nombre de base de test y correo mockeado; sin opt-in las pruebas se omiten.

- **Severidad:** Alta si las variables apuntan a producción y se ejecuta la suite.
- **Evidencia:** `tests/test_historical_integrity.py:7-15` carga una configuración de base externa al entorno de pruebas y crea el engine desde `DATABASE_URL`; el test inserta registros y solo los limpia al final (`:29-30, 190-195`). `tests/test_mailing_impl.py:5-15` carga la configuración normal, construye `SessionLocal` y `EmailService` reales; desactiva FKs y confirma cambios en la base (`:24-39`), y envía un correo con el servicio configurado (`:42-49`). Ambos archivos y funciones siguen el patrón de descubrimiento `test_*.py`/`test_*`.
- **Impacto:** Ejecutar pruebas de rutina con un `.env` productivo puede mutar la base, dejar residuos si falla antes de limpiar y enviar mensajes reales a una dirección fija cuando `EMAIL_MODE=smtp`.
- **Causa raíz:** Las pruebas de integración usan recursos externos reales sin exigir una URL de test aislada ni reemplazar el proveedor de correo.
- **Remediación:** Forzar una base efímera/allowlist de host de test, envolver escrituras en fixtures transaccionales con limpieza garantizada y mockear correo; separar pruebas de integración mediante opt-in explícito.
- **Prueba y aceptación:** Con variables de producción simuladas, la suite debe abortar antes de conectarse o enviar correo; con servicios de test, debe completar sin tocar recursos externos.
- **Rollback:** Desconectar la configuración productiva de pruebas, borrar únicamente residuos identificados por IDs de prueba y atender cualquier correo que ya se haya emitido.
- **Dependencias:** Ejecución de pytest/manual, valores de `DATABASE_URL`/`EMAIL_MODE` y disponibilidad de la configuración externa referenciada.
- **Confianza:** Alta sobre las escrituras y el envío invocados por los tests; efecto externo condicionado al entorno y modo de correo.

### H-73 — El nombre de archivo subido por empleados se interpreta como HTML en el panel de empresa

- **Severidad:** Alta para administradores de la organización afectada.
- **Evidencia:** Un empleado autenticado puede subir un PDF por `api/signatures.py:326-344`; el filename original se pasa sin escapar a `DocumentService.save_document()` (`:448-460`). El servicio lo persiste como `company_documents.file_name` (`services/document_service.py:161-179`), y el endpoint que devuelve el listado para administradores lo incluye sin escapar (`api/documents.py:12-18, 42-52`). La UI lo concatena en `innerHTML` (`ui/pages/empresa-historial.js:534-545`).
- **Impacto:** Un nombre de archivo con markup puede ejecutar JavaScript persistente en el navegador de un administrador que abra el historial de documentos de su organización, con permisos de empleado como origen.
- **Causa raíz:** Se trata metadata proporcionada por el cliente como HTML en vez de texto, sin encoding contextual.
- **Remediación:** Renderizar `file_name` y `period_label` como texto (`textContent`/nodos de texto) o aplicar escape HTML contextual; no confiar en el filename saneado usado solo para el archivo temporal.
- **Prueba y aceptación:** En un entorno local, cargar un PDF de prueba con un nombre que contenga markup y confirmar que el historial lo muestra literalmente, sin crear nodos ejecutables ni alterar el DOM.
- **Rollback:** Retirar/documentar las filas con nombres no confiables y actualizar el render; la limpieza del campo no invalida documentos ni firmas.
- **Dependencias:** Cuenta de empleado autenticada, uso del endpoint de firma de documento, y que un administrador consulte el historial.
- **Confianza:** Alta sobre el flujo desde filename del empleado hasta `innerHTML`; ejecución requiere que un administrador visite el historial.
- **Estado:** Corregido en el frontend: el nombre y período se renderizan con `textContent`/nodos de texto, no `innerHTML`.

### H-74 — Los cambios de estado de documentos del hub no atribuyen la acción a un actor

- **Severidad:** Media para la trazabilidad de documentos laborales/administrativos.
- **Evidencia:** Los endpoints de archivar, restaurar y borrar requieren administrador, pero llaman a `DocumentService.update_status()` sin pasar el usuario (`api/documents.py:176-213`). El servicio solo actualiza `status` y `updated_at` (`services/document_service.py:278-297`) y emite un log con el ID y estado, sin actor ni evento de auditoría. El hash de metadata creado al guardar el documento no incluye estos cambios de estado.
- **Impacto:** No queda en el registro persistente de auditoría quién archivó, restauró u ocultó un documento ni cuándo se efectuó cada transición; ante disputa o cuenta administrativa comprometida, la organización no puede atribuir estas acciones mediante la evidencia almacenada.
- **Causa raíz:** Las mutaciones del ciclo de vida no registran actor, estado anterior/nuevo y documento en un evento de auditoría append-only.
- **Remediación:** Registrar transiciones en el mismo `safe_transaction`, con actor autenticado, tenant, documento, estados anterior/nuevo y fecha; evitar depender de logs operativos como evidencia.
- **Prueba y aceptación:** En base aislada, cada transición debe producir un evento persistente atribuible; una operación fallida no debe dejar un evento de éxito y el evento no debe ser actualizable por la ruta normal.
- **Rollback:** No eliminar eventos ya generados; si hay un problema de esquema, deshabilitar temporalmente las transiciones afectadas, no la conservación de evidencia.
- **Dependencias:** Esquema y retención del sistema de auditoría; verificación de que no exista auditoría equivalente externa a la aplicación.
- **Confianza:** Alta sobre la ausencia de actor/evento en la ruta y servicio examinados; media sobre la inexistencia de auditoría externa o de base no versionada.
- **Estado:** Corregido en el servicio: la transición bloquea y lee el estado anterior, y registra actor y estados anterior/nuevo en `audit_log` dentro de la transacción.

### H-75 — Los adjuntos de notificaciones aceptan HTML activo y se sirven desde el mismo origen

- **Severidad:** Alta para administradores que reciben adjuntos de empleados.
- **Evidencia:** Un empleado autenticado puede adjuntar un archivo de cualquier tipo y contenido; el endpoint guarda sus bytes y conserva la extensión (`api/notifications.py:18-39, 81-100`). La UI de empresa ofrece el enlace a `/api/notifications/{id}/file` en una pestaña (`ui/pages/empresa-notificaciones.js:249-259`). La ruta devuelve `FileResponse(safe_path)` sin `Content-Disposition: attachment`, tipo MIME forzado ni aislamiento de origen (`api/notifications.py:258-277`); el MIME se infiere de la extensión. La CSP configurada es solo `Report-Only` (`main.py:109-120`).
- **Impacto:** Un empleado puede enviar un HTML como adjunto y, si un administrador lo abre desde la notificación, ejecutar contenido activo bajo el origen autenticado de la aplicación.
- **Causa raíz:** Se sirve contenido arbitrario subido por usuarios directamente desde el mismo origen, con MIME inferido y sin política CSP aplicada.
- **Remediación:** No servir adjuntos activos inline; forzar descarga (`Content-Disposition: attachment`, `application/octet-stream`, `nosniff`) y preferir un origen aislado sin cookies. Aplicar una allowlist de tipos si el negocio no requiere adjuntos arbitrarios.
- **Prueba y aceptación:** En entorno aislado, subir un HTML inocuo y confirmar que al abrir el enlace se descarga como archivo y no se renderiza/ejecuta bajo el origen de la aplicación.
- **Rollback:** Si el manejo nuevo de MIME afecta adjuntos legítimos, mantenerlos como descarga forzada; no volver a servir HTML inline desde el origen autenticado.
- **Dependencias:** Empleado autenticado, notificación recibida por administrador y apertura del adjunto; el CSP actual no bloquea la ejecución por estar en modo de reporte.
- **Confianza:** Alta sobre la aceptación y ruta de servicio; el impacto requiere que el destinatario abra el adjunto.
- **Estado:** Corregido: los adjuntos se sirven como `application/octet-stream`, con descarga forzada, `nosniff` y caché privada deshabilitada.

### H-76 — Hay credenciales de base de datos codificadas en scripts versionados

- **Severidad:** Media; el impacto depende de que la credencial siga activa y de que exista una base local que la acepte.
- **Evidencia:** `scripts/get_results.py:4-5` y `scripts/list_tables.py:4-5` definen una URL PostgreSQL con usuario y contraseña literales y la usan directamente para crear un engine. No se reproduce el secreto en este informe.
- **Impacto:** Quien obtenga el código puede probar la credencial contra una instancia local o una instancia que la haya reutilizado, con los permisos del usuario de base de datos.
- **Causa raíz:** Credenciales operativas incluidas en código en vez de variables de entorno/secrets.
- **Remediación:** Retirar los valores, cargar `DATABASE_URL` del entorno sin fallback secreto, y rotar la contraseña si pudo ser válida o compartida. Verificar el historial remoto si el repositorio fue publicado.
- **Prueba y aceptación:** Los scripts deben fallar con un mensaje claro si `DATABASE_URL` no está configurada y no deben contener credenciales estáticas.
- **Rollback:** No reintroducir la contraseña en el código; usar un secret manager o entorno local protegido para ejecuciones necesarias.
- **Dependencias:** Validez actual de la credencial, permisos del usuario PostgreSQL, y distribución/publicación del repositorio.
- **Confianza:** Alta sobre la presencia y uso directo de credenciales en los archivos; no se comprobó su vigencia ni acceso a ninguna base.
- **Estado:** Corregido en los dos scripts: requieren `DATABASE_URL` del entorno y ya no incorporan credenciales estáticas. Rotar la credencial expuesta en el proveedor y revisar su historial de uso sigue siendo una acción operativa pendiente.

### H-77 — El TSA predeterminado recibe hashes de documentos mediante HTTP

- **Severidad:** Baja; afecta confidencialidad de metadatos de firma en tránsito.
- **Evidencia:** `config.py:394` define `http://timestamp.digicert.com` como URL por defecto. `services/x509_service.py:37-47` crea un `HTTPTimeStamper` con esa URL y `:315` lo usa en la firma PDF; la URL puede sobrescribirse, pero no se exige HTTPS.
- **Impacto:** Si producción no configura un TSA alternativo HTTPS, observadores de red pueden ver los hashes de documentos enviados para sellado de tiempo y asociarlos con el momento de firma. La respuesta TSA va firmada criptográficamente, por lo que este hallazgo no implica que un intermediario pueda falsificarla.
- **Causa raíz:** El endpoint de timestamp predeterminado usa HTTP y la configuración no valida el esquema del URL.
- **Remediación:** Usar un endpoint TSA HTTPS con certificado validado y rechazar URLs HTTP en producción; documentar al TSA como proveedor que recibe los hashes de documentos.
- **Prueba y aceptación:** En configuración de producción, el startup debe rechazar un `TSA_URL` HTTP y los requests TSA deben realizarse exclusivamente por TLS.
- **Rollback:** Cambiar a un TSA HTTPS compatible; no degradar a HTTP sin una excepción documentada y aprobación de riesgo.
- **Dependencias:** `TSA_URL` efectivo en producción y topología de red del proceso de firma; no se inspeccionó la configuración desplegada.
- **Confianza:** Alta sobre la configuración por defecto y el uso de `HTTPTimeStamper`; el impacto depende de que no se configure una URL HTTPS distinta.
- **Estado:** Corregido en la configuración: producción ahora rechaza `TSA_URL` no HTTPS; configurar un TSA HTTPS operativo es requisito de despliegue.

## Límites y trabajo pendiente

- La revisión inicial fue estática. Después se hizo un preflight de solo lectura en la base configurada para producción, limitado a la revisión Alembic, metadatos del esquema y conteos agregados; no se inspeccionaron filas personales ni la topología completa. La conectividad y las operaciones criptográficas con KMS no se probaron.
- No se ejecutaron pruebas funcionales con base de datos, Redis, SMTP/SMS, KMS o servicios externos.
- No se revisó línea por línea la totalidad del repositorio ni se certificaron dependencias, despliegue efectivo, backups, recuperación, controles de infraestructura o comportamiento de todos los flujos legacy.
- La revisión adicional llegó a 77 hallazgos sustentables, no a 80. No se agregaron candidatos cuya explotación dependiera de supuestos no comprobados ni se reutilizaron problemas ya documentados para alcanzar una cifra. Por estas limitaciones, los 77 hallazgos son los confirmados en las áreas examinadas, **no el total de brechas del sistema**. No se afirma que la auditoría esté completa ni que se hayan identificado 150 problemas.
- La implementación y el informe se publican en el commit que acompaña este documento; no se ejecutó ninguna migración ni se reinició o desplegó la aplicación. El push del código no equivale a un despliegue en producción.
