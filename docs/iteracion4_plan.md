# Plan de la Iteración 4 · Release 1.0

Backend de la Biblioteca de la Universidad Popular del Cesar. Alcance: HU-08, HU-09, HU-10, HU-11, HU-12, HU-25, HU-26 y la preparación del Release 1.0 (25 SP).

Este plan adapta el prompt de la iteración al código real de `develop` (commit `112d200`, 1 de noviembre de 2026). Donde el prompt y el código no coinciden, manda el código: el prompt suponía nombres y una estructura que no existen. Las decisiones de la sección 2 quedaron confirmadas el 1 de noviembre de 2026.

## 1. Cómo está hecho el repositorio (lo que el prompt suponía distinto)

| El prompt dice | El código real | Consecuencia para el plan |
|---|---|---|
| Cada app tiene `api/` | Cada app tiene `views.py`, `serializers.py` y `urls.py`; lectura en `selectors.py` y escritura en `services.py` | Se sigue la estructura existente |
| `core.User` es `AbstractUser` | `AbstractBaseUser` + `ActiveModel`, login por `email`, campos `program`, `department`, `semester` (max 10), `user_type` | El perfil para estadísticas sale de esos campos |
| Cada módulo tiene sus estados y su historial (`Reservation`, `ReservationEvent`, `TrainingRequestEvent`) | **El estado vive solo en `core.ServiceRequest`** (`RequestStatus`: PENDING, APPROVED, REJECTED, CANCELLED, RESCHEDULE_PROPOSED, IN_PROGRESS, OVERDUE, COMPLETED, con etiquetas en español) y el historial en `core.ServiceRequestHistory` (estado anterior, nuevo, actor y motivo). Cada módulo cuelga su detalle 1:1: `SpaceReservation`, `TrainingRequest`, `AdvisoryAppointment`, `TabletLoan` | No se crean estados por modelo ni tablas de eventos por módulo. HU-08 y HU-25 se apoyan en `ServiceRequest` |
| Hay que migrar los estados de `TrainingRequest` | `TrainingRequest` no tiene estado y ya tiene `responsible`, `proposed_date`/`proposed_time`, `proposal_accepted`, `held_at`, `actual_participants`, `result` | HU-12 casi no necesita migración |
| `UsageRecord` nuevo con `content_type` + `object_id` | Ya existe `statistics.StatisticalRecord` (usuario, `service_request`, `service`, `request_type`, `user_type`, `program`, `department`, `semester`, `purpose`, `start_datetime`, `end_datetime`, `modality`, `final_status`, `NOT_INFORMED`), vacío: nadie lo llena | Se completa `StatisticalRecord`, no se crea otro modelo |
| `notify(event, user, context)` con `EmailTemplate` y `EmailLog` | `notify(event, user, context=None, service_request=None)`; modelos `NotificationTemplate` y `Notification`. Eventos genéricos en `EventType` (REQUEST_CREATED, REQUEST_APPROVED, REQUEST_REJECTED, REQUEST_MODIFIED, REQUEST_CANCELLED, RESCHEDULE_PROPOSED, REMINDER…) con plantilla específica por `request_type`. **`notify()` ya envía en `on_commit`** y nunca lanza excepciones | No se inventan eventos `training_request_*`: se usan los genéricos con plantillas de tipo TRAINING. Solo falta un evento de cierre (`REQUEST_COMPLETED`). `notify()` se llama dentro de la transacción, sin envolverla otra vez |
| Grupos de Django ("Personal de formación") | RBAC propio: `Role`, `Permission`, `RolePermission`, `UserRole`, `HasPermissionCode` con `required_permission`. Roles sembrados: Administrador, Personal autorizado, Facilitador, Responsable de préstamos, Usuario | Los permisos nuevos se siembran con migración de datos y se asignan a roles, no a grupos |
| Festivos con la librería `holidays` | `system_config` ya tiene `Holiday`, `AttentionSchedule`, `GeneralParameter` y `business_days.py` (`is_business_day`, `next_business_day`, `is_within_attention_hours`, `int_parameter`) | No se agrega `holidays` |
| `core` en `/api/v1/core/` | `core` está montado en la raíz: `/api/v1/me/`, `/api/v1/me/access/` | HU-08 queda en `/api/v1/me/requests/` |
| `config/settings/production.py` | Un solo `config/settings.py` con django-environ | Ver paso 10 |
| HU-09 y HU-10 "posiblemente incompletas" | HU-10 está completa (CA1-CA3, con anticipación mínima y horario de atención). HU-09 no tiene API: las líneas solo se gestionan en el admin y no hay `GET` público | Paso 4 se reduce a HU-09 y a llenar estadísticas de HU-10 |
| HU-11 necesita un modelo nuevo | `portal.Content` (slug único, tipo PAGE, estado PUBLISHED) ya dice en su docstring que cubre la guía de autoarchivo (RF-11); `portal.services.is_url_available()` es el chequeo de Koha (HEAD → GET, timeout 3 s, sin caché) | Se reutilizan los dos |
| `gh pr create` | `gh` no está instalado en este equipo | Instalar GitHub CLI y hacer `gh auth login` antes del paso 1, o abrir los PR desde la web |
| Herramientas de calidad en el paso 10 | `pytest-cov`, `pytest-randomly`, `pip-audit` y `bandit` no están instalados, pero la verificación de cada PR pide `--cov` desde el paso 1 | Se adelantan a un paso 0 de herramientas |

Otros datos útiles: `TIME_ZONE = "America/Bogota"`, paginación `PageNumberPagination` de 20, el esquema OpenAPI actual se genera sin advertencias, y hay tres copias del mismo ayudante de cambio de estado (`advisories/services.py::_set_status`, `tablets/services.py::_set_status`, `spaces/services.py::_change_status`).

## 2. Decisiones de diseño

1. **Estados (confirmado):** se mantienen los de `RequestStatus`. Equivalencias con el prompt: `date_proposed` = `RESCHEDULE_PROPOSED`, `closed` = `COMPLETED` ("Finalizada"). Si el equipo prefiere la palabra "Cerrada", se cambia solo la etiqueta.
2. **HU-08 muestra el estado real (confirmado):** el CA1 nombra cuatro estados, pero hay ocho. Propuesta: mostrar la etiqueta real (por ejemplo "En curso", "Vencida", "Finalizada") en lugar de reducirlos a cinco, porque reducir esconde información útil al usuario.
3. **Cambios de estado en un solo lugar:** se crea `core/services.py::change_status(service_request, actor, new_status, reason, *, close=False)` con la misma lógica de los tres ayudantes actuales. Capacitaciones lo usa desde el principio. Los otros módulos **no** se migran en esta iteración (el prompt prohíbe tocar otros módulos); queda anotado como deuda.
4. **HU-11 vive en `portal` (confirmado):** el contenido y el chequeo de Koha están en `portal`, así que la ruta propuesta es `/api/v1/portal/self-archive/` en lugar de `/api/v1/trainings/self-archive/`.
5. **Producción:** `config/settings_production.py` importa todo de `config/settings.py` y solo agrega lo de seguridad. Así no cambia `DJANGO_SETTINGS_MODULE` en `manage.py`, pytest ni el CI.
6. **Dependencias nuevas:** `openpyxl` (exportar a Excel) y `whitenoise` (estáticos) en `requirements/base.txt`; `pytest-cov`, `pytest-randomly`, `pip-audit` y `bandit` en `requirements/dev.txt`.

## 3. Pasos (una rama y un PR por paso)

Base: `develop`. Si un paso depende de otro que no se ha integrado, la rama sale de la rama de la que depende y el PR lo dice.

### Paso 0 · `chore/quality-tools`
- Agregar `pytest-cov`, `pytest-randomly`, `pip-audit` y `bandit` a `requirements/dev.txt`; reconstruir la imagen.
- Correr una vez `pytest -p randomly` con tres semillas para saber si hay pruebas que dependen del orden **antes** de escribir código nuevo.
- Agregar `spectacular --validate --fail-on-warn` al CI.
- Plantilla `.github/pull_request_template.md` con la lista de revisión de la sección 5.

### Paso 1 · `feat/HU-25-usage-record`
- `StatisticalRecord`: `UniqueConstraint` sobre `service_request` (un registro por solicitud). El largo distinto de `semester` (10 en `User`, 20 en `StatisticalRecord`) se deja así: el perfil solo acepta un número o un periodo como "2026-1", y el registro necesita 12 caracteres para "No informado".
- `statistics/services.py`:
  - `record_usage(service_request)`: copia el perfil del solicitante en ese momento (lo que falte queda en `NOT_INFORMED`) y lee la finalidad, la modalidad y las fechas de la tabla de detalle del servicio. Espacios y tablets son presenciales. Si ya existe el registro, lo actualiza.
  - `update_usage_status(service_request)`: copia el estado actual a `final_status` y la fecha de cierre.
  - Ambas se registran solas en `transaction.on_commit` y usan `try/except` + `logger.exception`: quien las llama no tiene que envolverlas, y un fallo nunca tumba la operación principal.
- Admin de solo lectura (ya existe; revisar que no permita editar).
- Permiso `statistics.view_reports` asignado al rol Administrador (migración de datos).
- Pruebas: perfil completo, perfil incompleto, idempotencia, fallo interno sin propagar, el registro no existe si la transacción falla.

### Paso 2 · `feat/HU-12-training-states`
- `core/services.py::change_status()` (decisión 3) con sus pruebas.
- `trainings/services.py::transition(training, action, actor, **data)` con `select_for_update()` dentro de `transaction.atomic()` sobre el `ServiceRequest`:

| Acción | De | A | Exige | Quién |
|---|---|---|---|---|
| `approve` | PENDING | APPROVED | — | personal |
| `reject` | PENDING, RESCHEDULE_PROPOSED | REJECTED | `reason` (CA2) | personal |
| `propose_date` | PENDING | RESCHEDULE_PROPOSED | `proposed_date` y `proposed_time` en día y hora hábiles | personal |
| `accept_date` | RESCHEDULE_PROPOSED | APPROVED | copia la fecha propuesta a la deseada; `proposal_accepted=True` (CA4) | solo el solicitante |
| `decline_date` | RESCHEDULE_PROPOSED | PENDING | `proposal_accepted=False` | solo el solicitante |
| `assign` | PENDING, APPROVED | igual | `responsible` con el permiso de gestión | personal |
| `close` | APPROVED | COMPLETED | `responsible`, `result`, `actual_participants`; guarda `held_at` (CA3) | personal |
| `cancel` | PENDING, RESCHEDULE_PROPOSED, APPROVED | CANCELLED | `reason` | personal o solicitante |

- Cada transición deja una fila en `ServiceRequestHistory`, llama `notify()` con el evento genérico y `update_usage_status()`.
- Una transición no permitida lanza `InvalidTransition`, que la API convierte en 409 con mensaje en español.
- Permiso `trainings.manage_requests` asignado a Administrador y Personal autorizado.
- Evento `REQUEST_COMPLETED` y plantillas de tipo TRAINING para aprobada, rechazada, nueva fecha, finalizada y cancelada (migración de datos, como `notifications/0004`).
- Pruebas: cada transición válida e inválida, motivo obligatorio, solo el solicitante acepta la fecha, concurrencia real (una gana y la otra recibe 409).

### Paso 3 · `feat/HU-08-request-contract`
- `core/requests.py`: `RequestSummary` (servicio, id, título, estado, etiqueta, `created_at`, fecha programada, URL de detalle) construido desde `ServiceRequest` con `select_related` de los cuatro detalles 1:1.
- Un adaptador por módulo **solo para el título y la fecha programada** (espacio y franja, tema de asesoría, tablet, línea de formación). El estado ya es común.
- Pruebas del título y la fecha de cada tipo de solicitud, y número de consultas fijo.

### Paso 4 · `feat/HU-09-training-lines`
- `UniqueConstraint(Lower("name"))` en `TrainingLine`. Revisar antes que no haya nombres repetidos sin distinguir mayúsculas. Mensaje: "Ya existe una línea con ese nombre." (CA2).
- `GET /api/v1/trainings/lines/` público (solo activas, sin datos personales) y CRUD de gestión con un permiso nuevo `trainings.manage_lines` para Administrador (CA1).
- Desactivar una línea con solicitudes PENDING, RESCHEDULE_PROPOSED o APPROVED: 409 con el número de solicitudes, salvo `confirm=true` (CA3).
- HU-10 ya cumple sus CA; aquí solo se agrega `record_usage()` al crear la solicitud.

### Paso 5 · `feat/HU-11-self-archive`
- Contenido `portal.Content` con slug `autoarchivo` y tipo PAGE, sembrado en borrador con el texto marcado `[PENDIENTE]` para que la Biblioteca lo confirme y lo publique. La URL del repositorio también queda `[PENDIENTE]`: el parámetro se siembra vacío y el endpoint responde "no disponible" mientras no se configure.
- Parámetro `repository-url` en `GeneralParameter` (sin URL fija en el código).
- `GET /api/v1/portal/self-archive/` público: guía publicada + URL del depósito (CA1, CA2). Sin guía publicada: 200 con mensaje informativo.
- `GET /api/v1/portal/self-archive/repository-status/` público: `is_url_available()` con caché de 5 minutos → `{available, url, message}` (CA3).
- Pruebas con la red simulada: responde, da timeout y da 5xx; la caché evita la segunda llamada.

### Paso 6 · `feat/HU-12-manage-requests`
- `GET /api/v1/trainings/requests/manage/?status=&line=&from=&to=&responsible=`: bandeja paginada; `from` y `to` inclusivos.
- `GET /api/v1/trainings/requests/manage/{id}/`: detalle con historial.
- `POST /api/v1/trainings/requests/manage/{id}/{approve|reject|propose-date|assign|close|cancel}/`.
- `POST /api/v1/trainings/requests/{id}/{accept-date|decline-date|cancel}/` para el solicitante; otro usuario recibe 404.
- Todas pasan por `transition()`. Pruebas: CA1-CA4, 409, 403, 404 y `django_assert_max_num_queries` en la bandeja.

### Paso 7 · `feat/HU-08-my-requests`
- `GET /api/v1/me/requests/?status=&service=`: una sola consulta sobre `ServiceRequest` del usuario, ordenada por `created_at` descendente y paginada (CA1).
- Sin solicitudes: 200 con `results: []` y `message: "Aún no tienes solicitudes."` (CA3).
- `GET /api/v1/me/requests/{id}/`: datos e historial (CA2). El `id` es el de `ServiceRequest`, así que no hace falta el servicio en la ruta. Ajena o inexistente: 404.
- Nota: hoy no existe un listado de "mis reservas de espacios"; este endpoint lo cubre.

### Paso 8 · `feat/HU-25-capture`
- Llamadas a `record_usage()` al crear y a `update_usage_status()` al cambiar de estado, desde la capa de servicios, con un commit por módulo:
  - espacios: `create_space_reservation`, `_change_status`, `cancel_reservation`;
  - asesorías: `book_appointment` y `_set_status`;
  - tablets: `request_loan`, `_set_status`, `_mark_overdue`.
- Comando `backfill_usage`: crea los registros de las solicitudes existentes; correrlo dos veces no duplica (CA3).
- Prueba de integración: solicitar capacitación → correo en `mail.outbox` → registro estadístico → aparece en Mis solicitudes; un error en `record_usage` no tumba la reserva.

### Paso 9 · `feat/HU-26-statistics`
- `statistics/selectors.py`: totales y agrupaciones por servicio, mes (`TruncMonth` en America/Bogota), tipo de usuario, programa, estado y modalidad, todo con `values()`/`annotate()`.
- `GET /api/v1/statistics/summary/` con `statistics.view_reports` y filtros `from`, `to`, `service`, `user_type`, `program`, `status`, `modality`. Series `{"labels": [...], "values": [...]}` (CA1). `from` ≤ `to`, máximo 2 años, `to` incluye todo el día. Sin datos: 200 con mensaje (CA3).
- `GET /api/v1/statistics/export/?format=xlsx|csv` (CA2): XLSX con hojas "Resumen" y "Detalle"; CSV en streaming, UTF-8 con BOM; nombre `estadisticas_<from>_<to>.<ext>`; sin correo, documento ni teléfono; apóstrofo delante de celdas que empiecen con `=`, `+`, `-` o `@`; sin datos: 404 con mensaje.
- Pruebas: CA1-CA3, totales leídos del XLSX, tildes y ñ en el CSV, 403, fórmula neutralizada, `to` inclusivo, consultas fijas.

### Paso 10 · `chore/release-1.0`
- `config/settings_production.py`: `DEBUG=False`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` y CORS desde el entorno, `SECURE_*`, HSTS, cookies seguras, `SECURE_PROXY_SSL_HEADER`, WhiteNoise. `check --deploy` sin advertencias.
- `Dockerfile` de producción (solo `requirements/base.txt`, `collectstatic`, Gunicorn) y `docker/start-prod.sh` (migrate + gunicorn).
- `.env.example` con las variables nuevas, sin valores reales.
- CI: cobertura mínima del 80 % para `apps/trainings`, `apps/statistics` y `apps/core`.
- `docs/schema.yml`, `CHANGELOG.md` (1.0.0, las HU por módulo), README (instalación, variables, despliegue, `send_reminders` y `check_overdue_loans`).
- `docs/aceptacion_release_1_0.md`: cada CA de la iteración con la prueba que lo cubre (`archivo::test`) y una columna "Resultado en staging" vacía.

## 4. Búsqueda de errores al final

Sobre la rama con todo integrado: `check --deploy` con settings de producción, `pip-audit -r requirements/base.txt`, `bandit -r apps -ll`, `pytest -p randomly` con tres semillas, y una revisión dirigida de todo el proyecto: solicitudes ajenas por id, endpoints de personal sin permiso, decisiones simultáneas, filtros de fecha que excluyen el último día, correos con transacción fallida, datos personales en endpoints públicos, N+1 y fechas sin zona horaria. Informe en `docs/informe_errores_release_1_0.md` con severidad S1/S2/S3, archivo y línea, cómo reproducirlo y la corrección. Los S1 se corrigen en ramas `fix/...` con prueba de regresión; S2 y S3 solo se reportan.

## 5. Verificación antes de cada PR

1. `ruff check .` y `ruff format --check .`
2. `python manage.py makemigrations --check --dry-run`
3. `pytest` completo y `pytest --cov=apps/<app> --cov-fail-under=80` para la app tocada
4. `python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml`
5. Revisión del propio diff con esta lista:
   - [ ] Cumple los CA y hay una prueba por cada uno
   - [ ] Permisos explícitos en endpoints de personal; `AllowAny` solo a propósito
   - [ ] Una solicitud ajena responde 404
   - [ ] Validaciones en serializer o servicio; mensajes en español
   - [ ] Estados solo por la función de transición
   - [ ] `record_usage()` en `on_commit`; decisiones con `select_for_update()`
   - [ ] Sin N+1 ni consultas dentro de bucles
   - [ ] Fechas con zona horaria; filtros inclusivos
   - [ ] Sin datos personales en endpoints públicos ni exportaciones
   - [ ] Migración clara, reversible y no destructiva
   - [ ] OpenAPI sin advertencias
   - [ ] Sin secretos, `print()` ni código comentado

No se desactivan pruebas ni reglas de ruff para que algo pase.

## 6. Reglas de trabajo

- No se hace push a `main` ni a `develop`, ni force push, ni merge: cada PR necesita la aprobación de otro integrante.
- No se despliega ni se toca Supabase; solo la base local de Docker.
- Ningún secreto en el código ni en `.env.example`.
- Commits con Conventional Commits.
- Antes de cada migración se revisa la numeración del app en las demás ramas abiertas.

## 7. Preguntas abiertas

1. Texto de la guía de autoarchivo y URL real del Repositorio Institucional: **pendientes**, los da la Biblioteca.
2. ¿Quién del equipo aprueba los PR? Hay que avisarles que vienen 11.
3. ¿Las dos correcciones de HU-18 de Abraham se integran antes de empezar?
