## Qué cubre

<!-- HU y criterios de aceptación (CA). Ejemplo: HU-12, CA1 a CA4. -->

## Cómo probarlo

<!-- Comandos y peticiones de ejemplo. -->

## Migraciones

<!-- Lista de migraciones nuevas, o "Ninguna". -->

## Verificación

- [ ] `ruff check .` y `ruff format --check .`
- [ ] `python manage.py makemigrations --check --dry-run`
- [ ] `pytest` completo y `pytest --cov=apps/<app> --cov-fail-under=80` para la app tocada
- [ ] `python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml`

## Revisión del código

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
