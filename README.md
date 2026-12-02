# Backend · Biblioteca UPC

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

Para crear tu usuario del admin, cargar los servicios iniciales del portal (incluida Capacitaciones), los datos base de la biblioteca y nombrar al administrador de la biblioteca:

```bash
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py loaddata portal_services
docker compose exec web python manage.py seed_library_data
docker compose exec web python manage.py set_library_admin nombre.apellido@unicesar.edu.co
```

`seed_library_data` carga el horario de atención (lunes a viernes 7:00-21:00, sábado 8:00-14:00) si no hay uno, los festivos de Colombia de este año y el siguiente (`--years 2027 2028` para otros), los 5 temas de asesoría y las 4 líneas de formación que confirmó la bibliotecóloga. Correrlo otra vez no duplica nada ni cambia lo que la administración ya editó. Los eventos institucionales sin atención se cargan como festivos en `/api/v1/config/holidays/`.

Ojo: repetir `loaddata portal_services` en una base que ya lo tenía **sobrescribe** los textos de esos servicios editados desde el admin. Para sumar solo Capacitaciones a una base existente, créala desde el admin de Django (Portal › Servicios). El superusuario es solo para el admin de Django; el administrador de la biblioteca es el rol `administrador` (ver «Roles» en la sección 5), y `set_library_admin` necesita que esa cuenta ya exista (que haya iniciado sesión o se haya creado en el admin).

Los textos marcados `[PENDIENTE: confirmar con la Biblioteca]` se corrigen desde el admin, sin tocar código.

## 3. Comandos del día a día

Todo se corre **dentro del contenedor** `web`, así todos usamos las mismas versiones.

```bash
docker compose up                                   # levantar (agrega -d para dejarlo en segundo plano)
docker compose down                                 # apagar (los datos se conservan)
docker compose down -v                              # apagar y BORRAR la base local
docker compose logs -f jobs                         # ver los trabajos periódicos

docker compose exec web python manage.py makemigrations
docker compose exec web python manage.py migrate
docker compose exec web pytest                      # pruebas
docker compose exec web ruff check . --fix          # lint
docker compose exec web ruff format .               # formato
```

Si alguien agrega una librería a `requirements/`, reconstruye la imagen con `docker compose up --build`.

**Trabajos periódicos en local:** `docker compose up` también levanta el servicio `jobs`, que cada 15 minutos corre `check_overdue_loans`, `send_reminders`, `close_past_requests` y `retry_failed_notifications` (ver la sección 5). No hay que programar nada mientras el proyecto sea local; solo corren mientras los contenedores estén arriba. Para otro intervalo, agrega `JOBS_INTERVAL=<segundos>` a tu `.env`. Si tu `.env` apunta a Supabase, no lo dejes corriendo en más de un computador a la vez: usa un solo programador por base.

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

**Recordatorios**: `python manage.py send_reminders` avisa a los usuarios de sus reservas de espacio, asesorías y capacitaciones aprobadas 3 días antes y 1 día antes (decisión 4), una vez en cada momento. Prográmalo **cada hora** desde un único programador:

```bash
# cron del servidor (crontab -e)
0 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py send_reminders
```

Con Celery beat, crea una tarea que llame a `call_command("send_reminders")` y prográmala con `crontab(minute=0)`.

**Préstamos vencidos (HU-24)**: `python manage.py check_overdue_loans` marca como vencidos los préstamos de tablet entregados que no se devolvieron a tiempo, registra la novedad y avisa al usuario y a los responsables de préstamos, una sola vez por préstamo. Prográmalo igual, por ejemplo **cada 15 minutos**:

```bash
*/15 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py check_overdue_loans
```

**Cierre automático de solicitudes pasadas**: `python manage.py close_past_requests` cierra lo que ya pasó, para que el personal no tenga que hacerlo a mano:

| Solicitud | Cuándo | Queda | Correo |
|---|---|---|---|
| Reserva de espacio aprobada | al terminar | Finalizada | No |
| Reserva de espacio pendiente | al llegar su hora de inicio (ya no se puede aprobar) | Cancelada | Sí |
| Préstamo de tablet reservado y no recogido | 1 hora después del inicio (`tablet-pickup-minutes`) | Cancelado | Sí |
| Asesoría sin resultado registrado | al terminar la cita | Finalizada; «asistió» queda vacío y el facilitador aún puede registrar el resultado real | No |

El sistema queda como autor en el historial y correrlo otra vez no cambia nada. Prográmalo **cada hora**:

```bash
5 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py close_past_requests
```

**Correos fallidos**: `python manage.py retry_failed_notifications` vuelve a intentar, una vez por ejecución, los correos que quedaron fallidos en las últimas 24 horas (por ejemplo, si el servidor SMTP estuvo caído un rato). Los más antiguos no se reintentan. Prográmalo **cada 15 minutos**:

```bash
*/15 * * * * cd /ruta/al/proyecto && docker compose exec -T web python manage.py retry_failed_notifications
```

**Parámetros generales** (los edita la administración en `/api/v1/config/parameters/`; las migraciones los crean con estos valores):

| Código | Valor | Para qué |
|---|---|---|
| `min-notice-days` | 3 | días de anticipación para pedir un espacio, una asesoría o una capacitación |
| `cancel-min-hours` | 24 | hasta cuántas horas antes el usuario cancela o reprograma esos servicios |
| `advisory-duration-minutes` | 60 | duración de una asesoría aprobada sin hora de fin |
| `advisory-max-group` | 5 | personas por asesoría (más: capacitación) |
| `tablet-loan-hours` / `tablet-max-loan-hours` | 3 / 4 | duración de un préstamo de tablet |
| `tablet-max-days-ahead` | 7 | días de anticipación máximos para apartar una tablet |
| `tablet-pickup-minutes` | 60 | tiempo para recoger la tablet antes de liberarla |
| `attendance-qr-hours` | 4 | horas desde el inicio de la sesión en que sirve el QR de asistencia |
| `privacy-policy-version` | Acuerdo 019 de 2020 | versión de la política de datos; al cambiarla todos aceptan de nuevo |

**Datos de demo (Iteración 3)**: después de `migrate`, carga los usuarios, temas y tablets de demo (contraseña `Demo1234!`, solo para uso local):

```bash
docker compose exec web python manage.py loaddata fixtures/advisories_demo.json fixtures/tablets_demo.json
```

| Usuario | Rol | Para mostrar |
|---|---|---|
| `admin.demo@unicesar.edu.co` | `administrador` | Aprobar una asesoría con fecha y entregar y recibir la tablet (HU-23) |
| `facilitador.demo@unicesar.edu.co` | `facilitador` | Agenda, QR y registro de asistencia de las citas (HU-15) |
| `estudiante.demo@unicesar.edu.co` | Sin rol | Solicitar, cancelar y calificar una asesoría (HU-14) y pedir una tablet (HU-22) |

**Roles**: hay tres roles del personal, identificados por `code`: `administrador` (Administración de la biblioteca: todos los permisos, incluidos los préstamos de tablets), `facilitador` (su agenda de asesorías y la bandeja de capacitaciones) y `gestor_espacios` (catálogo de espacios, reservas y bloqueos). La comunidad (estudiantes, docentes, administrativos y egresados, que conservan su cuenta institucional con el mismo tipo de usuario) no tiene rol y usa los servicios; los espacios solo los reservan docentes y administrativos. El administrador no se asigna desde la app; se nombra con:

```bash
docker compose exec web python manage.py set_library_admin nombre.apellido@unicesar.edu.co
```

## 6. Despliegue (Release 1.0)

Producción usa `config/settings_production.py` (HTTPS, cookies seguras, HSTS y archivos estáticos con WhiteNoise) y la imagen de `Dockerfile.prod`, que corre con Gunicorn. El contenedor aplica las migraciones al arrancar (`docker/start-prod.sh`).

```bash
docker build -f Dockerfile.prod -t backend-biblioteca:2.3.0 .
```

**Variables en el servidor** (nunca en el repo; ver el final de `.env.example`):

| Variable | Valor |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings_production` (la imagen ya la trae) |
| `SECRET_KEY` | una nueva, de 50 caracteres o más |
| `DEBUG` | `False` |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS` | los dominios reales del backend y del frontend |
| `DATABASE_URL` | Supabase, Session pooler, terminada en `?sslmode=require` |
| `EMAIL_*`, `DEFAULT_FROM_EMAIL` | la cuenta SMTP institucional |
| `KOHA_OPAC_URL` | el OPAC de la Universidad |
| `KOHA_STAFF_URL` | el ingreso de Koha para el personal (opcional) |
| `KOHA_OPAC_CHECK` | `false` en Render: desde fuera del país no se puede comprobar el OPAC, y sin esto aparece como no disponible |
| `POWERBI_HMAC_KEY` | clave del `Usuario_Anonimo` de la exportación a Power BI: `python -c "import secrets; print(secrets.token_hex(32))"`. Sin ella, `statistics/powerbi/` responde 503. Guarda una copia fuera de Render y no la cambies sin avisar a análisis de datos |
| Opcionales | `SECURE_SSL_REDIRECT` (True), `SECURE_HSTS_SECONDS` (31536000), `WEB_CONCURRENCY` (3), `PORT` (8000), `LOG_LEVEL` (INFO) |

Antes de publicar, comprueba la configuración con las variables del servidor:

```bash
python manage.py check --deploy --settings=config.settings_production
```

**Una sola vez, después del primer despliegue de la Iteración 4:** crea los registros estadísticos de las solicitudes que ya existían (HU-25). Correrlo otra vez no duplica nada.

```bash
python manage.py backfill_usage
```

**Una sola vez, al desplegar el cambio de roles (`core.0004`):** antes de migrar, revisa quién tiene «Responsable de préstamos» (pierde el acceso a tablets, que pasan al administrador). Después de migrar, nombra al administrador de la biblioteca:

```bash
python manage.py set_library_admin nombre.apellido@unicesar.edu.co
```

**Trabajos periódicos** (cron del servidor o Celery beat, desde un único programador):

| Comando | Frecuencia | Para qué |
|---|---|---|
| `python manage.py send_reminders` | cada hora | recordatorios 3 días y 1 día antes (HU-27) |
| `python manage.py check_overdue_loans` | cada 15 minutos | préstamos de tablet vencidos (HU-24) |
| `python manage.py close_past_requests` | cada hora | cerrar reservas, préstamos y asesorías cuyo tiempo ya pasó |
| `python manage.py retry_failed_notifications` | cada 15 minutos | reintentar los correos fallidos de las últimas 24 horas (HU-27) |

**Fotos de los espacios (archivos subidos):** en desarrollo se sirven desde `/media/`. En producción no: el contenedor no guarda archivos de forma permanente y WhiteNoise solo sirve los estáticos. Antes de publicar hay que elegir dónde guardarlos (Supabase Storage o un volumen persistente servido por el proxy).

**Límite de intentos de login:** 10 por minuto por IP en `/api/v1/token/` y `/api/v1/token/refresh/`. Se cuenta en la caché de cada proceso, así que con varios workers de Gunicorn el límite real se multiplica; si importa, configura `CACHES` con Redis.

**Pendientes de la Biblioteca** (quedaron marcados `[PENDIENTE]`, se completan sin tocar código):

- El texto de la guía de autoarchivo: contenido `autoarchivo` en el admin o en `/api/v1/portal/manage/contents/`; publícalo cuando esté listo (HU-11).
- La URL del Repositorio Institucional: parámetro general `repository-url` (HU-11).

## 7. Plan B: sin Docker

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

## 8. Cómo trabajamos con Git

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

## 9. Estructura

```
config/              settings, urls raíz, wsgi/asgi
apps/
  core/              HU-05 a HU-08  · usuarios, roles, «Mis solicitudes» y health check
  portal/            HU-01 a HU-04, HU-11 · portal, servicios y autoarchivo
  trainings/         HU-09, HU-10, HU-12 · capacitaciones
  advisories/        HU-13 a HU-15  · asesorías
  spaces/            HU-16 a HU-20  · espacios y reservas
  tablets/           HU-21 a HU-24  · tablets
  statistics/        HU-25, HU-26   · estadísticas
  notifications/     HU-27          · correos y recordatorios
  system_config/     HU-28          · parámetros generales
requirements/        base.txt (producción) y dev.txt (pruebas, lint y auditoría)
docker/              scripts del contenedor (desarrollo y producción)
docs/                plan de la iteración, esquema OpenAPI y aceptación del Release 1.0
.github/workflows/   CI: ruff, migraciones al día, esquema OpenAPI, pytest con cobertura y check --deploy
```

### Convenciones

- **Código en inglés** (modelos, campos, variables, rutas). Los textos que ve el usuario final (`verbose_name`, mensajes de error) van en español.
- Todo modelo hereda de `apps.core.models.TimeStampedModel`.
- Para referirse al usuario usa `settings.AUTH_USER_MODEL` o `get_user_model()`, nunca `django.contrib.auth.models.User`.
- Las rutas de cada módulo van en `apps/<modulo>/urls.py`. Ya están montadas bajo `/api/v1/<modulo>/`, así que **no hace falta tocar `config/urls.py`**.
- Por defecto todo endpoint exige sesión iniciada. Un endpoint público debe declarar `permission_classes = [AllowAny]`.
- Las pruebas van en `apps/<modulo>/tests/test_*.py`. `pytest -p randomly` las corre en orden aleatorio.
- Los cambios de estado de una solicitud pasan por la función de servicio de su módulo, que deja el historial y actualiza el registro estadístico (HU-25).
- **Paginación** (`config/pagination.py`): las listas responden `{count, next, previous, results}` con 20 por página. El cliente elige el tamaño con `?page_size=` (máximo 100) y la página con `?page=`. La web pide `?page=N&page_size=10` y calcula las páginas con `count`; el móvil hace scroll infinito siguiendo `next` hasta que sea `null`. Los filtros y `search` van en la misma query, para que el buscador vea todos los registros y no solo la página cargada. Las listas cortas (horarios, catálogos, servicios, recursos y espacios públicos) devuelven un arreglo sin paginar. Una lista paginada debe ordenar con desempate por `pk`, para que ningún registro se repita o se salte entre páginas.

## 10. Configuración del repo en GitHub (una sola vez, la hace el dueño)

En **Settings → Branches → Add branch ruleset**, para `main` y `develop`:

- Require a pull request before merging → 1 approval
- Require status checks to pass → `test` (el job del CI)
- Block force pushes
