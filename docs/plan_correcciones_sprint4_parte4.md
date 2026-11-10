# Plan · Correcciones Sprint 4 (parte 4/4) — lado backend

Fuente: «BiblioUPC · Correcciones Sprint 4 (parte 4/4) — Front» (9 nov 2026).
Base revisada: `LibniDeveloper` = `main` @ `ad3b76c` (sin cambios nuevos). El plan de roles
detallado sigue en [plan_roles.md](plan_roles.md); aquí se cruza con lo que pide el front.

## 1. Auditoría: qué pide el front y cómo está el backend

| # | Pedido del front | Estado en backend | Dónde |
|---|---|---|---|
| A1 | `Role.code` y exponerlo en `/roles/`, `/me/access/`, `/users/`; token con códigos | **No existe.** `Role` solo tiene `name`; token y `/me/access/` mandan nombres | `core/models.py`, `serializers.py`, `serializers_token.py`, `views.py` |
| A2 | Migración `restructure_roles`: 3 roles (`administrador`, `facilitador`, `gestor_espacios`) | **No existe.** Siguen los 6 roles viejos (Administrador, Facilitador, Personal autorizado, Personal de espacios, Responsable de préstamos, Usuario) | `core/0002` + 9 migraciones de semillas por app |
| A3 | `assign_role`/`revoke_role` → 400 para `administrador`; comando `set_library_admin <correo>` | **Incompleto.** Solo impide quitarse el propio rol, por **nombre** (`ADMIN_ROLE_NAME`). No hay comando | `core/rbac.py` |
| A4 | Facilitador de jornada debe tener el rol; `GET /users/?role=facilitador` | **No existe.** Cualquier usuario activo puede ser facilitador; `/users/` solo filtra por `search` | `advisories/serializers.py:80`, `core/views.py::UserSearchView` |
| A5 | Fixtures, `seed_spaces_demo`, tests, README, CHANGELOG con los roles nuevos | **Usan nombres viejos**: `tablets_demo.json` (`prestamos.demo`), `seed_spaces_demo`, ~20 archivos de tests | ver lista en plan_roles.md §1 |
| B1 | Servicio **Capacitaciones** en `portal_services` (`access_url=/capacitaciones`) | **Falta.** El fixture trae 4 categorías / 5 servicios, sin capacitaciones | `portal/fixtures/portal_services.json` |
| C1 | `unique_users`, `by_department`, `by_service_month`, `by_service_department` en `/statistics/summary/` | **Faltan.** Los datos sí están: `StatisticalRecord.user` y `.department` (copia histórica) | `statistics/selectors.py::summary` |
| D1 | `/users/?role=<code>` (+ conteos por rol opcional) | Falta (mismo que A4) | `core/views.py` |
| D2 | Préstamos: `status` con varios valores, `search` por radicado, `has_incident=true` | **Incompleto.** `status` acepta uno; `user` no busca por id; no hay filtro de novedades | `tablets/selectors.py::loan_search`, `serializers.py::StaffLoanQuerySerializer` |
| D3 | Temas de asesoría: `search` también en descripción y facilitador | **Incompleto.** Solo busca en `name` | `advisories/views.py::TopicManageListView` |
| D4 | Plantillas: `ordering` (opcional) | Ya funciona; opcional | — |
| E1 | `POST /auth/register/`, `/users/registration-requests/` (+approve/reject) | **No existe** (pedido desde la parte 3) | — |
| E2 | Agenda: `reschedule/` y `reject/` como personal, `?scope=all` para el admin | **No existe.** La agenda solo muestra las citas del facilitador | `advisories/views.py::AgendaView` |
| F | 24 «variables sin respaldo» (avatar, `facilitator_id` en agenda, franjas llenas con `free: 0`, `requester_id` en préstamos, `kind` en bloqueos, módulo Activity, catálogo de facultades…) | No existen; la mayoría son opcionales o presentación | ver PDF págs. 8–10 |

Lo que el front **ya resolvió solo** y no pide nada: footer/redes, texto de capacitaciones para
administrativos (el backend ya no filtra por tipo de usuario), plantillas paginadas.

## 2. Decisiones ya tomadas

El front implementó con las propuestas por defecto de `plan_roles.md`: **R1** (el facilitador solo
atiende), **R2** (ve todas las capacitaciones), **R3** (`code`), **R5** (admin por comando),
**R6** (el facilitador de la jornada debe tener el rol). No queda nada por decidir para la
prioridad alta.

## 3. Pasos (un commit cada uno)

### Prioridad alta — roles (A1–A5, D1)

1. **`Role.code`** — `SlugField` único; migración en 3 partes (nulo → llenar → obligatorio).
   `natural_key`/`get_by_natural_key` por `code`. `code` en `RoleSerializer`,
   `RoleBriefSerializer`, `UserWithRolesSerializer.roles`, `/me/access/` y el token
   (`roles` = códigos). Nuevo `User.get_role_codes()`.
2. **Migración `core.0003_restructure_roles`** (depende de todas las semillas de permisos):
   - Administrador → `administrador`, «Administración de la biblioteca» (11 permisos, igual).
   - Facilitador → `facilitador` + `trainings.manage_requests`; quien tenga «Personal autorizado»
     pasa a Facilitador.
   - Personal de espacios → `gestor_espacios`, «Gestor de espacios» + `spaces.manage_spaces`.
   - Se borran Personal autorizado, Responsable de préstamos y Usuario (primero sus `UserRole`).
   - Reversa: noop.
   - ⚠️ Quien tenga «Responsable de préstamos» pierde tablets (en la base local: `prestamos.demo`).
3. **Reglas del administrador** (`rbac.py`): `assign_role`/`revoke_role` responden 400 si
   `role.code == "administrador"`; comando `set_library_admin <correo>` (un solo titular).
4. **Facilitador**: `facilitator` en `AdvisoryScheduleSerializer` exige el rol `facilitador` (400);
   `GET /users/?role=<code>` en `UserSearchView`.
5. **Datos y docs**: `tablets_demo.json` (`prestamos.demo` → sin rol o se elimina; el admin demo
   presta), `advisories_demo.json` (natural keys por código), `seed_spaces_demo` (Gestor de
   espacios; estudiante sin rol), tests con nombres viejos → códigos, tests nuevos de la
   migración y de las reglas, README, CHANGELOG, `docs/schema.yml`.

### Prioridad alta — Capacitaciones (B1)

6. Fixture `portal_services.json`: categoría `capacitaciones` (pk 5) + servicio con
   `access_url=/capacitaciones`, `requires_authentication=true`,
   `target_audience="Estudiantes, docentes y administrativos"`. Actualizar el test del fixture.
   Para bases ya cargadas basta repetir `loaddata portal_services`.

### Prioridad media

7. **Estadísticas (C1)** en `selectors.summary`:
   `unique_users` (usuarios distintos, sin nulos), `by_department` (vía `DIMENSIONS`),
   `by_service_month` y `by_service_department` (`{servicio: {labels, values}}`, claves = etiquetas
   de `by_service`). Actualizar `SummarySerializer`. Opcional `unique_users_by_service`: se deja.
   Nota: `department` es la «dependencia» del perfil; si el estudiante no la llenó sale
   «No informado» (el front ya lo contempla).
8. **Préstamos (D2)**: `status=PENDING,APPROVED` (lista validada contra `RequestStatus`),
   `search` (radicado `TB-12`/`12`, código de tablet, correo, nombres, identificación) y
   `has_incident=true|false`. `user` se mantiene por compatibilidad.

### Prioridad baja

9. **Temas (D3)**: `search` también en `description` y en el nombre del facilitador de sus
   jornadas (`distinct()`).

### Fuera de este plan (se proponen aparte)

- **E1 Registro de cuentas** y **E2 acciones del personal en la agenda**: son funcionalidades
  nuevas con reglas propias (paso 8 del Sprint 4 / parte 3). Necesitan su propio diseño.
- **F · variables sin respaldo**: casi todas opcionales. Las baratas que valdría hacer después:
  `topic_id`/`facilitator_id`/`requester_id` en agenda y préstamos, `kind` en bloqueos,
  franjas llenas con `free: 0`.

## 4. Verificación

`pytest`, `ruff`, `makemigrations --check`, `spectacular --validate` sin advertencias, y probar la
migración de roles sobre una base con un usuario en cada rol viejo.
