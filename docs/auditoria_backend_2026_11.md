# Auditoría del backend y correcciones · noviembre de 2026

Fecha: 1 de noviembre de 2026. Rama: `LibniDeveloper`. Solo se usó la base local de Docker; no se tocó Supabase.

El repositorio del frontend no estaba disponible: los contratos se tomaron de `docs/schema.yml` y de los reportes del equipo de frontend.

## 1. Resultado

| | |
|---|---|
| Problemas reportados por frontend | 4 investigados: 3 eran funcionalidades que faltaban y 1 era la definición de las estadísticas |
| Hallazgos de la auditoría | 12, más 2 que seguían abiertos del informe del Release 1.0 |
| Corregidos y probados | H-01 a H-05, H-07 (incluido el cierre automático), H-08, H-11 y los puntos 5 y 6 del informe anterior |
| Corregido a medias | H-06: en desarrollo sí; producción necesita decidir dónde guardar los archivos |
| Solo documentados | H-09, H-10 y H-12 (ver sección 4) |
| Pruebas | 921 pasan (antes 845), en orden aleatorio con las semillas 101 y 202. Cobertura total del 98 % |

## 2. Hallazgos y estado

| ID | Problema | Estado | Archivos |
|---|---|---|---|
| H-01 | El usuario no podía cancelar su reserva de espacio | **Corregido y probado** | `apps/spaces/services.py` (`cancel_own_reservation`), `views.py`, `urls.py`, `tests/test_own_cancellation.py` |
| H-02 | No existía ninguna cancelación de préstamos de tablet | **Corregido y probado** | `apps/tablets/services.py` (`cancel_loan`), `views.py`, `serializers.py`, `urls.py`, `tests/test_cancellation_api.py` |
| H-03 | El personal autorizado solo podía asignarse a sí mismo como responsable: `/users/` exige `core.manage_roles` | **Corregido y probado** | `apps/trainings/selectors.py` (`eligible_responsibles`), `views.py`, `urls.py`, `tests/test_responsibles_api.py` |
| H-04 | Las estadísticas del mes en curso contaban servicios que aún no ocurren | **Corregido y probado** (decisión: un servicio futuro no es un uso) | `apps/statistics/serializers.py`, `views.py`, `tests/test_reports_api.py` |
| H-05 | La campana y las actividades usaban datos de demostración | **Corregido y probado** | `apps/notifications/models.py`, `migrations/0006_notification_read_at.py`, `serializers.py`, `views.py`, `urls.py`; `apps/core/views.py` (`MyActivityView`), `serializers.py` |
| H-06 | Las fotos de los espacios respondían 404 | **Desarrollo corregido**; producción pendiente | `config/urls.py`, README |
| H-07 | El personal podía cancelar una reserva que ya ocurrió, y las solicitudes pasadas nunca se cerraban | **Corregido y probado**. Comando `close_past_requests` (cada hora): reserva aprobada y terminada → Finalizada; reserva pendiente al llegar su hora de inicio → Cancelada, con correo; préstamo no recogido al terminar la franja → Cancelado, con correo; asesoría sin resultado al terminar → Finalizada, con «asistió» vacío para que el facilitador aún pueda registrarla | `apps/core/management/commands/close_past_requests.py`, `apps/core/services.py` (`close_each`), `apps/spaces/services.py` (`close_past_reservations`), `apps/tablets/services.py` (`close_unclaimed_loans`), `apps/advisories/services.py` (`close_unrecorded_appointments`) y sus pruebas |
| H-11 | Cinco copias del código que abre una solicitud o cambia su estado | **Corregido**: una sola versión en `apps/core/services.py` (`open_request`, `change_status`, `note_change`), que siempre deja el historial y actualiza la estadística | `apps/core/services.py`, y los `services.py` de spaces, tablets, advisories y trainings |
| H-08 | `/token/` no limitaba los intentos de login | **Corregido y probado** | `config/settings.py`, `apps/core/views.py`, `apps/core/urls.py`, `conftest.py` |
| Previo 5 | Swagger documentaba mal la respuesta de `/token/` | **Corregido** | `apps/core/views.py` |
| Previo 6 | Swagger pedía token en los GET públicos de `/config/` | **Corregido** | `apps/system_config/views.py` |

## 3. Endpoints nuevos o modificados

Todos responden 401 si no hay sesión. Los errores tienen la misma forma que el resto de la API (`{"detail": [...]}` o un mensaje por campo).

| Método y ruta | Para qué | Quién | Cuerpo | Respuesta | Errores |
|---|---|---|---|---|---|
| `POST /api/v1/spaces/reservations/{request_id}/cancel/` | Cancelar mi reserva de espacio | El solicitante | `{"reason": "opcional"}` | 200, la reserva (`SpaceReservation`) con `status: CANCELLED` | 404: ajena o inexistente. 400: no está Pendiente ni Aprobada, ya empezó o ya estaba cancelada |
| `POST /api/v1/tablets/loans/{id}/cancel/` | Cancelar mi préstamo | El solicitante | `{"reason": "opcional"}` | 200, el préstamo (`Loan`) | 404: ajeno. 400: no está reservado o la franja ya empezó |
| `POST /api/v1/tablets/manage/loans/{id}/cancel/` | Cancelar un préstamo reservado, también si nadie lo recogió | `tablets.manage_loans` | `{"reason": "obligatorio"}` | 200, `StaffLoan` | 403: sin el permiso. 400: sin motivo o no está reservado |
| `GET /api/v1/trainings/requests/manage/responsibles/` | Llenar el selector de responsable | `trainings.manage_requests` | — | 200, `[{"id", "name"}]`, sin paginar | 403 |
| `GET /api/v1/notifications/me/` | La campana | Cualquier usuario: solo ve las suyas | `?unread=true` opcional | 200, paginado, con `unread_count`; cada fila trae `id`, `event_type`, `event_label`, `subject`, `body`, `request_id`, `created_at`, `read_at` e `is_read` | — |
| `POST /api/v1/notifications/me/{id}/read/` | Marcar una como leída | Su destinatario | — | 200, la notificación | 404: ajena |
| `POST /api/v1/notifications/me/read-all/` | Marcar todas como leídas | El usuario | — | 200, `{"updated": n}` | — |
| `GET /api/v1/me/activity/` | «Mi actividad» | El usuario | — | 200, paginado: `request_id`, `service`, `service_label`, `previous_status`, `new_status`, `new_status_display`, `reason`, `changed_by` y `created_at` | — |
| `GET /api/v1/statistics/summary/` y `/export/` (modificados) | Indicadores | `statistics.view_reports` | Los mismos filtros | Un `to` futuro se recorta a hoy y la respuesta trae el `to` aplicado. Sin `from`: 12 meses calendario | 400 si `from` es futuro |
| `POST /api/v1/spaces/manage/reservations/{id}/cancel/` (modificado) | Cancelar como personal | `spaces.manage_reservations` | Sin cambios | Sin cambios | 400 nuevo si la reserva ya terminó |
| `POST /api/v1/token/` y `/token/refresh/` (modificados) | Login | Público | Sin cambios | Sin cambios | 429 nuevo después de 10 intentos por minuto desde la misma IP |

Reglas de cancelación (decisión 4): no hay ningún parámetro equivalente a `ADVISORY_CANCEL_HOURS` para espacios ni tablets, así que el solicitante puede cancelar hasta la hora de inicio. Toda cancelación cierra la solicitud, deja una fila en el historial, actualiza el registro estadístico, libera el horario o la tablet y envía la plantilla «Solicitud cancelada».

## 4. Pendientes y no corregidos

| Qué | Por qué | Qué hace falta |
|---|---|---|
| H-06 en producción: dónde guardar las fotos | Es una decisión de infraestructura | Elegir entre Supabase Storage (`django-storages`) y un volumen persistente servido por el proxy |
| Programar `close_past_requests` en el servidor | Corre fuera de la API, igual que `send_reminders` | Agregarlo al cron o a Celery beat, cada hora (ver README) |
| Actividad de todo el sistema para el personal | No hay reglas de qué puede ver cada rol | Definir permisos y alcance. «Mi actividad» sí quedó hecha |
| H-09: cualquier usuario activo puede ser facilitador | El rol Facilitador no tiene ningún permiso que se pueda comprobar | Definir un permiso, p. ej. `advisories.facilitate` |
| H-10: el estado «Nueva fecha propuesta» en espacios | Nada lo asigna; no causa daño | Nada por ahora |
| H-12: la descripción de «Personal autorizado» menciona reservas y bloqueos, pero ese permiso lo tiene «Personal de espacios» | Puede ser un texto viejo o un permiso olvidado | Confirmarlo con la Biblioteca |
| La campana solo muestra eventos con plantilla de correo activa | Usa los mismos registros que los correos | Si se desactiva una plantilla, ese evento deja de aparecer en la campana |

## 5. Cómo integrar los cambios

1. **Trabajo periódico nuevo:** programar `python manage.py close_past_requests` cada hora.
2. **Migración:** `python manage.py migrate` aplica `notifications.0006_notification_read_at`. Agrega una columna que puede quedar vacía y un índice sobre `notification(user_id, read_at)`; no modifica datos. Solo se aplica en Supabase desde `develop` o `main`, como dice el README.
3. **Variables de entorno:** ninguna nueva.
4. **Dependencias:** ninguna nueva.
5. **Frontend:**
   - Botón «Cancelar» de una reserva de espacio en «Mis solicitudes»: `POST /spaces/reservations/{id}/cancel/`, con el `id` de `/me/requests/`.
   - Botón «Cancelar» de un préstamo: `POST /tablets/loans/{id}/cancel/`, con el `id` de `/tablets/loans/`. El personal usa `/tablets/manage/loans/{id}/cancel/`.
   - Selector de responsable: dejar `/users/` y usar `/trainings/requests/manage/responsibles/`.
   - Campana: `/notifications/me/` (`unread_count` sirve para el contador) y las dos rutas de marcar como leída.
   - Actividades: `/me/activity/`.
   - Estadísticas: mostrar el `to` que devuelve la respuesta, porque puede ser anterior al pedido. Un `from` futuro ahora es 400.
   - Login: manejar el 429.
6. **Esquema:** `docs/schema.yml` está regenerado (`spectacular --fail-on-warn` sin avisos).

## 6. Pruebas ejecutadas

| Prueba | Resultado |
|---|---|
| `pytest -p randomly`, semillas 101 y 202 | 921 pasan en las dos |
| Pruebas nuevas | 73 en 9 archivos (cancelaciones, cierre automático de reservas, préstamos y asesorías, comando de cierre, responsables, campana, actividad, límite de login) y 3 casos nuevos de estadísticas (`to` futuro, `from` futuro, cambio de año) |
| `ruff check` y `ruff format --check` | Sin avisos |
| `makemigrations --check` | Sin cambios pendientes |
| `spectacular --fail-on-warn` | Sin avisos |
| `check --deploy --settings=config.settings_production` | Sin avisos |
| No ejecutadas | `pip-audit` y `bandit`, porque no hay dependencias nuevas (se corrieron hoy para el Release 1.0); pruebas contra Supabase; pruebas con el frontend real |
