# Guion de demo E2E · Módulo de espacios (HU-16 a HU-20)

Recorrido de punta a punta del módulo de espacios de la Biblioteca CRAI: un visitante
consulta el catálogo y la disponibilidad, un estudiante solicita una reserva, el
personal de espacios la gestiona desde la bandeja y finalmente bloquea un espacio. En
cada paso se indica qué responde la API y qué queda guardado (estado, historial y
notificación).

La misma secuencia está automatizada en `apps/spaces/tests/test_e2e_demo.py`, que se
ejecuta con `pytest`.

---

## 1. Precondiciones

```bash
docker compose up -d
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_spaces_demo
```

- **URL base de la API:** `http://localhost:8000/api/v1`
- **Documentación interactiva:** `http://localhost:8000/api/docs/`. Con el botón
  *Authorize* se pega el `access` del login y se puede seguir todo el guion sin `curl`.
- **Correos:** en desarrollo se imprimen en el log del servidor
  (`docker compose logs -f web`, busca las líneas `Subject:`).
- `seed_spaces_demo` solo funciona con `DEBUG=True`. Al final muestra los **ids y fechas**
  de las reservas de demo, que se calculan a partir del día en que se ejecuta (los
  próximos días hábiles). Por ejemplo:

  ```
  Reservas de demo (id · espacio · fecha · horario · estado):
    #11 · Biblioteca · 2026-10-21 · 09:00-11:00 · PENDING
    #12 · Sala de Juntas · 2026-10-21 · 14:00-16:00 · PENDING
    #13 · Biblioteca · 2026-10-22 · 10:00-12:00 · APPROVED
  ```

  En este guion, `DIA1` es la fecha de las dos reservas pendientes y `R1`, `R2` y `R3`
  son los ids en el orden de la lista. El bloqueo de demo de Hemeroteca queda en el
  tercer día hábil.

### Usuarios de demo (contraseña `Demo1234!`, solo para entornos locales)

| Actor | Correo | Rol | Puede |
|---|---|---|---|
| Visitante | — (sin sesión) | — | Ver el catálogo y la disponibilidad |
| Docente | `docente@unicesar.edu.co` | Sin rol | Solicitar reservas (los estudiantes no reservan espacios) |
| Personal de espacios | `staff@unicesar.edu.co` | Personal de espacios | Bandeja, decisiones, bloqueos (`spaces.manage_reservations`) |
| Administrador | `admin@unicesar.edu.co` | Administrador | Todo lo anterior y la administración de espacios |

### Variables para seguir el guion con `curl`

```bash
API=http://localhost:8000/api/v1
DIA1=2026-10-21          # fecha que muestra seed_spaces_demo
R1=11; R2=12; R3=13      # ids que muestra seed_spaces_demo
login() {                # login <correo> → imprime el access token (requiere jq)
  curl -s -X POST "$API/token/" -H 'Content-Type: application/json' \
    -d "{\"email\": \"$1\", \"password\": \"Demo1234!\"}" | jq -r .access
}
J='Content-Type: application/json'
```

Los ids de espacio de la demo son 1 = Biblioteca, 2 = Sala de Juntas y 3 = Hemeroteca.
Si en tu base son otros, consúltalos en el paso 1.1.

---

## 2. Escenarios

### Escenario 1 · Portal público (HU-16 / HU-17), como visitante

| Paso | Petición | Respuesta esperada | Qué verificar |
|---|---|---|---|
| 1.1 | `GET /spaces/` | 200 con `spaces` = Biblioteca, Hemeroteca y Sala de Juntas, con capacidad y horario | Solo aparecen espacios activos |
| 1.2 | `GET /spaces/1/availability/?view=week&date=$DIA1` | 200; ese día la Biblioteca tiene `09:00-11:00 reserved` | La respuesta **no** incluye correos, nombres ni propósitos (CA3) |
| 1.3 | `GET /spaces/3/availability/?view=month&date=$DIA1` | 200 con todo el mes | El día del bloqueo de demo aparece `blocked` |

```bash
curl -s "$API/spaces/" | jq '.spaces[] | {id, name, capacity}'
curl -s "$API/spaces/1/availability/?view=week&date=$DIA1" | jq ".days[] | select(.date==\"$DIA1\")"
```

### Escenario 2 · Solicitud de reserva (HU-18), como estudiante

| Paso | Petición | Respuesta esperada | Qué verificar |
|---|---|---|---|
| 2.1 | `POST /token/` | 200 con `access` y `refresh` | — |
| 2.2 | `POST /spaces/reservations/` en Sala de Juntas, `DIA1` de 09:00 a 10:00, 6 personas | **201**, `status: PENDING` | Correo "Recibimos tu solicitud #…" en el log (`REQUEST_CREATED`). Guarda el `id` como `R4` |
| 2.3 | Lo mismo en Biblioteca, `DIA1` de 10:00 a 11:00 | **409** `SCHEDULE_CONFLICT` con `alternative_slots` | Choca con `R1` (pendiente); no se crea nada |
| 2.4 | Sala de Juntas con 20 personas (capacidad 12) | **400** `CAPACITY_EXCEEDED` | No se crea nada |
| 2.5 | `GET /spaces/manage/reservations/` | **403** | El estudiante no tiene acceso a la bandeja |

```bash
EST=$(login docente@unicesar.edu.co)
curl -s -X POST "$API/spaces/reservations/" -H "$J" -H "Authorization: Bearer $EST" \
  -d "{\"space\": 2, \"date\": \"$DIA1\", \"start_time\": \"09:00\", \"end_time\": \"10:00\",
       \"purpose\": \"Ensayo de sustentación\", \"estimated_attendees\": 6}" | jq '{id, status}'
```

### Escenario 3 · Bandeja y decisiones (HU-19), como personal de espacios

| Paso | Petición | Respuesta esperada | Qué verificar |
|---|---|---|---|
| 3.1 | `POST /token/` (staff) | 200 | — |
| 3.2 | `GET /spaces/manage/reservations/` | 200, `count: 4` (3 de demo + `R4`) | Las más recientes aparecen primero |
| 3.3 | `?status=PENDING` | 200, 3 pendientes | — |
| 3.4 | `?space=2&date_from=$DIA1&date_to=$DIA1` | 200, 2 en Sala de Juntas | — |
| 3.5 | `?search=1001` (identificación del estudiante) | 200, 4 | También busca por correo, nombres y apellidos |
| 3.6 | `?status=ARCHIVADA` | **400** "Estado no válido…" | — |
| 3.7 | `POST …/R1/approve/` con `{}` | 200, `APPROVED` | Historial `PENDING → APPROVED`; correo "fue aprobada" |
| 3.8 | `POST …/R2/reject/` con `{}` | **400** "El motivo del rechazo es obligatorio." | No cambia nada |
| 3.9 | `POST …/R2/reject/` con motivo | 200, `REJECTED` | Historial con el motivo, `closed_at`; correo "fue rechazada" |
| 3.10 | `POST …/R3/cancel/` con motivo | 200, `CANCELLED` | Historial `… → CANCELLED` con el motivo; correo "fue cancelada" |
| 3.11 | `PATCH …/R4/` con `{"space": 1}` | **409** con `alternative_slots` | Se revalida: choca con `R1`, ya aprobada; `R4` no cambia |
| 3.12 | `POST /spaces/manage/reservations/` para `estudiante@…` en Hemeroteca, `DIA1` de 08:00 a 10:00 | **201** `PENDING`, `created_by: staff@…` | El solicitante es el estudiante; correo "Recibimos tu solicitud". Guarda el id como `R5` |
| 3.13 | `PATCH …/R5/` con `{"end_time": "11:00", "reason": "…"}` | 200, sigue `PENDING` | Historial "Reserva modificada: horario 08:00-10:00 → 08:00-11:00. Motivo: …"; correo "fue modificada" |

```bash
STAFF=$(login staff@unicesar.edu.co)
curl -s "$API/spaces/manage/reservations/?status=PENDING" -H "Authorization: Bearer $STAFF" \
  | jq '.count, [.results[] | {id, status, space: .space.name, date}]'
curl -s -X POST "$API/spaces/manage/reservations/$R1/approve/" -H "$J" -H "Authorization: Bearer $STAFF" -d '{}' | jq .status
curl -s -X POST "$API/spaces/manage/reservations/$R2/reject/" -H "$J" -H "Authorization: Bearer $STAFF" \
  -d '{"reason": "La sala estará en mantenimiento."}' | jq '.status, .history'
curl -s -X POST "$API/spaces/manage/reservations/$R3/cancel/" -H "$J" -H "Authorization: Bearer $STAFF" \
  -d '{"reason": "El taller se reprogramó."}' | jq .status
curl -s -X POST "$API/spaces/manage/reservations/" -H "$J" -H "Authorization: Bearer $STAFF" \
  -d "{\"requester_email\": \"docente@unicesar.edu.co\", \"space\": 3, \"date\": \"$DIA1\",
       \"start_time\": \"08:00\", \"end_time\": \"10:00\", \"purpose\": \"Consulta de prensa histórica\",
       \"estimated_attendees\": 5}" | jq '{id, status, created_by}'
```

> Al crear para un tercero, usa como solicitante a un **usuario de demo**: el reset solo
> limpia reservas cuyo solicitante es un usuario de demo.

### Escenario 4 · Bloqueo de un espacio (HU-20), como personal de espacios

| Paso | Petición | Respuesta esperada | Qué verificar |
|---|---|---|---|
| 4.1 | `POST /spaces/blocks/` en Sala de Juntas, `DIA1` de 08:00 a 12:00, con motivo y **sin** `confirm` | **409**, `confirm_required: true`, `affected_reservations: [R4]` | No se crea el bloqueo y `R4` sigue `PENDING` |
| 4.2 | Lo mismo con `"confirm": true` | **201**, `cancelled_reservations: [R4]` | `R4` pasa a `CANCELLED` con historial "Bloqueo institucional: <motivo>" y correo "fue cancelada"; el bloqueo queda con `created_by` = staff |
| 4.3 | `POST /spaces/blocks/` en Biblioteca, un día sin reservas, día completo | **201** directo, `cancelled_reservations: []` | No se envía ningún correo |
| 4.4 | `GET /spaces/2/availability/?date=$DIA1` (visitante) | 200; `08:00-12:00 blocked` | La disponibilidad pública refleja el bloqueo |

```bash
BLOQUEO="{\"space\": 2, \"start_date\": \"$DIA1\", \"end_date\": \"$DIA1\",
          \"start_time\": \"08:00\", \"end_time\": \"12:00\", \"reason\": \"Visita de acreditación\"}"
curl -s -X POST "$API/spaces/blocks/" -H "$J" -H "Authorization: Bearer $STAFF" -d "$BLOQUEO" | jq
curl -s -X POST "$API/spaces/blocks/" -H "$J" -H "Authorization: Bearer $STAFF" \
  -d "$(echo "$BLOQUEO" | jq '. + {confirm: true}')" | jq '{id, cancelled_reservations}'
```

### Escenario 5 · Verificación final

`GET /spaces/manage/reservations/<id>/` (staff) muestra el estado y el historial completo:

| Reserva | Estado final | Historial | Notificaciones |
|---|---|---|---|
| `R1` | APPROVED | PENDING → APPROVED | REQUEST_APPROVED |
| `R2` | REJECTED | PENDING → REJECTED (con motivo) | REQUEST_REJECTED |
| `R3` | CANCELLED | PENDING → APPROVED → CANCELLED (con motivo) | REQUEST_CANCELLED |
| `R4` | CANCELLED | PENDING → CANCELLED ("Bloqueo institucional: …") | REQUEST_CREATED, REQUEST_CANCELLED |
| `R5` | PENDING | PENDING → PENDING ("Reserva modificada: …") | REQUEST_CREATED, REQUEST_MODIFIED |

En total son **7 correos** en el log, todos para `docente@unicesar.edu.co`. Para
verlos en la base de datos:

```bash
docker compose exec web python manage.py shell -c "
from apps.notifications.models import Notification
for n in Notification.objects.order_by('pk'): print(n.service_request_id, n.event_type, n.status)"
```

---

## 3. Evidencias del ensayo

Ensayo ejecutado el **2026-10-20** contra el servidor local (`docker compose`, login JWT
real, datos de `seed_spaces_demo`), con `DIA1 = 2026-10-21`. Los ids de ese ensayo
fueron `R1=6`, `R2=7`, `R3=8`, `R4=9` y `R5=10`.

| Paso | Acción | Petición | Esperado | Observado | Resultado |
|---|---|---|---|---|---|
| 1.1 | Catálogo público | GET /spaces/ | 200 | 200 · 3 espacios | OK |
| 1.2 | Disponibilidad semanal Biblioteca | GET /spaces/1/availability/ | 200 | 200 · 2026-10-21: 09:00-11:00 reserved; sin correos | OK |
| 1.3 | Disponibilidad mensual Hemeroteca | GET /spaces/3/availability/ | 200 | 200 · 31 días; bloqueo demo visible | OK |
| 2.1 | Login estudiante (JWT) | POST /token/ | 200 | 200 · access recibido | OK |
| 2.2 | Solicitar reserva | POST /spaces/reservations/ | 201 | 201 · id 9 PENDING | OK |
| 2.3 | Solicitud con conflicto | POST /spaces/reservations/ | 409 | 409 · SCHEDULE_CONFLICT; 2 alternativas | OK |
| 2.4 | Capacidad excedida | POST /spaces/reservations/ | 400 | 400 · CAPACITY_EXCEEDED | OK |
| 2.5 | Docente sin rol no ve la bandeja | GET /spaces/manage/reservations/ | 403 | 403 | OK |
| 3.1 | Login personal de espacios (JWT) | POST /token/ | 200 | 200 · access recibido | OK |
| 3.2 | Bandeja completa | GET /spaces/manage/reservations/ | 200 | 200 · 4 reservas | OK |
| 3.3 | Filtro status=PENDING | GET /spaces/manage/reservations/ | 200 | 200 · 3 pendientes | OK |
| 3.4 | Filtro space + fechas | GET /spaces/manage/reservations/ | 200 | 200 · 2 en Sala de Juntas | OK |
| 3.5 | Búsqueda por solicitante | GET /spaces/manage/reservations/ | 200 | 200 · 4 del id 1001 | OK |
| 3.6 | Filtro inválido | GET /spaces/manage/reservations/ | 400 | 400 · Estado no válido. Usa: … | OK |
| 3.7 | Aprobar | POST /spaces/manage/reservations/6/approve/ | 200 | 200 · APPROVED | OK |
| 3.8 | Rechazar sin motivo | POST /spaces/manage/reservations/7/reject/ | 400 | 400 · El motivo del rechazo es obligatorio. | OK |
| 3.9 | Rechazar con motivo | POST /spaces/manage/reservations/7/reject/ | 200 | 200 · REJECTED | OK |
| 3.10 | Cancelar con motivo | POST /spaces/manage/reservations/8/cancel/ | 200 | 200 · CANCELLED | OK |
| 3.11 | Modificar con conflicto | PATCH /spaces/manage/reservations/9/ | 409 | 409 · SCHEDULE_CONFLICT; 2 alternativas | OK |
| 3.12 | Crear para un tercero | POST /spaces/manage/reservations/ | 201 | 201 · PENDING; created_by=staff@unicesar.edu.co | OK |
| 3.13 | Modificar (válido) | PATCH /spaces/manage/reservations/10/ | 200 | 200 · Reserva modificada: horario 08:00-10:00 → 08:00-11:00. Motivo… | OK |
| 4.1 | Bloqueo sin confirm (preview) | POST /spaces/blocks/ | 409 | 409 · 1 afectada(s): id [9] | OK |
| 4.2 | Bloqueo con confirm=true | POST /spaces/blocks/ | 201 | 201 · bloqueo 5; canceladas [9] | OK |
| 4.3 | Bloqueo sin afectadas | POST /spaces/blocks/ | 201 | 201 · canceladas [] | OK |
| 4.4 | Disponibilidad refleja el bloqueo | GET /spaces/2/availability/ | 200 | 200 · 08:00-12:00 blocked | OK |
| 5.1 | Detalle reserva aprobada | GET /spaces/manage/reservations/6/ | 200 | 200 · APPROVED; historial: PENDING → APPROVED | OK |
| 5.2 | Detalle reserva rechazada | GET /spaces/manage/reservations/7/ | 200 | 200 · REJECTED; historial: PENDING → REJECTED | OK |
| 5.3 | Detalle reserva cancelada | GET /spaces/manage/reservations/8/ | 200 | 200 · CANCELLED; historial: PENDING → APPROVED → CANCELLED | OK |
| 5.4 | Detalle reserva bloqueada | GET /spaces/manage/reservations/9/ | 200 | 200 · CANCELLED; historial: PENDING → CANCELLED | OK |
| 5.5 | Detalle reserva tercero | GET /spaces/manage/reservations/10/ | 200 | 200 · PENDING; historial: PENDING → PENDING | OK |

**Verificación en la base de datos y el log después del ensayo:**

- Las 7 notificaciones quedaron con estado `SENT`:
  - `R1`: REQUEST_APPROVED
  - `R2`: REQUEST_REJECTED
  - `R3`: REQUEST_CANCELLED
  - `R4`: REQUEST_CREATED y REQUEST_CANCELLED
  - `R5`: REQUEST_CREATED y REQUEST_MODIFIED
- El historial de `R4` termina con el motivo "Bloqueo institucional: Visita de acreditación".
- `R5` quedó con `created_by = staff@unicesar.edu.co`.
- El log del servidor muestra los 7 correos:
  - "Recibimos tu solicitud #9"
  - "Tu solicitud #6 fue aprobada"
  - "Tu solicitud #7 fue rechazada"
  - "Tu solicitud #8 fue cancelada"
  - "Recibimos tu solicitud #10"
  - "Tu solicitud #10 fue modificada"
  - "Tu solicitud #9 fue cancelada"

**Prueba automatizada:** `pytest apps/spaces/tests/test_e2e_demo.py` recorre los mismos
escenarios con login JWT, envía los correos al buzón de pruebas y verifica estados,
historiales y que salgan los 7 correos.

### Plantilla para la demo en vivo

| Paso | Resultado observado | ¿OK? |
|---|---|---|
| 1.1 – 1.3 Portal público | | |
| 2.2 Solicitud 201 PENDING · 2.3 conflicto 409 · 2.4 capacidad 400 · 2.5 bandeja 403 | | |
| 3.2 – 3.6 Bandeja y filtros | | |
| 3.7 Aprobar · 3.8/3.9 Rechazar · 3.10 Cancelar | | |
| 3.11 Modificar con conflicto 409 · 3.12 Crear para tercero · 3.13 Modificar | | |
| 4.1 Bloqueo 409 · 4.2 Confirmar 201 · 4.3 Sin afectadas · 4.4 Disponibilidad | | |
| 5 Historiales y 7 correos | | |

---

## 4. Cómo repetir la demo (reset)

Aprobar, rechazar, cancelar o bloquear "consume" los datos de demo, y
`seed_spaces_demo` por sí solo no los restaura porque nunca sobrescribe. Para volver al
estado inicial:

```bash
docker compose exec web python manage.py seed_spaces_demo --reset
```

**Qué borra exactamente.** Solo lo de los **usuarios de demo**: los correos de la tabla
de usuarios que **todavía tienen la contraseña `Demo1234!`**. Un usuario institucional
real (contraseña inutilizable) o una cuenta que ya existía con otra contraseña nunca
cuenta como demo. De esos usuarios borra:

1. Sus solicitudes de reserva de espacio, junto con su `SpaceReservation` y su historial
   de estados. Esto incluye las del ensayo: las que pidió el estudiante y las creadas
   para él por el personal.
2. Las notificaciones enviadas a ellos o sobre esas solicitudes.
3. Los bloqueos que crearon.

Después vuelve a sembrar: 2 reservas PENDING, 1 APPROVED y el bloqueo de Hemeroteca, con
fechas recalculadas desde hoy. Imprime cuánto borró y los nuevos ids.

**Qué no toca.** Los espacios, los horarios, los usuarios y los roles, ni ningún dato de
otros usuarios. Tampoco cambia el esquema de la base de datos.

**Limitaciones.**
- Si en tu base local hay reservas de usuarios reales y un bloqueo del ensayo las
  canceló, siguen canceladas: el reset no sabe cuál era su estado anterior. Ensaya sobre
  días y espacios sin reservas reales.
- Igual que el command normal, `--reset` se niega a correr con `DEBUG=False`.
