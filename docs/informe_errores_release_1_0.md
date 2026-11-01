# Informe de búsqueda de errores · Release 1.0

Fecha: 1 de noviembre de 2026. Rama revisada: `LibniDeveloper` con las 10 entregas de la Iteración 4 (commit `696e957`). Solo se usó la base local de Docker; no se tocó Supabase.

## Resumen

No hay hallazgos **S1** (fuga o pérdida de datos, o error 500 en un flujo principal), así que no hizo falta ninguna rama `fix/`. Hay **2 hallazgos S2** que conviene resolver antes de producción y **10 S3**.

| Severidad | Cantidad | Qué hacer |
|---|---|---|
| S1 bloqueante | 0 | — |
| S2 mayor | 2 | Resolver antes de desplegar |
| S3 menor | 10 | Planear |

### Actualización: integración en develop (1 de noviembre de 2026)

Corregidos en el PR de integración, con las pruebas completas en verde (845) y `pip-audit` sin vulnerabilidades:

| Hallazgo | Estado | Cómo |
|---|---|---|
| 1. Reservas simultáneas de espacios (S2) | **Corregido** | Commits de Abraham `2473510` y `195b9df` integrados, con su prueba de concurrencia |
| 2. Pillow 12.3.0 (S2) | **Corregido** | `pillow>=13.0,<14` |
| 3. simplejwt renueva tokens de cuentas desactivadas (S3) | **Corregido** | `djangorestframework-simplejwt>=5.5.1,<5.6`; prueba de regresión en `apps/core/tests/test_token_api.py` |
| 4. Claves de ejemplo de 31 bytes (S3) | **Corregido** | En `.env.example` y el CI. Cada integrante debe alargar la de su `.env` local |
| 7. Claims del token sin prueba (S3) | **Corregido** | `apps/core/tests/test_token_api.py` |
| 8. Archivos de más en la imagen de producción (S3) | **Corregido** | `.dockerignore` |

Siguen abiertos los S3 5, 6, 9, 10 y 12 (11 son falsos positivos).

## Verificaciones automáticas

| Verificación | Resultado |
|---|---|
| `check --deploy` con `config.settings_production` | Sin advertencias |
| `pip-audit -r requirements/base.txt` | Pillow 12.3.0 y djangorestframework-simplejwt 5.3.1 con vulnerabilidades conocidas (hallazgos 2 y 3) |
| `bandit -r apps -ll` | 2 avisos de severidad media; los dos son falsos positivos (hallazgo 11) |
| `pytest -p randomly`, semillas 101, 202 y 303 | 834 pruebas pasan en las tres |
| Cobertura | core 97 %, trainings 98 %, statistics 99 % |

## Revisión dirigida de todo el proyecto

| Qué se buscó | Cómo | Resultado |
|---|---|---|
| Ver o modificar solicitudes ajenas cambiando el id | Revisión de cada vista con `pk` para usuarios: citas, agenda, préstamos, capacitaciones, Mis solicitudes | Todas filtran por el dueño o el facilitador y responden 404. Sin hallazgos |
| Endpoints de personal sin permiso explícito | Listado automático de las 95 rutas con sus permisos | Todas las rutas `manage/`, bandejas, bloqueos, incidencias y estadísticas exigen su `required_permission`. Sin hallazgos |
| Doble decisión simultánea | Revisión de `select_for_update` en HU-12, HU-19 y entrega y devolución de tablets | Bloquean la fila. **Excepción: la creación de reservas de espacios (hallazgo 1)** |
| Filtros de fecha que excluyen el último día | Búsqueda de filtros `to`/`date_to` | Sobre campos de fecha usan `__lte`; las estadísticas usan el día siguiente a medianoche de Bogotá. Sin hallazgos |
| Correos aunque la transacción falle | Revisión de `notify()` y `send_mail` | El único `send_mail` corre en `transaction.on_commit`. Sin hallazgos |
| Datos personales en endpoints públicos | Revisión de serializers con correo, documento o teléfono | Solo aparecen en respuestas para personal autenticado con permiso. La exportación no los incluye (probado). Sin hallazgos |
| N+1 en listados y bandejas | Medición del número de consultas de 12 listados con 3 y con 6 filas | Ninguno crece con las filas. Sin hallazgos |
| Fechas sin zona horaria | Búsqueda de `datetime.combine`, `now()` y `today()` | Los `combine` sin zona se usan como hora local y se comparan con `timezone.localtime().replace(tzinfo=None)`. Es consistente. Sin hallazgos |

## Hallazgos

### S2 · Mayores

**1. Dos reservas de espacio simultáneas pueden quedarse con el mismo horario (HU-18)**
- Archivo: `apps/spaces/services.py:165` (`create_space_reservation`).
- Qué pasa: la función corre en una transacción, pero no bloquea el espacio. Dos peticiones al mismo tiempo pasan las dos la validación de cruces antes de que cualquiera guarde, y se crean dos reservas para la misma franja.
- Cómo reproducirlo: lanzar dos `POST /api/v1/spaces/reservations/` en paralelo, para el mismo espacio, fecha y hora, con dos usuarios distintos.
- Corrección propuesta: ya existe en la rama `AbrahamDeveloper`. El commit `195b9df` bloquea el espacio y agrega `apps/spaces/tests/test_concurrency.py`. En la misma rama, `2473510` aprueba al instante las reservas de espacios que no requieren aprobación, como pide el CU-18. Los dos están sin PR a `develop`: Abraham debe abrirlo.

**2. Pillow 12.3.0 tiene vulnerabilidades de memoria al leer imágenes manipuladas**
- Archivo: `requirements/base.txt:8` (`pillow>=11.3,<13`). Se usa en `apps/spaces/models.py:22` (foto del espacio).
- Qué pasa: `pip-audit` reporta más de 30 avisos corregidos en 13.0.0, entre ellos desbordamientos de memoria y consumo excesivo al abrir TIFF, GIF, BMP o JPEG manipulados. El límite `<13` impide instalar la versión corregida.
- Cómo reproducirlo: `pip-audit -r requirements/base.txt`. El riesgo real se limita a quien puede subir la foto de un espacio, que es el personal con `spaces.manage_spaces`.
- Corrección propuesta: cambiar a `pillow>=13,<14`, reconstruir la imagen y correr las pruebas de espacios.

### S3 · Menores

**3. simplejwt 5.3.1 renueva tokens de cuentas desactivadas**
- Archivo: `requirements/base.txt:9` (`djangorestframework-simplejwt>=5.3,<5.4`).
- Qué pasa (PYSEC-2026-1305): verificado en la base local con un usuario de demo. Después de desactivarlo, `POST /api/v1/token/refresh/` sigue respondiendo 200 con un token nuevo. Hoy no da acceso: cada token se rechaza con 401 porque la autenticación revisa `is_active`. Por eso es S3.
- Corrección propuesta: cambiar a `djangorestframework-simplejwt>=5.5.1,<5.6` y agregar una prueba de regresión: refresco de una cuenta desactivada → 401.

**4. La clave secreta del CI y la local miden menos de 32 bytes**
- Archivos: `.github/workflows/ci.yml:29` (`SECRET_KEY: ci-insecure-key`) y el `.env` local.
- Qué pasa: PyJWT avisa con `InsecureKeyLengthWarning` en las pruebas. No afecta a producción, donde la clave sale del entorno y `check --deploy` exige que sea larga.
- Corrección propuesta: usar en el CI y en `.env.example` un valor de ejemplo de 50 caracteres o más.

**5. Swagger documenta mal la respuesta de `/api/v1/token/`**
- Archivos: `apps/core/urls.py:33`, `apps/core/serializers_token.py`; en `docs/schema.yml`, el esquema `CustomTokenObtainPair`.
- Qué pasa: la respuesta aparece con `email` y `password`. La API real responde `access` y `refresh`.
- Corrección propuesta: `extend_schema` en la vista del token, con un serializer de respuesta que tenga `access` y `refresh`.

**6. Swagger marca como protegidos los GET públicos de configuración**
- Archivo: `apps/system_config/views.py` (`PublicReadOrHasPermissionCode`); en `docs/schema.yml`, `GET /api/v1/config/holidays/`, `periods/` y `schedules/`.
- Qué pasa: el esquema exige `jwtAuth`, pero la lectura es pública. Puede confundir al frontend.
- Corrección propuesta: `extend_schema(auth=[])`, o agregar `{}` a `security` en los GET.

**7. Las claims de roles y permisos del token no tienen prueba directa**
- Archivo: `apps/core/serializers_token.py` (40 % de cobertura).
- Corrección propuesta: una prueba que decodifique el `access` y compruebe `roles`, `permissions` e `is_active`.

**8. La imagen de producción incluye archivos que no necesita**
- Archivos: `.dockerignore` y `Dockerfile.prod` (`COPY . .`).
- Qué pasa: `_snapshot_auditoria.tar.gz` (200 KB, una copia vieja del código sin `.env` ni claves) y la carpeta `.claude` entran en la imagen.
- Corrección propuesta: agregar `_snapshot_auditoria.tar.gz`, `.claude`, `docs` y `.github` a `.dockerignore`.

**9. El rol «Usuario» nunca se asigna y Facilitador y Usuario no tienen permisos**
- Archivo: `apps/core/migrations/0002_seed_roles_and_permissions.py`.
- Qué pasa: `/api/v1/me/access/` de un estudiante devuelve `roles: []`. No bloquea nada, porque las rutas de estudiante solo piden sesión. En esta iteración «Personal autorizado» recibió `trainings.manage_requests`.
- Corrección propuesta: asignar «Usuario» al crear la cuenta, junto con HU-05.

**10. Los usuarios creados en el admin no pueden iniciar sesión**
- Archivo: `apps/core/admin.py:52-55` (`set_unusable_password`).
- Qué pasa: es el diseño de HU-05 (login institucional), que sigue parcial. Mientras tanto, la contraseña se asigna con `manage.py changepassword`.

**11. Falsos positivos de bandit (sin acción)**
- `apps/portal/services.py:31` (B310, `urlopen`): la URL se valida antes de abrirla y solo acepta `http` o `https`.
- `apps/spaces/management/commands/seed_spaces_demo.py:170` (B113): `requests` es una consulta de Django, no la librería HTTP.

**12. `main` está 55 commits detrás de `develop`**
- El README dice que `main` se actualiza los viernes desde `develop`. Antes de entregar el Release 1.0 hay que abrir el PR `develop → main` y etiquetar `v1.0.0`.

## Observaciones de diseño (no son errores)

- Las estadísticas filtran por la fecha del servicio (`start_datetime`). Una solicitud sin tabla de detalle no tiene fecha y no aparece en los indicadores. Hoy no hay ninguna así.
- Reprogramar una asesoría deja dos registros estadísticos: la cita cancelada y la nueva. Son dos solicitudes distintas.
- Los correos salen dentro de la petición, después del commit. Si el servidor SMTP no responde, la respuesta puede tardar hasta 15 segundos (3 intentos de 5 s). Ya estaba anotado como atajo en `apps/notifications/services.py`.
