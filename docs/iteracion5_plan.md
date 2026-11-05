# Plan · Correcciones Sprint 4 (backend) y paginación para web y móvil

Fuente: «Correcciones Sprint 4 — Aclaraciones (Partes 1 y 2)» (Jesus Manuel Guerrero Castillo, 3 y 4 de noviembre de 2026). Base: `main` en 1.1.0. Este plan solo cubre lo que pide **cambios en el backend**; lo que el documento resuelve en el front, en el admin de Django o en el despliegue queda listado al final para no perderlo.

Los repositorios del front web y del móvil no están en este equipo, así que la parte de paginación del front se describe como contrato (sección 3), no como cambios de código.

## 1. Lo que el código tiene hoy (verificado)

| Pedido | Estado real en el código |
|---|---|
| Paginación | `PageNumberPagination` global de 20 (`config/settings.py`), **sin** `page_size` por query. Respuesta `{count, next, previous, results}`. Varias listas cortas tienen `pagination_class = None`; servicios, recursos y espacios públicos son `APIView` sin paginar |
| HU20 bloqueos | Solo existe `POST /spaces/blocks/` (`SpaceBlockCreateView`). `SpaceBlock` es `AuditModel` (sin `is_active` ni campos de cancelación). `SpaceBlockSerializer` ya existe |
| HU16 tipo y ubicación | `Space` no tiene `kind` ni `location` |
| HU27 campana | `MyNotificationSerializer` no expone `status` ni `sent_at`; `notify()` sale sin crear nada si no hay plantilla activa; `NotificationStatus` = PENDING, SENT, FAILED |
| HU28 cancelación | `advisories/services.py` usa `settings.ADVISORY_CANCEL_HOURS = 2`; `int_parameter()` ya existe en `system_config/business_days.py` |
| HU04 programación | `published_contents()` filtra solo por estado; `published_at` es nulo/opcional |
| HU07 activar usuarios | `GET /users/` es solo lectura (`UserSearchView`) |
| HU19 historial | `ReservationHistorySerializer.changed_by` devuelve el correo |
| Celular | `validate_phone` acepta cualquier combinación de dígitos, espacios, `+`, `-` y paréntesis |
| Registro | No hay registro ni solicitudes. `institutional_id` es obligatorio y único en `User` |

## 2. Preguntas que bloquean pasos (llevar a la reunión)

| # | Pregunta | Bloquea | Propuesta por defecto |
|---|---|---|---|
| P1 | ¿Cuentas con contraseña propia o solo proveedor institucional? | Paso 8 | Contraseña propia (el front ya lo hace así) |
| P2 | ¿Cómo se genera `institutional_id` en el registro? | Paso 8 | La parte del correo antes de la @ (máx. 20) |
| P3 | ¿Quitar un bloqueo lo borra o lo cancela con motivo? | Paso 2 | Cancelar con motivo (auditoría) |
| P4 | ¿Ubicación del espacio: lista fija o catálogo? | Paso 3 | Lista fija `LIBRARY_FLOOR_1`, `LIBRARY_FLOOR_2` |
| P5 | ¿Un solo `cancel-min-hours` o uno por servicio? | Paso 5 | Uno general, solo asesorías lo lee |
| P6 | ¿Entra el módulo de Actividades en este sprint? | Paso 11 | No; el front muestra «Próximamente» |
| P7 | ¿`department` sigue guardando la facultad o se crea `faculty`? | — | Seguir con `department` (sin cambios) |

## 3. Pasos (una rama y un PR por paso, en orden de prioridad)

### Paso 1 · `feat/pagination-page-size` — paginación para web y móvil

Backend:
1. Clase propia en `config/pagination.py`: `PageNumberPagination` con `page_size = 20`, `page_size_query_param = "page_size"`, `max_page_size = 100`. Apuntar `DEFAULT_PAGINATION_CLASS` a ella. El tamaño por defecto no cambia, así que nadie se rompe.
2. Búsqueda en el servidor donde el front hoy filtra en el navegador (si no, el buscador solo filtra la página cargada):
   - `GET /notifications/templates/?search=` (asunto, cuerpo, evento) y `?event_type=`.
   - `GET /advisories/manage/topics/?search=` (nombre).
   - `GET /users/` ya tiene `search`; `GET /tablets/manage/loans/` ya filtra por tablet, usuario, fecha y estado (sin `status` = «Todos»).
3. Orden estable con desempate por `pk` en las listas paginadas que no lo tengan (evita que un registro salte de página).
4. Tests: `page_size=10` devuelve 10 y `next`; `page_size=500` se recorta a 100; sin parámetro siguen 20; `unread_count` sigue en `/notifications/me/`.
5. Documentar el contrato en el README y regenerar `docs/schema.yml`.

Contrato para el front:

| Cliente | Cómo pedir | Cómo pintar |
|---|---|---|
| Web (tablas con paginación de 10) | `?page=N&page_size=10` + filtros/búsqueda como query | Total de páginas = `ceil(count / 10)`; botones con `previous`/`next` |
| Móvil (scroll infinito) | Primera carga `?page_size=20`; luego seguir la URL de `next` | Agregar `results` al final; parar cuando `next` sea `null`; al refrescar, volver a la página 1 |

Pantallas del front web que deben pasar de paginar en el navegador a paginar en el servidor: Usuarios, Solicitudes de cuenta (cuando exista el paso 8), Préstamo de tablets (las 5 pestañas), Temas de asesorías, Plantillas de correo. Listas que siguen sin paginar (son cortas y devuelven arreglo plano): servicios, recursos y espacios públicos, temas públicos, líneas de capacitación, horarios, excepciones de jornada.

### Paso 2 · `feat/HU-20-list-cancel-blocks` (bajo)
- `GET /spaces/blocks/?space=&date_from=&date_to=` con `spaces.manage_reservations`, paginado, usando `SpaceBlockSerializer`.
- Según P3: `POST /spaces/blocks/<id>/cancel/` con `reason` (agrega `is_active`/`cancelled_at`/`cancel_reason` y migración; disponibilidad y validación de reservas ignoran los cancelados) o `DELETE /spaces/blocks/<id>/`.
- Tests: listar con filtros, cancelar libera la franja en `/availability/`, permisos.

### Paso 3 · `feat/HU-16-space-kind-location` (bajo)
- `Space.kind` y `Space.location` (choices; `blank=True` para no romper los existentes) + migración.
- Incluirlos en `PublicSpaceSerializer` y en el de escritura. Opcional: exponer `requires_approval` en el formulario.
- Migración de datos que lea el parámetro `space-catalog` y llene los campos; después se puede borrar el parámetro.

### Paso 4 · `feat/HU-27-notification-status` (bajo)
- `MyNotificationSerializer`: `status`, `status_display`, `sent_at` y `request_type` (de `service_request.request_type`). Sin migración. Cuidar `select_related` para no hacer N+1.
- `NotificationStatus.NOT_SENT = "Sin correo"` y `notify()` crea la `Notification` con asunto = `EventType.label`, cuerpo genérico y `template=None` cuando no hay plantilla, sin enviar. Migración solo de `choices`.

### Paso 5 · `feat/HU-28-cancel-min-hours` (bajo)
- En `advisories/services.py` cambiar `settings.ADVISORY_CANCEL_HOURS` por `int_parameter("cancel-min-hours", settings.ADVISORY_CANCEL_HOURS)` (también en el contexto del correo y en la descripción de la vista). Sembrar el parámetro con valor 2.

### Paso 6 · `feat/HU-04-scheduled-publish` (bajo)
- `published_contents()`: `Q(published_at__isnull=True) | Q(published_at__lte=now())`. Aplica también al detalle público por slug. Test con una fecha futura.

### Paso 7 · `fix/phone-validation` (bajo)
- Regla única: quitar espacios, guiones y `+57`; debe quedar `^3\d{9}$`. Aplicarla en `PATCH /me/` y luego en el registro (paso 8). Revisar los fixtures y tests que usan otros teléfonos.

### Paso 8 · `feat/account-registration` (medio, depende de P1 y P2)
- Modelo `AccountRequest` (datos del formulario, `password` con `make_password`, `status`, `reason`, `reviewed_by`, `reviewed_at`).
- `POST /auth/register/` público con `AuthThrottleMixin`: estudiante → `User` activo con rol Usuario; docente/administrativo → solicitud pendiente.
- `GET /users/registration-requests/?user_type=&status=` (paginado), `POST .../<id>/approve/` y `.../<id>/reject/` (motivo ≥ 5) con `core.manage_roles`.
- `POST /token/` responde 403 con `detail` si el correo tiene solicitud pendiente o rechazada.
- Eventos `ACCOUNT_APPROVED` y `ACCOUNT_REJECTED` con sus plantillas.
- Validaciones: dominio `@unicesar.edu.co`, correo único entre usuarios y solicitudes pendientes, validadores de contraseña de Django, datos académicos obligatorios para estudiantes.

### Paso 9 · `feat/HU-07-user-active` (bajo)
- `PATCH /users/<id>/` solo con `is_active`, permiso `core.manage_roles`. No permitir desactivarse a sí mismo ni al último administrador.

### Paso 10 · Menores (bajo, un PR)
- `changed_by_name` en `ReservationHistorySerializer`.
- Comando `retry_failed_notifications` (FAILED de las últimas 24 h) y programarlo en el scheduler de Docker junto a `check_overdue_loans`.

### Paso 11 · Fuera de este sprint salvo decisión (alto/medio)
- Módulo de Actividades (P6), `avatar` y `terms_accepted_at` en el perfil, catálogo de facultades/programas, imagen en contenidos, `REQUEST_RECEIVED_STAFF`, listado de servicios con `target_audience`/`request_method`/`schedule`, franjas llenas en `/advisories/topics/<id>/slots/`, `/advisories/agenda/` sin petición extra por cita.

## 4. Lo que no es backend (para no perderlo)

- **Front:** HU04 tipos que definen la ubicación y `/paginas/<slug>`; ocultar Actividades en modo API; guardar el tiempo de cancelación en `/config/parameters/` con aviso; conectar `/tablets/incidents/`, `/config/calendar/check/` y `/health/`; quitar datos de ejemplo de usuarios, temas y tablets; enviar `additional_requirements` y los campos completos al modificar reservas; cambiar `listBlocks`/`removeBlock` cuando exista el paso 2.
- **Biblioteca (admin de Django):** nombre oficial del servicio de tablets, crear Capacitaciones si quieren la tarjeta, cargar las bases de datos en Recursos.
- **Despliegue:** `KOHA_OPAC_URL` oficial en el servidor.
- **Usuarios ya asignados:** quien recibió el área Espacios antes del arreglo del front debe guardarse de nuevo en Usuarios y permisos.

## 5. Verificación de cada PR

`pytest`, `ruff`, `python manage.py makemigrations --check`, regenerar `docs/schema.yml` sin advertencias y una entrada en `CHANGELOG.md`.
