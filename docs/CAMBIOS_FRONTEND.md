# Cambios del backend para frontend (noviembre de 2026)

Estos cambios salen de las respuestas de la bibliotecóloga. La referencia exacta de cada endpoint (campos, tipos y códigos de respuesta) está en `docs/schema.yml` y en Swagger, en `/api/docs/`. Todas las rutas empiezan por `/api/v1/`.

Leyenda: 🔴 rompe algo que ya existe en el frontend · 🟢 nuevo · 🟡 cambia una regla, pero no el formato.

---

## 1. Registro y política de datos 🟢

### `POST register/` (sin sesión)

```json
{
  "email": "ana.perez@unicesar.edu.co",
  "password": "…",
  "institutional_id": "1065123456",
  "first_name": "Ana",
  "last_name": "Pérez",
  "user_type": "STUDENT",
  "program": "Ingeniería de Sistemas",
  "semester": "7",
  "phone": "3001234567",
  "department": "",
  "accept_privacy": true
}
```

- **Campos obligatorios:** `email`, `password`, `institutional_id`, `first_name`, `last_name`, `user_type` y `accept_privacy: true`.
- **Estudiantes (`STUDENT`):** además deben enviar `program` y `semester`.
- **`user_type`:** acepta `STUDENT`, `TEACHER` o `ADMINISTRATIVE`. Los coordinadores, directores y decanos entran como docente o administrativo.
- **Correo:** solo se acepta el dominio `@unicesar.edu.co` (400 con otro dominio). No se envía correo de verificación.
- **Respuestas:**
  - 201: la cuenta queda activa y sin rol, y después se inicia sesión con `POST token/`.
  - 400: correo o cédula repetidos, o contraseña débil.
  - 429: más de 10 intentos por minuto.

### Aceptar la política de datos

- `GET me/` trae `privacy_acceptance_required`, `privacy_accepted_at` y `privacy_version`.
- Si `privacy_acceptance_required` es `true`, mostrar la política y llamar a `POST me/privacy-acceptance/`, sin cuerpo; responde con el perfil.
- Pasa con las cuentas creadas antes del registro y cuando la administración cambia la versión de la política.

---

## 2. Asesorías: ahora son una solicitud que aprueba la bibliotecóloga 🔴

Desaparecen las jornadas y las franjas. El usuario ya no elige una franja libre: pide una fecha y una hora deseadas, y la bibliotecóloga asigna la fecha real al aprobar.

### Lo que se elimina

- `GET advisories/topics/{id}/slots/`
- Todo `advisories/manage/schedules/…` (jornadas y excepciones)
- En la respuesta de una cita, los campos `slot` y `date`. En el detalle de la agenda, `requester_program`, que ahora es `program`.
- En el cuerpo de reprogramar, el campo `slot`.

### Flujo nuevo

```
Usuario solicita ──► PENDING ──(bibliotecóloga aprueba con fecha)──► APPROVED ──(facilitador registra)──► COMPLETED
                        │                                                │
                        ├──(rechaza, con motivo)──► REJECTED             └──(cancelación)──► CANCELLED
                        └──(cancela el usuario o el personal)──► CANCELLED
```

### Usuario

**`GET advisories/topics/`** lista los temas activos.

**`POST advisories/appointments/`** crea la solicitud, que queda `PENDING`:

```json
{
  "topic": 3,
  "modality": "VIRTUAL",
  "need_description": "Revisar normas APA de mi tesis",
  "desired_date": "2026-11-24",
  "desired_time": "10:00",
  "education_level": "UNDERGRADUATE",
  "faculty": "Ingenierías",
  "program": "Ingeniería de Sistemas",
  "semester": "7",
  "subject": "Trabajo de grado",
  "group_size": 2,
  "members": ["Luis Gómez"],
  "contact_phone": "3001234567",
  "accept_terms": true
}
```

- **Campos obligatorios:** `topic`, `modality`, `need_description`, `desired_date`, `desired_time`, `group_size` y `accept_terms: true`.
- **`modality`:** solo `IN_PERSON` o `VIRTUAL`; ya no existe `HYBRID` en asesorías.
- **`education_level`:** acepta `UNDERGRADUATE`, `POSTGRADUATE` u `OTHER`.
- **`members`:** son los nombres de los **otros** integrantes, así que la lista debe tener `group_size - 1` elementos. El máximo es 5 personas en total; con más, el backend responde 400 y sugiere pedir una capacitación.
- **`program` y `semester`:** si no se envían, se toman del perfil. Son obligatorios para estudiantes.
- **Validación de la fecha (400 si no se cumple):**
  - al menos 3 días de anticipación;
  - un día hábil (no festivo);
  - dentro del horario de atención;
  - dentro de un periodo académico activo, si hay periodos configurados.

**`GET advisories/appointments/`** lista las solicitudes del usuario. Cada una trae:

- `status`, `desired_date` y `desired_time`.
- `scheduled_date`, `start_time`, `end_time`, `facilitator` y `virtual_link`, que están en `null` o vacíos hasta que se aprueba.
- `rescheduled_from`: el `id` de la solicitud anterior cuando viene de una reprogramación.
- `attended`, `quality_rating` y `quality_comment`: la asistencia que registró el facilitador y la calificación del propio usuario.

**`POST advisories/appointments/{id}/cancel/`** acepta `{ "reason": "opcional" }`.

- Una solicitud `PENDING` se puede cancelar en cualquier momento.
- Una `APPROVED` solo hasta 24 h antes; después responde 400.

**`POST advisories/appointments/{id}/reschedule/`** recibe `{ "desired_date": "…", "desired_time": "HH:MM" }`.

- Cancela la solicitud actual y crea una **nueva** `PENDING`. Responde 201 con la nueva solicitud: hay que mostrar su `id`, no el anterior.
- Tiene las mismas reglas de fecha que una solicitud nueva y el mismo plazo de 24 h que la cancelación.

**`POST advisories/appointments/{id}/rate/`**: el usuario califica la asesoría.

- **Cuerpo:** `{ "quality_rating": 4, "comment": "opcional" }`, con `quality_rating` de 1 a 5.
- **Quién y cuándo:** solo quien la solicitó, cuando está `COMPLETED` y el facilitador registró `attended: true`. Se califica **una sola vez**.
- **Respuestas:** 200 con la solicitud; 400 si no asistió, si ya calificó o si la nota está fuera de rango; 409 si todavía no está finalizada.
- **Cuándo mostrar el botón "Calificar":** si `status` es `COMPLETED`, `attended` es `true` y `quality_rating` es `null`.

### Bibliotecóloga (permiso `advisories.manage_advisories`)

| Acción | Endpoint | Cuerpo |
|---|---|---|
| Bandeja | `GET advisories/manage/appointments/` | filtros: `status`, `topic`, `from`, `to`, `search` |
| Detalle con historial | `GET advisories/manage/appointments/{id}/` | — |
| Aprobar | `POST advisories/manage/appointments/{id}/approve/` | `scheduled_date`, `start_time`; opcionales `end_time`, `facilitator` (id de usuario), `virtual_link`, `reason` |
| Rechazar | `POST …/{id}/reject/` | `reason` (obligatorio) |
| Cancelar | `POST …/{id}/cancel/` | `reason` (obligatorio; en cualquier momento) |

- La bandeja trae los datos del solicitante en `requester` (nombre, correo, tipo y teléfono).
- **Al aprobar:**
  - Sin `end_time`, la asesoría dura 60 min.
  - Sin `facilitator`, la atiende quien aprueba. Si se envía, debe ser un usuario con rol Facilitador.
  - Si es virtual, `virtual_link` es obligatorio.
  - La fecha debe ser futura, en un día hábil y dentro del horario.
  - Responde 400 si el facilitador ya tiene otra asesoría aprobada a esa hora.
- Responde 409 si la solicitud no está en un estado que permita la acción, por ejemplo al aprobar una ya rechazada.

### Facilitador (agenda)

- `GET advisories/agenda/?view=day|week&date=AAAA-MM-DD` devuelve las asesorías aprobadas que atiende el usuario. Ahora incluye `modality`, `virtual_link`, `group_size` y `request_id`, el número de la solicitud con el que el facilitador pide el QR de asistencia (`GET attendance/{request_id}/qr/`).
- `GET advisories/agenda/appointments/{id}/` devuelve el detalle, ahora con `program`, `semester`, `subject` y `members`, más la calificación del usuario (`quality_rating` y `quality_comment`), que solo se puede leer.
- `POST advisories/agenda/appointments/{id}/record/` registra el resultado:
  - **cuerpo:** `{ "attended": true, "result": "notas" }`;
  - **calificación:** el facilitador **no** califica; la da el usuario con `rate/`;
  - **cuándo:** solo después de la hora de inicio, y se puede corregir.

### Temas (sin cambios)

`advisories/manage/topics/` sigue igual.

---

## 3. Asistencia con QR (asesorías y capacitaciones) 🟢

El backend da un **token** y el frontend lo dibuja como QR, con cualquier librería de QR. El token sirve desde la hora de inicio de la sesión hasta 4 horas después.

| Quién | Endpoint | Respuesta |
|---|---|---|
| Facilitador de la asesoría, o personal que gestiona asesorías o capacitaciones | `GET attendance/{request_id}/qr/` | `{ request_id, token, valid_from, valid_until }` |
| Asistente con sesión iniciada (lo que hay al escanear) | `POST attendance/` con `{ "token": "…" }` | 201 la primera vez, 200 si ya estaba registrado |
| Mismo personal que el QR | `GET attendance/{request_id}/` | `[ { full_name, program, semester, created_at, … } ]` |

- `request_id` es el `request_id` de la asesoría o de la capacitación, no su `id`.
- **Errores del QR (`GET attendance/{request_id}/qr/`):** 404 si la sesión no está aprobada y 403 si el usuario no es el facilitador ni el personal.
- **Errores del escaneo (`POST attendance/`):** 400 si el token es inválido o si está fuera de su ventana; el frontend puede mostrar `valid_from` para explicarlo.
- **Contenido del QR:** el texto del token tal cual, o una URL del frontend que lo lleve como parámetro y haga el `POST`.

---

## 4. Espacios 🔴

- **Solo docentes y administrativos reservan.** Un estudiante recibe 403 con `error_code: "USER_TYPE_NOT_ALLOWED"`, así que conviene ocultar el botón a los usuarios con `user_type = STUDENT`.
- **La capacidad ya no limita:** desaparece `CAPACITY_EXCEEDED`. `estimated_attendees` se sigue enviando, pero solo es informativo.
- **Toda reserva queda `PENDING`:** se elimina `requires_approval` de los espacios, tanto en la lectura como al crear o editar un espacio.
- **Anticipación:** se pide con al menos 3 días. Si no, responde 400 con `error_code: "TOO_SOON"`. Esto no aplica al personal que reserva a nombre de otro.
- **Cancelación por el usuario:** una reserva pendiente se puede cancelar antes del inicio; una aprobada, solo hasta 24 h antes.
- **Códigos de error posibles al reservar:** `TOO_SOON`, `USER_TYPE_NOT_ALLOWED`, `SCHEDULE_CONFLICT`, `SPACE_INACTIVE`, `PAST_DATE` y `OUT_OF_SCHEDULE`.

---

## 5. Tablets por horas 🔴

### Pedir un préstamo

- `POST tablets/loans/` ahora acepta `hours`, además de `date`, `start_time` y `accept_terms`. Por defecto son 3 horas y el máximo es 4.
- La hora de inicio es libre, dentro del horario de la Biblioteca y hasta 7 días antes.
- **Errores al pedir:**
  - 400 si la hora ya pasó, si es más de 7 días antes, si es un día sin servicio, si queda fuera del horario o si pasa de 4 horas;
  - 409 si no hay tablets libres, con `next_slots` (las 3 siguientes horas libres).
- La respuesta trae `tablet: null`, porque la tablet concreta se asigna al entregarla. Hay que mostrar "se asigna al recogerla".

### Disponibilidad

- `GET tablets/availability/?date=AAAA-MM-DD&hours=3` devuelve `slots`, cada uno con `{ start, end, available }`.
- Hay un horario de inicio cada 30 minutos.
- Hay que enviar `hours` con la duración elegida por el usuario.

### Entrega (personal)

- `POST tablets/manage/loans/{id}/deliver/` **exige** `tablet` con el código interno de la tablet, por ejemplo `"TAB-01"`. Viene del escáner o se escribe.
- **Errores al entregar:** 400 si la tablet no existe, si no está operativa o si ya está prestada.

### Recogida

- Si no se recoge la tablet en la hora siguiente al inicio, el préstamo se cancela solo y se avisa al usuario por correo.

---

## 6. Capacitaciones 🟡

- La anticipación sigue siendo de 3 días; ahora la fija el parámetro común `min-notice-days`.
- Cancelación por el usuario:
  - pendiente o con fecha propuesta: en cualquier momento;
  - aprobada: hasta 24 h antes.

---

## 7. Estadísticas 🟢

- `GET statistics/export/?format=pdf` es nuevo; también siguen `xlsx` y `csv`. Usa los mismos filtros que las demás exportaciones.
- `GET statistics/summary/` agrega `by_semester`, con la misma forma que `by_month`. Los semestres van como `AAAA-1` (enero a junio) y `AAAA-2` (julio a diciembre).

---

## 8. Koha 🟢

`GET portal/koha-opac/` agrega `staff_url`, el enlace de Koha para el personal. Viene en `null` si no está configurado. Sirve para mostrar el botón "Koha (personal)" solo cuando trae un enlace.

---

## 9. Recordatorios (solo backend)

Los correos de recordatorio salen 3 días y 1 día antes para espacios, asesorías y capacitaciones aprobados. Frontend no tiene que hacer nada.

---

## 10. Versión 2.1.0: datos de la persona, solicitudes, constancia, asistencia, estadísticas, guías, fotos y permisos

### Perfil y registro 🟢

`GET /me/`, `PATCH /me/` y `POST /register/` tienen cuatro campos nuevos, todos opcionales:

| Campo | Valores |
|---|---|
| `campus` | `VALLEDUPAR` o `AGUACHICA` (`campus_display` trae el nombre) |
| `faculty` | texto, p. ej. «Ciencias Básicas» |
| `position` | cargo del personal, p. ej. «Auxiliar de biblioteca»; sale en la constancia |
| `photo` | solo en `PATCH /me/`, por `multipart/form-data`: JPG, PNG o WEBP de hasta 5 MB. Se quita con `photo` vacío en multipart o `"photo": null` en JSON. `GET /me/` devuelve la URL o `null` |

Web: con esto la foto de perfil deja de guardarse en `localStorage`.

### «Tus datos» en las solicitudes 🟢

Asesoría, capacitación, reserva y tablet reciben `contact_phone`, `campus`, `education_level` (`UNDERGRADUATE`, `POSTGRADUATE`, `OTHER`), `faculty`, `program` y `semester`. El formulario puede ir prellenado con el perfil: lo que no se envíe se toma del perfil, y lo que se corrija queda solo en esa solicitud. Las respuestas los devuelven. El nombre, el correo y la identificación salen de la cuenta.

### Capacitación 🔴

- `accept_terms: true` es **obligatorio**; sin él, 400.
- `notes`: novedades, opcional, hasta 500 caracteres.
- `estimated_participants`: de 1 a 25 (parámetro `training-max-participants`). Si son más, 400 con «divide el grupo en dos solicitudes».

### Reserva de espacio 🔴

- `accept_terms: true` es **obligatorio**; sin él, 400.
- `support_resources`: lista con `LAPTOP`, `HDMI`, `NETWORK_CABLE`, `MOUSE` o `MARKERS`; vacía = ninguno.
- `additional_requirements` son las novedades (hasta 500 caracteres).

### Asesoría 🟢

`notes` (novedades) y `campus`.

### Tablets: constancia 🟢

- Inventario: `device_type` (por defecto «Tablet»), `brand` y `asset_value` (pesos).
- Entrega (`POST tablets/manage/loans/{id}/deliver/`):
  - `format_condition`: `NEW`, `OPTIMAL` u `OTHER`. Con `OTHER`, `observations` es obligatorio.
  - `signature`: `{"path": "M10 20 L12 22 …", "width": 320, "height": 160, "signed_at": "2026-11-24 08:05"}`. El `path` solo admite M, L, números, espacios y puntos, hasta 60 000 caracteres. Con cualquier error, 400 `{"signature": ["La firma no es válida: vuelve a firmar."]}`. `null` = firmó en papel.
- Detalle del personal (`tablets/manage/loans/{id}/`):
  - `tablet_serial`, `tablet_brand`, `tablet_device_type`, `tablet_asset_value` y `requester_program`;
  - en `delivery` y `return_record`, `responsible_position` (el cargo);
  - en `delivery`, `format_condition` y `signature`;
  - `receipt_code`: el SHA-256 de la constancia, que se calcula al registrar la devolución. Sirve para comprobar un PDF desde el servidor.

### Asistencia: registro a mano 🟢

- `POST attendance/{request_id}/manual/` (quien atiende la sesión o la gestiona):
  - con cuenta: `{"user": "<uuid>"}`; los datos salen del perfil y, si ya escaneó, responde 200 sin duplicar;
  - sin cuenta: `{"full_name": "Pedro Ruiz", "user_type": "STUDENT", "program": "Música", "semester": "3"}`.
- Se puede desde el inicio de la sesión, también después de que vence el QR. No hay que «abrir» ni «cerrar»: el QR vale `attendance-qr-hours` (4) desde el inicio.
- Cualquiera con cuenta puede escanear (no se exige estar inscrito: hay capacitaciones grupales).
- `GET attendance/{request_id}/` trae en cada asistente `id`, `user_id` (null sin cuenta), `user_type` y `method` (`QR` o `MANUAL`).

### Estadísticas 🟢

`GET statistics/summary/` suma:

| Campo | Qué es |
|---|---|
| `by_campus`, `by_topic`, `by_weekday` | series `{labels, values}`; la temática es el tema de la asesoría o la línea de la capacitación; el día va de lunes a domingo |
| `response_hours` | horas promedio hasta la primera respuesta del personal (aprobar, rechazar o proponer fecha), por servicio |
| `tablet_loans` | `returned`, `average_hours`, `standard_hours` (3), `up_to_standard` y `under_one_hour` |
| `average_rating`, `rated` | calificación promedio (1 a 5) y cuántos servicios se calificaron |
| `attendees`, `attendees_by_service` | asistentes registrados (QR o a mano) |

Filtros nuevos: `department` (facultad) y `campus` (`Valledupar`, `Aguachica` o `No informado`). El CSV y el Excel suman las columnas Sede, Temática, Tiempo de respuesta (h), Duración del préstamo (h) y Calificación.

### Guías de la biblioteca 🟢

- Comunidad, sin sesión: `GET portal/guides/` y `GET portal/guides/{id}/` (solo publicadas).
- Administración (`portal.manage_content`): `GET`/`POST portal/manage/guides/` y `GET`/`PUT`/`PATCH`/`DELETE portal/manage/guides/{id}/`.
- Campos: `title`, `description`, `body` (escrita), `link`, `file`, `campus` e `is_published`. Necesita al menos el texto, el enlace o el PDF.
- El PDF va en `file` por `multipart/form-data` (solo PDF, hasta 10 MB); sin PDF nuevo puede ir JSON, y `file: null` lo quita. `link: null` quita el enlace.
- La respuesta trae `file: {url, name, size}` o `null`, y `updated_at` con fecha y hora para saber si la copia del celular está al día.

### Fotos de Inicio 🟢

- Comunidad, sin sesión: `GET portal/home-photos/` (las publicadas, en orden, sin paginar).
- Administración (`portal.manage_home_photos`): `GET`/`POST portal/manage/home-photos/`, `GET`/`PUT`/`PATCH`/`DELETE portal/manage/home-photos/{id}/` y `POST portal/manage/home-photos/reorder/` con `{"items": [{"id", "order"}]}`.
- La imagen va en `image` por `multipart/form-data` (JPG, PNG o WEBP, hasta 5 MB). `description` es obligatoria (la lee el lector de pantalla).
- Máximo 5 publicadas: publicar la sexta responde 400 en `is_published`.

### Permisos adicionales por persona 🟢

- `GET`/`PUT users/{id}/permissions/` (con `core.manage_roles`). El `PUT` recibe la lista completa: `{"permissions": ["portal.manage_content", "portal.manage_home_photos", "system_config.manage_parameters"]}` (novedades, fotos de Inicio y parámetros); lista vacía = ninguno.
- Solo a quien tiene al menos un rol (si no, 400), y dejan de valer si se queda sin roles.
- `GET me/access/` trae `extra_permissions` y `permissions` ya los incluye; la búsqueda `GET users/` trae `extra_permissions` en cada persona.

### Servicios del portal 🟢

Administración (`portal.manage_content`):
- `GET`/`POST portal/manage/services/` y `GET`/`PUT`/`PATCH portal/manage/services/{slug}/`. No se borran: `is_active: false` lo deja fuera de servicio (el portal lo sigue mostrando deshabilitado) e `is_published: false` lo saca del portal.
- `GET portal/manage/service-categories/` trae las categorías para el formulario.

### Calificar la capacitación 🟢

`POST trainings/requests/{id}/rate/` con `{"quality_rating": 1..5, "comment": "…"}`, igual que la asesoría: una vez y cuando ya está Finalizada (si no, 409; repetir, 400). La solicitud devuelve `quality_rating` y `quality_comment`.

### Tablets 🟢

- `GET tablets/manage/?search=` busca por código interno o serial.
- Condiciones del préstamo: la página del portal `condiciones-tablets` (`GET portal/contents/condiciones-tablets/`). Empieza en borrador y responde 404 hasta que la biblioteca la publique.

### Correo institucional 🟢

En `config/parameters/`:
- `email-sender-name`: nombre del remitente; la dirección sigue siendo la del servidor de correo.
- `email-reply-to`: dirección de respuesta. No viene creado: se crea con `POST config/parameters/` (tipo `STRING`).
- `email-signature`: firma al final de cada correo.

Se aplican a todos los correos. El logo no aplica, porque los correos son texto plano.

---

## 11. Versión 2.2.0: pedidos de la app móvil

Todo se agrega: ningún campo, ruta ni estado cambió de nombre.

### Inicio de sesión 🟢

- `POST token/` con la contraseña correcta y la cuenta desactivada: **403** con `detail` «Tu cuenta está desactivada. Comunícate con la biblioteca.». Una contraseña incorrecta sigue siendo 401, con `detail` «El correo o la contraseña no son correctos.».
- `POST token/refresh/`: con un token vencido o inválido, 401 «Tu sesión expiró o no es válida. Inicia sesión de nuevo.»; si la cuenta fue desactivada, 401 con el mensaje de cuenta desactivada.

### Buscar una persona sin el permiso de roles 🟢

`GET users/lookup/?search=` (mínimo 3 caracteres; si no, 400) busca cuentas activas por nombres, apellidos, correo o identificación y devuelve solo `id`, `full_name`, `email` y `user_type`, paginado. Lo usan quienes gestionan reservas, asesorías o capacitaciones, y los facilitadores; el resto recibe 403. Sirve para reservar a nombre de alguien (`requester_email`) y para la asistencia a mano con cuenta (`user`).

### Ids estables 🟢

- `GET me/requests/{id}/` de una reserva: `details` trae `space_id`, `support_resources` y `additional_requirements`; de una asesoría, `facilitator_id`.
- Bandeja de asesorías (`advisories/manage/appointments/`) y agenda (`advisories/agenda/`): `facilitator_id` (null si no hay facilitador). `facilitator` sigue con el nombre.

### Firma del personal 🟢

- `GET`/`PATCH me/`: `signature` con el mismo formato de la entrega, `{path, width, height, signed_at}`; `null` la quita. Una firma inválida responde 400 «La firma no es válida: vuelve a firmar.». Se envía en JSON, no en multipart.
- `GET tablets/manage/loans/{id}/`: `delivery.responsible_signature` (quien entrega) y `return_record.responsible_signature` (quien recibe). Es una copia de la firma del perfil en el momento de registrar: si la persona cambia su firma después, las constancias anteriores no cambian. null si no tenía firma. `delivery.signature` sigue siendo la del usuario.
- `receipt_code` cubre también esas firmas cuando existen.

### Tablets y plazos 🟢

- `GET tablets/availability/` trae `total`: las tablets en operación.
- `GET config/rules/`, pública y de solo lectura: `min_notice_days`, `cancel_min_hours`, `tablet_loan_hours`, `tablet_max_loan_hours`, `tablet_max_days_ahead`, `tablet_pickup_minutes`, `advisory_duration_minutes`, `advisory_max_group` y `attendance_qr_hours` (los tres últimos desde 2.3.0).

### Autoarchivo

La página `autoarchivo` ya viene con los títulos `## Procedimiento`, `## Requisitos`, `## Formatos` y `## Metadatos`. La biblioteca solo cambia el texto `[PENDIENTE]` por las viñetas y la publica.

## 12. Versión 2.4.0 (sin publicar): exportación a Power BI 🟢

Solo administrador (permiso `statistics.view_reports`). Web y móvil no arman, traducen ni resumen nada: llaman y descargan.

- `GET statistics/powerbi/?from=AAAA-MM-DD&to=AAAA-MM-DD` responde un ZIP (`application/zip`) con los 12 CSV que pide análisis de datos. Las fechas son el día en que se hizo la solicitud, hora de Bogotá, y las dos se incluyen. Sin `from`: desde la primera solicitud. Sin `to`: hasta hoy.
- El nombre del archivo viene en `Content-Disposition` (`BiblioUPC_Exportacion_<from>_<to>.zip`). Desde esta versión la web puede leer ese encabezado; vale también para `statistics/export/`.
- Errores: 400 si `from` es posterior a `to` o una fecha no es válida; 403 sin permiso; 503 con `message` si el servidor no tiene configurada la exportación.
- En móvil: guardar o compartir el ZIP con las opciones del sistema.
- El reporte `statistics/export/` (Excel, CSV, PDF) sigue igual: es el que se lee en pantalla. Ojo: ese filtra por la fecha del servicio y Power BI por la fecha de la solicitud, así que los totales del mismo rango pueden no coincidir.

### Categoría del motivo al rechazar o cancelar (personal) 🟢

Nada se rompe: el campo es **opcional** por ahora. Cuando web y móvil lo envíen, pasará a obligatorio (se avisará antes).

- En el formulario de **rechazo** y de **cancelación por el personal** de asesorías, espacios, tablets y capacitaciones, agregar una lista cerrada `reason_category` junto al motivo escrito (`reason`, que sigue igual).
- Rechazo: `NOT_AVAILABLE` (Sin disponibilidad), `NOT_ACADEMIC` (No corresponde a un proceso académico), `OUTSIDE_HOURS` (Fuera del horario de atención), `REQUIREMENTS_NOT_MET` (No cumple requisitos o condiciones de uso), `OVER_CAPACITY` (Supera la capacidad del espacio), `INSTITUTIONAL_BLOCK` (Bloqueo por actividad institucional), `OTHER` (Otro motivo).
- Cancelación por el personal: los mismos y `CANCELLED_BY_USER` (Cancelada por el usuario, si la persona pidió cancelar por teléfono o en persona). En tablets, también `NOT_PICKED_UP` (No se recogió a tiempo), para cerrar a mano un préstamo que nadie recogió.
- Un código que no está en la lista responde 400 con `reason_category`.
- **Las cancelaciones del propio usuario no cambian**: el backend pone `CANCELLED_BY_USER` solo.
- En `docs/schema.yml` son `RejectReasonCategoryEnum`, `StaffCancelReasonCategoryEnum` y `TabletCancelReasonCategoryEnum`. Los cuerpos de esas peticiones cambiaron de nombre (`AdvisoryReason` → `AdvisoryReject` / `AdvisoryStaffCancel`, `ReservationAction` → `ReservationReject` / `ReservationStaffCancel`, `CancelLoan` → `StaffCancelLoan`, `RequiredReason` → `RejectTraining` / `StaffCancelTraining`), con los mismos campos más `reason_category`: si generan tipos desde el esquema, regenérenlos.

---

## Valores que la administración puede cambiar

No conviene dejar estos valores fijos en el código del frontend. Se leen en `GET config/parameters/`, una ruta de administración.

| Parámetro | Valor | Para qué |
|---|---|---|
| `min-notice-days` | 3 | días de anticipación para espacios, asesorías y capacitaciones |
| `cancel-min-hours` | 24 | horas antes para cancelar o reprogramar lo ya aprobado |
| `advisory-duration-minutes` | 60 | duración de una asesoría aprobada sin hora de fin |
| `advisory-max-group` | 5 | personas por asesoría |
| `tablet-loan-hours` / `tablet-max-loan-hours` | 3 / 4 | duración de un préstamo de tablet |
| `tablet-max-days-ahead` | 7 | días máximos de anticipación para una tablet |
| `tablet-pickup-minutes` | 60 | tiempo para recoger la tablet |
| `attendance-qr-hours` | 4 | vigencia del QR desde el inicio de la sesión |
| `training-max-participants` | 25 | participantes por solicitud de capacitación |
| `email-sender-name`, `email-reply-to`, `email-signature` | Biblioteca UPC, —, firma | remitente, respuesta y firma de los correos |

Si el formulario muestra textos como "mínimo 3 días", lo más seguro es mostrar el mensaje de error que devuelve el backend, que siempre usa el valor vigente.
