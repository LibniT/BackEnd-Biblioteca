# Backend · Biblioteca CRAI UPC

API REST del Sistema de Gestión de Servicios de la Biblioteca (Universidad Popular del Cesar).
Hecha con **Django 5.2 LTS + Django REST Framework** y **PostgreSQL 16**. En desarrollo la base corre en Docker; la base compartida y la de producción están en **Supabase**.

El frontend lo hace otro equipo: consume esta API y su documentación en `/api/docs/`.

---

## 1. Requisitos

- [Git](https://git-scm.com/downloads)
- [Docker Desktop](https://www.docker.com/products/docker-desktop/). En Windows necesita WSL2: Docker Desktop lo instala si se lo pides.

> **Windows: no clones el repo dentro de OneDrive.** OneDrive bloquea archivos de `.git` mientras sincroniza, y Docker lee esa carpeta muy lento. Usa una carpeta como `C:\dev\`.

## 2. Primera vez

```bash
git clone https://github.com/LibniT/BackEnd-Biblioteca.git
cd BackEnd-Biblioteca
git checkout TuNombreDeveloper          # p. ej. LibniDeveloper

cp .env.example .env                    # en PowerShell: copy .env.example .env
docker compose up --build
```

Al arrancar, el contenedor aplica las migraciones solo. Cuando termine, abre:

| Qué | URL |
|---|---|
| Documentación de la API (Swagger) | http://localhost:8000/api/docs/ |
| Documentación alternativa (ReDoc) | http://localhost:8000/api/redoc/ |
| Admin de Django | http://localhost:8000/admin/ |
| Estado del servicio | http://localhost:8000/api/v1/health/ |

Para crear tu usuario del admin y cargar los servicios iniciales del portal:

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py loaddata portal_services
```

Los textos marcados `[PENDIENTE: confirmar con la Biblioteca]` se corrigen desde el admin, sin tocar código.

## 3. Comandos del día a día

Todo se corre **dentro del contenedor** `web`, así todos usamos las mismas versiones.

```bash
docker compose up                                   # levantar (agrega -d para dejarlo en segundo plano)
docker compose down                                 # apagar (los datos se conservan)
docker compose down -v                              # apagar y BORRAR la base local

docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
docker compose exec web pytest                      # pruebas
docker compose exec web ruff check . --fix          # lint
docker compose exec web ruff format .               # formato
```

Si alguien agrega una librería a `requirements/`, reconstruye la imagen con `docker compose up --build`.

## 4. Base de datos: local vs. Supabase

| | `DATABASE_URL` en tu `.env` |
|---|---|
| **Local (por defecto)**: cada uno tiene su base en Docker y nadie le daña los datos a otro | `postgres://biblioteca:biblioteca@db:5432/biblioteca` |
| **Supabase**: base compartida, para pruebas de integración con el frontend y producción | La cadena del **Session pooler** (Supabase → Connect → Session pooler) terminada en `?sslmode=require` |

- Usa el **Session pooler** y no la conexión directa: en el plan gratis, la directa solo funciona por IPv6 y en muchas redes no conecta.
- La contraseña de Supabase **nunca** se sube al repo. Se comparte por el canal privado del equipo.
- Solo se migra Supabase desde `develop` o `main`, nunca desde una rama personal con migraciones a medias.

## 5. Correo y recordatorios (HU-27)

Los correos se envían con `notify()` usando las plantillas que el administrador edita (admin o `/api/v1/notifications/templates/`). Cada envío queda en **Notificaciones** del admin con su estado (pendiente, enviada, fallida), intentos y último error; si falla, se intenta hasta 3 veces en total.

**Configuración** (en tu `.env`; ver `.env.example`):

| Variable | Desarrollo (por defecto) | Producción |
|---|---|---|
| `EMAIL_BACKEND` | `django.core.mail.backends.console.EmailBackend`: el correo se imprime en `docker compose logs web` | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS` | no se usan | servidor SMTP, p. ej. `smtp.gmail.com`, `587`, `True` |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | vacíos | cuenta y contraseña de aplicación. **Nunca** en el repo |
| `DEFAULT_FROM_EMAIL` | `Biblioteca UPC <no-reply@localhost>` | remitente institucional |

**Recordatorios**: `python manage.py send_reminders` avisa a los usuarios de sus reservas aprobadas que empiezan en las próximas 24 horas, una sola vez por reserva. Prográmalo **cada hora** desde un único programador:

```bash
# cron del servidor (crontab -e)
0 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py send_reminders
```

Con Celery beat, crea una tarea que llame a `call_command("send_reminders")` y prográmala con `crontab(minute=0)`.

**Préstamos vencidos (HU-24)**: `python manage.py check_overdue_loans` marca como vencidos los préstamos de tablet entregados que no se devolvieron a tiempo, registra la novedad y avisa al usuario y a los responsables de préstamos, una sola vez por préstamo. Prográmalo igual, por ejemplo **cada 15 minutos**:

```bash
*/15 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py check_overdue_loans
```

**Parámetros de la Iteración 3** (en `config/settings.py`): `ADVISORY_CANCEL_HOURS` (horas antes de una asesoría hasta las que se puede cancelar o reprogramar, por defecto 2) y `TABLET_LOAN_SLOTS` (franjas diarias de préstamo de tablets, por defecto bloques de 2 horas de 08:00 a 18:00).

**Datos de demo (Iteración 3)**: después de `migrate`, carga los usuarios, temas y tablets de demo (contraseña `Demo1234!`, solo para uso local):

```bash
docker compose exec web python manage.py loaddata fixtures/advisories_demo.json fixtures/tablets_demo.json
```

| Usuario | Rol | Para mostrar |
|---|---|---|
| `admin.demo@unicesar.edu.co` | Administrador | Configurar una jornada (HU-13) |
| `facilitador.demo@unicesar.edu.co` | Facilitador | Agenda y resultado de citas (HU-15) |
| `estudiante.demo@unicesar.edu.co` | Usuario | Agendar y cancelar una asesoría (HU-14) y pedir una tablet (HU-22) |
| `prestamos.demo@unicesar.edu.co` | Responsable de préstamos | Entregar y recibir la tablet (HU-23) |

## 6. Plan B: sin Docker

Si tu equipo no puede correr Docker:

```bash
python -m venv .venv
.venv\Scripts\activate                   # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements/dev.txt
cp .env.example .env                     # y cambia DATABASE_URL a la de Supabase o a un Postgres local
python manage.py migrate
python manage.py runserver
```

Necesitas Python 3.12.

## 7. Cómo trabajamos con Git

### Ramas

| Rama | Para qué |
|---|---|
| `main` | Lo que se entrega o muestra en la demo. Solo recibe merges desde `develop` (los viernes). |
| `develop` | Integración del equipo. Solo recibe PR aprobados. |
| `LibniDeveloper`, `SamuelDeveloper`, `JorgeDeveloper`, `AbrahamDeveloper` | La rama de trabajo de cada uno. |

### Flujo de cada tarea

```bash
# 1. Antes de empezar: trae lo último de develop a tu rama
git checkout TuNombreDeveloper
git pull origin develop

# 2. Trabaja y haz commits pequeños
git add .
git commit -m "feat(portal): add services list endpoint"

# 3. Antes del PR: vuelve a traer develop, resuelve conflictos y corre las pruebas
git pull origin develop
docker compose exec web pytest
git push origin TuNombreDeveloper

# 4. En GitHub: Pull Request de TuNombreDeveloper → develop
```

- **Regla de oro:** `git pull origin develop` antes de empezar y antes de cada PR. Así tu rama nunca se aleja de la del equipo.
- Cada PR necesita **1 aprobación** de otro compañero y el **CI en verde**.
- Un PR = una historia de usuario (p. ej. `[HU-16] CRUD de espacios`). Enlázalo a la tarjeta del tablero.
- Si dos personas tocan el mismo modelo, avisen en el chat antes de crear migraciones.

### Mensajes de commit ([Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/))

```
feat(spaces): add Space model and admin
fix(portal): hide unpublished services
test(tablets): cover duplicated serial
docs: update README
chore: bump django
```

## 8. Estructura

```
config/              settings, urls raíz, wsgi/asgi
apps/
  core/              usuario personalizado, modelo base con fechas (TimeStampedModel), health check
  portal/            HU-01 a HU-04  · portal y servicios
  trainings/         HU-09 a HU-12  · capacitaciones
  advisories/        HU-13 a HU-15  · asesorías
  spaces/            HU-16 a HU-20  · espacios y reservas
  tablets/           HU-21 a HU-24  · tablets
  statistics/        HU-25, HU-26   · estadísticas
  notifications/     HU-27          · correos y recordatorios
  system_config/     HU-28          · parámetros generales
requirements/        base.txt (producción) y dev.txt (pruebas y lint)
docker/              scripts del contenedor
.github/workflows/   CI: ruff + migraciones al día + pytest
```

### Convenciones

- **Código en inglés** (modelos, campos, variables, rutas). Los textos que ve el usuario final (`verbose_name`, mensajes de error) van en español.
- Todo modelo hereda de `apps.core.models.TimeStampedModel`.
- Para referirse al usuario usa `settings.AUTH_USER_MODEL` o `get_user_model()`, nunca `django.contrib.auth.models.User`.
- Las rutas de cada módulo van en `apps/<modulo>/urls.py`. Ya están montadas bajo `/api/v1/<modulo>/`, así que **no hace falta tocar `config/urls.py`**.
- Por defecto todo endpoint exige sesión iniciada. Un endpoint público debe declarar `permission_classes = [AllowAny]`.
- Las pruebas van en `apps/<modulo>/tests/test_*.py`.

## 9. Configuración del repo en GitHub (una sola vez, la hace el dueño)

En **Settings → Branches → Add branch ruleset**, para `main` y `develop`:

- Require a pull request before merging → 1 approval
- Require status checks to pass → `test` (el job del CI)
- Block force pushes
