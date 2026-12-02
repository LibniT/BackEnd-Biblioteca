# Changelog

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones con [SemVer](https://semver.org/lang/es/).

## [Sin publicar]

## [2.4.0] - 2026-12-01

### Agregado

- `GET /api/v1/statistics/powerbi/?from=&to=`: ZIP con los 12 CSV del contrato de análisis de datos (esquema 1.1.0, en `docs/powerbi/`; su `validar_exportacion.py` da CUMPLE) para el tablero de Power BI. Van completos `Hecho_Solicitudes`, las cuatro tablas de hechos por servicio (tablets, espacios, asesorías y capacitaciones), los catálogos y el `Manifiesto`. `Motivo_Categoria` sale de la categoría del rechazo o la cancelación (plan en `docs/plan_exportacion_powerbi.md`). El contrato no da catálogo para el estado de la tablet ni el tipo de espacio: se exportan `BUENO`/`NOVEDADES`/`DANADA` y `SALA_ESTUDIO`/`SALA_REUNIONES`/`SALA_MULTIMEDIA`/`CUBICULO`/`LABORATORIO`. Solo administrador; cada descarga queda en «Exportaciones a Power BI» del admin.
- Catálogo de programas P01-P35 con sus alias, sembrado desde las hojas `Programas` y `Alias_Programas` del contrato. El admin de programas lista los programas escritos que ningún alias reconoce (salen como P35).
- Semanas de exámenes y recesos de cada periodo académico, en el admin («Eventos del calendario académico»). Salen en `Dim_CalendarioAcademico` junto a los periodos.
- `reason_category` (opcional por ahora) al rechazar o cancelar como personal: asesorías (`manage/appointments/{id}/reject/` y `cancel/`), espacios (`manage/reservations/{id}/reject/` y `cancel/`), tablets (`manage/loans/{id}/cancel/`) y capacitaciones (`requests/manage/{id}/reject/` y `cancel/`). Para rechazar: `NOT_AVAILABLE`, `NOT_ACADEMIC`, `OUTSIDE_HOURS`, `REQUIREMENTS_NOT_MET`, `OVER_CAPACITY`, `INSTITUTIONAL_BLOCK` u `OTHER`; para cancelar, también `CANCELLED_BY_USER`, y en tablets `NOT_PICKED_UP`. Se guarda en el historial (`ServiceRequestHistory.reason_category`) junto al motivo escrito, que no cambia.
- El sistema pone la categoría solo: `CANCELLED_BY_USER` cuando el usuario cancela o reprograma, `INSTITUTIONAL_BLOCK` cuando un bloqueo cancela reservas, `EXPIRED_UNAPPROVED` a la reserva que empezó sin aprobarse y `NOT_PICKED_UP` a la tablet que nadie recogió.
- `CORS_EXPOSE_HEADERS = ["Content-Disposition"]`: la web lee el nombre de los archivos descargados.

### Al desplegar

- En Render, **antes del merge**: `POWERBI_HMAC_KEY` con `python -c "import secrets; print(secrets.token_hex(32))"`. Guardar una copia fuera de Render y no cambiarla nunca sin avisar a análisis de datos: todos los `Usuario_Anonimo` cambiarían.
- En el admin: los periodos académicos (nombre `AAAA-N`, p. ej. `2026-2`) y sus semanas de exámenes y recesos. Revisar «Programas sin alias» en el admin de programas.

## [2.3.0] - 2026-11-25

### Agregado

- `GET /config/rules/` trae también `advisory_duration_minutes`, `advisory_max_group` y `attendance_qr_hours`.
- Variable `KOHA_OPAC_CHECK` (por defecto `true`). Con `false` no se comprueba desde el servidor si el OPAC responde y basta con que `KOHA_OPAC_URL` esté configurada: desde Render (fuera del país) la comprobación falla aunque el catálogo funcione.

### Al desplegar

- En Render: `KOHA_OPAC_CHECK=false`.

## [2.2.0] - 2026-11-25

### Agregado

- `GET /users/lookup/?search=`: buscar una persona (solo id, nombre, correo y tipo) para reservar a su nombre o registrar su asistencia, sin el permiso de roles. Lo usan quienes gestionan reservas, asesorías o capacitaciones, y los facilitadores.
- `space_id`, `support_resources` y `additional_requirements` en el detalle de una reserva de «Mis solicitudes»; `facilitator_id` en el detalle de una asesoría, la bandeja y la agenda.
- Firma del personal: `signature` en `GET`/`PATCH /me/`. Al registrar la entrega y la devolución se copia en `responsible_signature`, que trae el detalle del préstamo, y entra en `receipt_code`.
- `total` (tablets en operación) en `GET /tablets/availability/`.
- `GET /config/rules/`: los plazos (anticipación, cancelación y préstamo de tablets), público y de solo lectura.

### Cambiado

- `POST /token/` con la cuenta desactivada y la contraseña correcta responde 403 «Tu cuenta está desactivada…» (antes 401). Los mensajes del inicio de sesión y de la renovación del token salen en español.

### Al desplegar

- `migrate` (core 0011 y tablets 0005, solo columnas que aceptan null).

## [2.1.0] - 2026-11-23

### Agregado

- Perfil (`GET`/`PATCH /me/` y `POST /register/`): `campus` (sede: `VALLEDUPAR` o `AGUACHICA`), `faculty`, `position` (cargo, para la constancia) y `photo` (foto de perfil, en `multipart/form-data`: JPG, PNG o WEBP de hasta 5 MB; se quita con `photo` vacío en multipart o `null` en JSON).
- «Tus datos» en las cuatro solicitudes (asesoría, capacitación, reserva y tablet): `contact_phone`, `campus`, `education_level`, `faculty`, `program` y `semester`. Lo que no se envíe se toma del perfil.
- Capacitación: `notes` (novedades, hasta 500 caracteres) y máximo de participantes con el parámetro `training-max-participants` (25).
- Asesoría: `notes` (novedades).
- Reserva de espacio: `support_resources` (`LAPTOP`, `HDMI`, `NETWORK_CABLE`, `MOUSE`, `MARKERS`); `additional_requirements` son las novedades, hasta 500 caracteres.
- Tablets (#252, #310): `device_type`, `brand` y `asset_value` en el inventario; en la entrega, `format_condition` (`NEW`, `OPTIMAL`, `OTHER`; con `OTHER` las observaciones son obligatorias) y `signature` (firma en pantalla). Al registrar la devolución se guarda `receipt_code`, el SHA-256 de los datos de la constancia. El detalle del personal trae el serial, la marca, el tipo, el valor, el programa del usuario y el cargo de quien entrega y recibe.
- Producción: con `STORAGE_BUCKET` los archivos subidos van a Supabase Storage (antes se perdían en cada despliegue).
- Asistencia: registro a mano (`POST /attendance/{id}/manual/`), también de quien no tiene cuenta; cada asistente trae `user_id`, `user_type` y `method` (`QR` o `MANUAL`).
- Estadísticas: `by_campus`, `by_topic`, `by_weekday`, `response_hours` (horas hasta la primera respuesta del personal), `tablet_loans` (duración de los préstamos), `average_rating`, `attendees` y `attendees_by_service`; filtros `department` y `campus`. La exportación suma las columnas Sede, Temática, Tiempo de respuesta, Duración del préstamo y Calificación.
- Guías de la biblioteca (HU-29): `GET /portal/guides/` sin sesión y su administración en `/portal/manage/guides/`, escritas, con enlace o con PDF (hasta 10 MB).
- Fotos de Inicio (#290): `GET /portal/home-photos/` sin sesión y su administración en `/portal/manage/home-photos/` (máximo 5 publicadas, con orden); permiso nuevo `portal.manage_home_photos`.
- Permisos adicionales por persona (#256, #296): `GET`/`PUT /users/{id}/permissions/` con novedades, fotos de Inicio y parámetros; se suman a los roles y solo valen con al menos un rol. `/me/access/` y la búsqueda de usuarios traen `extra_permissions`.
- Servicios del portal: administración en `/portal/manage/services/` (crear, editar, activar o desactivar, publicar u ocultar) y `/portal/manage/service-categories/` para el formulario.
- Calificar la capacitación: `POST /trainings/requests/{id}/rate/` (1 a 5 y comentario, una vez, cuando ya terminó).
- Inventario de tablets: `?search=` por código interno o serial.
- Correo institucional: los parámetros `email-sender-name`, `email-reply-to` y `email-signature` se aplican a cada correo (nombre del remitente, dirección de respuesta y firma).
- Página `condiciones-tablets` del portal, en borrador, para el texto de las condiciones del préstamo.

### Al desplegar

- `migrate` y después `python manage.py backfill_usage --refresh` una vez, para llenar la sede, la temática, los tiempos y la calificación de los registros de uso que ya existen.
- La biblioteca escribe y publica la página `condiciones-tablets`; mientras sea borrador, `GET /portal/contents/condiciones-tablets/` responde 404.

### ⚠️ Cambia el contrato

- `POST /trainings/requests/` y `POST /spaces/reservations/` exigen `accept_terms: true`, como ya lo hacían la asesoría y la tablet.

## [2.0.1] - 2026-11-22

### Cambiado

- La API se llama «API Biblioteca UPC» (Swagger, panel de administración y documentación): se quita «CRAI».

### Corregido

- La agenda del facilitador (`GET /advisories/agenda/` y su detalle) trae `request_id`: sin él no podía pedir el QR de asistencia (`GET /attendance/{request_id}/qr/`), porque la bandeja que lo mostraba es solo de la bibliotecóloga.

## [2.0.0] - 2026-11-19

Versión mayor: cambia el contrato de la API (roles, asesorías, espacios y tablets; ver las secciones ⚠️). Guía para el frontend en [`docs/CAMBIOS_FRONTEND.md`](docs/CAMBIOS_FRONTEND.md). Al desplegar: respaldo de la base, `migrate` y `seed_library_data` (`advisories.0006` no se puede deshacer).

Correcciones del Sprint 4. Plan en [`docs/iteracion5_plan.md`](docs/iteracion5_plan.md); parte 4/4 (roles, capacitaciones, estadísticas y filtros) en [`docs/plan_correcciones_sprint4_parte4.md`](docs/plan_correcciones_sprint4_parte4.md).

### ⚠️ Cambios de contrato (respuestas de la bibliotecóloga, noviembre de 2026)

- **Asesorías como solicitud que se aprueba** (respuesta 1.1, decisión 2). Ya no hay jornadas ni franjas: se eliminan `manage/schedules/`, sus excepciones y `topics/{id}/slots/`, y las tablas de jornadas y franjas (`advisories.0004` a `0006`; las citas existentes conservan tema, modalidad, facilitador, fecha y horas). `POST /advisories/appointments/` recibe el formulario (tema, modalidad presencial o virtual, necesidad, fecha y hora deseadas, nivel de formación, facultad, programa, semestre, asignatura, `group_size` y `members`, teléfono, `accept_terms`) y queda **Pendiente**. La bibliotecóloga usa `GET /advisories/manage/appointments/` y `POST .../{id}/approve/` (fecha, horas, facilitador y enlace virtual), `.../reject/` y `.../cancel/` (no se aprueba si el facilitador ya tiene otra asesoría aprobada a esa hora: 400). Reprogramar (`.../reschedule/` con `desired_date` y `desired_time`) cancela la solicitud y crea otra Pendiente con `rescheduled_from`. Al cerrar la cita el facilitador registra `attended` y sus notas; quien la solicitó la califica después, una vez, con `POST .../{id}/rate/` (`quality_rating` de 1 a 5 y `comment` opcional; `advisories.0008` agrega `quality_comment`).
- **Plazos comunes** (tabla 2.5): `min-notice-days` = 3 para pedir espacios, asesorías y capacitaciones (reemplaza `training-min-notice-days`) y `cancel-min-hours` = 24 para que el usuario cancele los tres cuando ya están aprobados; una solicitud pendiente se puede retirar en cualquier momento (`system_config.0005`). El personal no tiene esos límites.
- **Espacios**: la capacidad ya no limita (desaparece `CAPACITY_EXCEEDED`), los estudiantes no reservan (403 `USER_TYPE_NOT_ALLOWED`) y toda reserva queda Pendiente: se elimina `requires_approval` (`spaces.0007`). Pedir con menos anticipación responde 400 `TOO_SOON`.
- **Tablets por horas** (respuesta 1.8, decisión 8): hora de inicio libre dentro del horario de la Biblioteca, `hours` 3 por defecto y 4 como máximo, hasta 7 días antes; la tablet se asigna al entregarla (`POST .../deliver/` exige `tablet` con su código interno) y se libera si no se recoge en 1 hora. `GET /tablets/availability/` devuelve horas de inicio cada 30 minutos. Se eliminan `TABLET_LOAN_SLOTS` y `ADVISORY_CANCEL_HOURS` de `config/settings.py` (`tablets.0003` siembra los parámetros).
- **Recordatorios** 3 días y 1 día antes para espacios, asesorías y capacitaciones, con una plantilla genérica (`notifications.0008`).

### Agregado (respuestas de la bibliotecóloga)

- `python manage.py seed_library_data`: horario de atención, festivos de Colombia, 5 temas de asesoría y 4 líneas de formación.
- Asistencia con QR (decisión 7): `GET /api/v1/attendance/{request_id}/qr/` da el `token` que el frontend dibuja como QR (sirve desde el inicio de la sesión y durante `attendance-qr-hours`, 4 h); `POST /api/v1/attendance/` con el `token` registra al asistente con nombre, programa y semestre; `GET /api/v1/attendance/{request_id}/` los lista. Migración `core.0007`.
- Estadísticas: exportación `format=pdf` y la serie `by_semester` (AAAA-1 ene-jun, AAAA-2 jul-dic) en el resumen y en las exportaciones.
- `staff_url` en `GET /api/v1/portal/koha-opac/` con la variable `KOHA_STAFF_URL` (ingreso de Koha para el personal).

### ⚠️ Cambios de contrato (roles)

- Tres roles del personal en vez de seis (migraciones `core.0003` a `core.0005`): `administrador` («Administración de la biblioteca»), `facilitador` (gana `trainings.manage_requests`) y `gestor_espacios` (antes «Personal de espacios»; gana `spaces.manage_spaces`). Quien tenía «Personal autorizado» pasa a Facilitador. Se borran «Personal autorizado», «Responsable de préstamos» y «Usuario»: **quien tenía «Responsable de préstamos» pierde el acceso a tablets** (los préstamos los maneja el administrador) y la comunidad queda sin rol.
- `Role.code` (identificador fijo). `roles` trae **códigos** en vez de nombres en el token JWT, `GET /api/v1/me/access/` y `GET /api/v1/users/`; `code` aparece también en `GET /api/v1/roles/` y en el rol de `GET|POST /api/v1/users/{id}/roles/`. Los fixtures referencian roles por código.
- El rol `administrador` no se asigna ni se retira desde la app (400, también a uno mismo): se nombra con el comando `set_library_admin <correo>`, que deja un solo titular.
- El facilitador de una jornada de asesoría debe tener el rol `facilitador` (400 al crear o editar la jornada).
- `fixtures/tablets_demo.json` ya no trae `prestamos.demo`: las tablets las entrega `admin.demo` (cargar con `advisories_demo.json`).

### Agregado

- `POST /api/v1/register/` (público): la comunidad crea su cuenta con el correo `@unicesar.edu.co` (solo se comprueba el dominio, sin correo de verificación), contraseña, identificación, nombres, apellidos, `user_type` y los campos del perfil; programa y semestre son obligatorios para estudiantes. Exige `accept_privacy: true`. La cuenta queda activa y sin rol; responde 201 con el perfil y luego se inicia sesión con `/token/`. Comparte el límite de 10 intentos por minuto de `/token/` (429).
- Aceptación de la política de datos (Ley 1581 de 2012): `GET /api/v1/me/` trae `privacy_accepted_at`, `privacy_version` y `privacy_acceptance_required`; `POST /api/v1/me/privacy-acceptance/` registra la aceptación de la versión vigente. La versión es el parámetro general `privacy-policy-version` (sembrado con «Acuerdo 019 de 2020»): al cambiarla, todos deben aceptar de nuevo. Migraciones `core.0006` y `system_config.0004`.
- `GET /api/v1/users/?role=<code>`: usuarios con ese rol (p. ej. `?role=facilitador` para el formulario de jornadas).
- Servicio **Capacitaciones** (categoría `capacitaciones`, `access_url=/capacitaciones`) en el fixture `portal_services`. En una base ya cargada, repetir `loaddata portal_services` sobrescribe los textos de los servicios editados desde el admin: ahí es mejor crear Capacitaciones a mano.
- HU-26 · `GET /api/v1/statistics/summary/` trae `unique_users`, `by_department` y los cruces `by_service_month` y `by_service_department` (`{servicio: {labels, values}}`, con las etiquetas de `by_service`). La exportación XLSX suma la sección «Por dependencia».
- HU-23 · `GET /api/v1/tablets/manage/loans/`: `status` acepta varios valores separados por coma (`PENDING,APPROVED`; 400 si alguno no existe), `search` busca por radicado (`TB-12`, el `id` del préstamo), código de tablet, correo, nombres o identificación, y `has_incident=true|false` filtra por novedades.

- Paginación para la web y el móvil: todas las listas paginadas aceptan `?page_size=` (por defecto 20, máximo 100). Ver la convención en el README.
- `search` en `GET /api/v1/notifications/templates/` (nombre, asunto, cuerpo y nombre del evento o del servicio) y en `GET /api/v1/advisories/manage/topics/` (nombre, descripción y nombre del facilitador de sus jornadas), para que el buscador de esas pantallas pagine en el servidor.
- HU-20 · `GET /api/v1/spaces/blocks/`: bloqueos vigentes, paginados, filtrables por `space`, `date_from` y `date_to` (aparece todo bloqueo con algún día en el rango). Mismo permiso que crear bloqueos (`spaces.manage_reservations`).
- HU-20 · `POST /api/v1/spaces/blocks/{id}/cancel/` con `reason` obligatorio: quita el bloqueo sin borrarlo (queda con `cancelled_at`, `cancel_reason` y `cancelled_by` para la auditoría) y sus franjas vuelven a estar disponibles. Las reservas que canceló al crearse no se restauran. 400 si ya estaba cancelado o ya terminó. Migración `spaces.0004`.
- HU-16 · Tipo (`kind`: `STUDY_ROOM`, `MEETING_ROOM`, `MULTIMEDIA_ROOM`, `CUBICLE`, `LABORATORY`) y ubicación (`location`: `LIBRARY_FLOOR_1`, `LIBRARY_FLOOR_2`) del espacio, opcionales, con `kind_display` y `location_display`. Se editan en `/api/v1/spaces/manage/` y los ve el público en `/api/v1/spaces/`. Migración `spaces.0005`; `spaces.0006` copia los valores que el portal guardaba en el parámetro `space-catalog` (acepta códigos o nombres en español), que ya se puede borrar.
- HU-07 · `PATCH /api/v1/users/{id}/` con `{"is_active": false|true}` (permiso `core.manage_roles`): desactiva o reactiva una cuenta. La cuenta desactivada no puede iniciar sesión ni renovar su token, y su token actual deja de servir; conserva solicitudes y roles. Nadie puede desactivarse a sí mismo y un superusuario solo se cambia en el admin de Django (400).
- HU-19 · `changed_by_name` (nombre completo) en el historial de `GET /api/v1/spaces/manage/reservations/{id}/`, junto al correo de `changed_by`.
- HU-27 · Comando `retry_failed_notifications`: reintenta una vez por ejecución los correos fallidos de las últimas 24 horas. Corre en el servicio `jobs` de Docker cada 15 minutos; en el servidor, programarlo igual (ver README).
- HU-27 · La campana (`GET /api/v1/notifications/me/`) trae `status`, `status_display` y `sent_at` del correo, y `request_type` para enlazar cada aviso a su servicio.

### Cambiado

- HU-27 · Un evento sin plantilla de correo activa ya no se pierde: el usuario recibe un aviso genérico en la campana (asunto = nombre del evento, cuerpo con la solicitud y su estado) con el estado nuevo `NOT_SENT` («Sin correo»), y no se envía correo. Migración `notifications.0007` (solo `choices`).
- HU-28 · El tiempo mínimo para cancelar o reprogramar una asesoría se lee del parámetro general `cancel-min-hours` (sembrado con 2 por `system_config.0003`), que el administrador edita en `/api/v1/config/parameters/`. Sin el parámetro se usa `ADVISORY_CANCEL_HOURS`. El correo de la cita muestra el mismo valor.
- HU-04 · Publicación programada: un contenido publicado con `published_at` futuro no aparece en el portal (listado, detalle ni guía de autoarchivo) hasta esa fecha. Sin fecha o con fecha pasada, se ve como antes.
- `PATCH /api/v1/me/`: el teléfono debe ser un celular de 10 dígitos que empiece por 3 (se aceptan espacios, guiones y el prefijo +57) y se guarda solo con los 10 dígitos. Antes se aceptaba cualquier combinación de dígitos, espacios, `+`, `-` y paréntesis. Un teléfono vacío sigue borrándolo, y un teléfono viejo que no cumpla solo se valida cuando el usuario lo vuelve a enviar.

### Corregido

- Orden con desempate por `pk` en usuarios, mis asesorías, mis capacitaciones y periodos académicos: con nombres o fechas repetidas, un registro ya no puede repetirse o saltarse al cambiar de página.

## [1.1.0] - 2026-11-01

Auditoría del backend: lo que el frontend necesitaba para dejar los datos de demostración, cierre automático de solicitudes pasadas y mantenimiento. Detalle, decisiones y cambios para el frontend en [`docs/auditoria_backend_2026_11.md`](docs/auditoria_backend_2026_11.md).

### Agregado

- `POST /api/v1/spaces/reservations/{request_id}/cancel/`: el solicitante cancela su reserva de espacio (pendiente o aprobada, antes de la hora de inicio).
- `POST /api/v1/tablets/loans/{id}/cancel/` (solicitante, antes de la franja) y `POST /api/v1/tablets/manage/loans/{id}/cancel/` (personal de préstamos, con motivo): cancelar un préstamo reservado.
- `GET /api/v1/trainings/requests/manage/responsibles/`: responsables elegibles para una capacitación, sin exponer el listado de usuarios.
- Campana: `GET /api/v1/notifications/me/`, `POST /api/v1/notifications/me/{id}/read/` y `POST /api/v1/notifications/me/read-all/`. Migración `notifications.0006` (columna `read_at`).
- `GET /api/v1/me/activity/`: cambios de estado de las solicitudes del usuario.
- Límite de 10 intentos por minuto en `/api/v1/token/` y `/api/v1/token/refresh/` (429).
- Servicio `jobs` en `docker-compose.yml`: en local corre `check_overdue_loans`, `send_reminders` y `close_past_requests` cada 15 minutos mientras los contenedores están arriba.
- Comando `close_past_requests` (cada hora), que cierra lo que ya pasó: la reserva de espacio aprobada que terminó → Finalizada; la reserva pendiente al llegar su hora de inicio → Cancelada (con correo); el préstamo de tablet que no se recogió en su franja → Cancelado (con correo); la asesoría sin resultado al terminar → Finalizada, con «asistió» vacío para que el facilitador aún pueda registrarla.

### Cambiado

- Estadísticas: un `to` posterior a hoy se recorta a hoy (un servicio que aún no ocurre no es un uso) y un `from` futuro responde 400. Sin `from`, se usan los 12 meses calendario hasta `to`, el mes en curso incluido (antes: 365 días hacia atrás, 13 meses incompletos).
- El personal ya no puede cancelar una reserva de espacio que ya terminó (400).
- Mantenimiento: abrir una solicitud, cambiar su estado y anotar un cambio pasan por `apps/core/services.py` (`open_request`, `change_status`, `note_change`), que dejan el historial y actualizan el registro estadístico. Se eliminaron las copias de espacios, tablets y asesorías. La vista de reservas reutiliza el mismo manejo de errores que la bandeja del personal. No cambia ninguna respuesta de la API.

### Corregido

- Swagger documenta `access` y `refresh` como respuesta de `/api/v1/token/`, y los GET públicos de `/api/v1/config/` ya no piden token.
- En desarrollo se sirven los archivos subidos (`/media/`): las fotos de los espacios ya no responden 404.

## [1.0.0] - 2026-11-01

Primera versión entregable del backend del Sistema de Gestión de Servicios de la Biblioteca (Universidad Popular del Cesar). API REST bajo `/api/v1/`, documentada en `/api/docs/` y en [`docs/schema.yml`](docs/schema.yml) (160 operaciones).

### Historias de usuario por módulo

| Módulo | HU | Qué ofrece | Iteración |
|---|---|---|---|
| portal | HU-01 | Servicios del portal agrupados por categoría | 1 |
| portal | HU-02 | Acceso al catálogo Koha (OPAC) con aviso si no responde | 1 |
| portal | HU-03 | Recursos académicos externos | 2 |
| portal | HU-04 | Avisos, noticias y páginas informativas: publicar, ocultar y ordenar | 1 |
| portal | HU-11 | Guía de autoarchivo y estado del Repositorio Institucional | 4 |
| core | HU-05 | **Parcial**: login con correo y contraseña (JWT). Falta el inicio de sesión con la cuenta institucional | 2 |
| core | HU-06 | Ver y actualizar mi perfil | 1 |
| core | HU-07 | Roles y permisos: asignar, retirar y consultar | 1 |
| core | HU-08 | «Mis solicitudes»: estado e historial de las solicitudes de todos los servicios | 4 |
| trainings | HU-09 | Líneas de formación: crear, editar, activar y desactivar | 4 |
| trainings | HU-10 | Solicitar una capacitación en día hábil | 1 y 4 |
| trainings | HU-12 | Gestión de solicitudes de capacitación: aprobar, rechazar, proponer fecha, asignar y cerrar | 4 |
| advisories | HU-13 | Temas, jornadas y excepciones de asesoría | 3 |
| advisories | HU-14 | Agendar, cancelar y reprogramar una asesoría | 3 |
| advisories | HU-15 | Agenda del facilitador y resultado de la cita | 3 |
| spaces | HU-16 | Catálogo de espacios | 2 |
| spaces | HU-17 | Disponibilidad de un espacio por semana o mes | 2 |
| spaces | HU-18 | Reservar un espacio con control de aforo y cruces | 3 |
| spaces | HU-19 | Bandeja del personal para reservas | 3 |
| spaces | HU-20 | Bloqueos institucionales con aviso de reservas afectadas | 3 |
| tablets | HU-21 | Inventario de tablets | 3 |
| tablets | HU-22 | Solicitar una tablet por franja | 3 |
| tablets | HU-23 | Entrega y devolución de la tablet | 3 |
| tablets | HU-24 | Novedades y préstamos vencidos | 3 |
| statistics | HU-25 | Registro estadístico automático de cada servicio | 4 |
| statistics | HU-26 | Indicadores con filtros y exportación a Excel y CSV | 4 |
| notifications | HU-27 | Correos automáticos con reintentos y recordatorios | 2 |
| system_config | HU-28 | Parámetros, festivos, horario de atención y periodos | 2 |

### Agregado en la Iteración 4

- `GET /api/v1/me/requests/` y `GET /api/v1/me/requests/{id}/` (HU-08).
- `/api/v1/trainings/lines/` y `/api/v1/trainings/lines/manage/` (HU-09). El nombre de la línea es único sin importar mayúsculas.
- `/api/v1/trainings/requests/manage/` con las acciones `approve`, `reject`, `propose-date`, `assign`, `close` y `cancel`; `accept-date`, `decline-date` y `cancel` para el solicitante (HU-12).
- `/api/v1/portal/self-archive/` y `/api/v1/portal/self-archive/repository-status/` (HU-11).
- `/api/v1/statistics/summary/` y `/api/v1/statistics/export/?format=xlsx|csv` (HU-26).
- Registro estadístico al crear y al cambiar de estado cualquier solicitud, y el comando `backfill_usage` para las solicitudes anteriores (HU-25).
- Permisos nuevos: `trainings.manage_lines`, `trainings.manage_requests` y `statistics.view_reports`.
- Evento de correo «Solicitud finalizada» y plantillas de capacitación.
- `config/settings_production.py`, `Dockerfile.prod` y `docker/start-prod.sh` (HTTPS, WhiteNoise y Gunicorn).
- CI: validación del esquema OpenAPI, cobertura mínima del 80 % en `core`, `trainings` y `statistics`, y `check --deploy` con la configuración de producción.

### Corregido

- Las pruebas de reservas de espacios ya no fallan los fines de semana.
- HU-18: dos reservas simultáneas ya no pueden quedarse con el mismo horario (el espacio se bloquea al reservar), y la reserva de un espacio que no requiere aprobación queda aprobada de una vez.
- Seguridad: Pillow 13 (vulnerabilidades al leer imágenes) y djangorestframework-simplejwt 5.5.1 (una cuenta desactivada ya no puede renovar sus tokens). `pip-audit` no reporta vulnerabilidades.

### Pendiente

- Observaciones menores abiertas en [`docs/informe_errores_release_1_0.md`](docs/informe_errores_release_1_0.md) (rol «Usuario»).
- HU-05: inicio de sesión con la cuenta institucional (depende del proveedor que defina la Universidad).
- Texto de la guía de autoarchivo y URL del Repositorio Institucional: los define la Biblioteca (quedaron marcados `[PENDIENTE]`).
