# Plan: exportación BiblioUPC → Power BI (esquema 1.0.0)

> Fuente: «Especificación para Backend: exportación BiblioUPC → Power BI», `validar_exportacion.py`
> y `BiblioUPC_Ejemplo_Exportacion.zip`, que envió el equipo de análisis de datos el 2026-12-01.
> Estado: **fases 1, 2 y 3 implementadas, y el calendario de la fase 4; CUMPLE con el contrato v1.1.0** (sin publicar, 2.4.0). Las demás fases esperan el contrato y las respuestas de la sección 3.

## Índice

1. [Resumen](#1-resumen)
2. [Qué entregamos y qué no](#2-qué-entregamos-y-qué-no)
3. [Bloqueantes y preguntas para análisis de datos](#3-bloqueantes-y-preguntas-para-análisis-de-datos)
4. [Diagnóstico: qué existe y qué falta](#4-diagnóstico-qué-existe-y-qué-falta)
5. [Diseño del endpoint](#5-diseño-del-endpoint)
6. [Reglas comunes a todas las tablas](#6-reglas-comunes-a-todas-las-tablas)
7. [Origen de cada columna](#7-origen-de-cada-columna)
8. [Cambios en el modelo de datos](#8-cambios-en-el-modelo-de-datos)
9. [Motivo de rechazo y cancelación](#9-motivo-de-rechazo-y-cancelación)
10. [Normalización de programas](#10-normalización-de-programas)
11. [Seguridad y privacidad](#11-seguridad-y-privacidad)
12. [Fases, tareas y estimación](#12-fases-tareas-y-estimación)
13. [Pruebas](#13-pruebas)
14. [Cambios en web y móvil](#14-cambios-en-web-y-móvil)
15. [Despliegue](#15-despliegue)
16. [Riesgos](#16-riesgos)

---

## 1. Resumen

**Es factible.** Ya se guarda cerca del 70 % de lo que pide el contrato: sede, fechas, usuario,
entrega y devolución de tablets, asistencia y calificación de asesorías, y participantes de
capacitaciones. Falta esto:

- La **capa de exportación**: un endpoint que traduce códigos y arma 12 CSV en un ZIP. Solo lee la
  base y no cambia nada de lo que existe.
- **Catálogos nuevos**: programas con sus alias, y eventos del calendario académico.
- **`Motivo_Categoria`**: un campo nuevo en el flujo de rechazo y cancelación. Es el único cambio
  que obliga a tocar también los formularios de **web y móvil**.

Estimación: **10 a 13 días de backend** para una persona, en 4 fases, más el trabajo de web y móvil
de la sección 14. La fase 1 no empieza sin el contrato (sección 3).

## 2. Qué entregamos y qué no

**Entra:**

- El endpoint con el ZIP de 12 CSV, exactamente como lo define el contrato.
- La auditoría de cada exportación.
- `Usuario_Anonimo` (HMAC), `Motivo_Categoria`, catálogo y alias de programas, eventos del
  calendario y `Origen = SISTEMA`.
- Una prueba automática que corre `validar_exportacion.py` sobre un ZIP generado.

**No entra (se dice explícitamente a análisis de datos):**

| Tema | Por qué |
|---|---|
| `Origen = PAPEL` y `HISTORICO` | El sistema no tiene cómo cargar formatos de papel ni datos de Koha. Es un importador aparte, con su propio formato de entrada. Hasta entonces, todo sale como `SISTEMA`. |
| `Tipo_Prestamo` (RETIRO / EN_SALA) | No se registra. Va vacío. Si lo quieren, es un campo nuevo en el préstamo y en el formulario de entrega (versión menor). |
| Hechos de `SRV-01` y `SRV-02` | El sistema no los tiene. Solo salen sus filas en `Dim_Servicio`, como pide el contrato. |
| Corregir el histórico de `Motivo_Categoria` | Las solicitudes ya rechazadas o canceladas no tienen categoría y quedan vacías. Asignarla a mano sería inventar el dato. |
| Botón de exportar en web y móvil | Lo hacen esos equipos (sección 14). |

## 3. Bloqueantes y preguntas para análisis de datos

### 3.1 Bloqueante (resuelto)

> **Resuelto el 2026-12-01:** llegó el contrato v1.1.0. Está en `docs/powerbi/`, y la exportación da **CUMPLE** con él y con `validar_exportacion.py` (que se queda en el envío del equipo de datos: no pasa el estilo del proyecto). Sus columnas son las del ejemplo; agrega `VENCIDA_SIN_APROBACION` y `NO_RECOGIDA` a `Motivo_Categoria`, y 6 alias de programas que se sembraron en la migración 0008.

**`Contrato_Exportacion_BiblioUPC.xlsx` no vino en el envío.** El validador lee de ese archivo:

- La hoja `Columnas`: nombre, orden, tipo y si la columna es obligatoria. Las 136 filas.
- La hoja `Catalogos`: los códigos válidos de `Servicio`, `Estado`, `TipoUsuario`, `Sede`,
  `Modalidad`, `Resultado_Atencion`, `Motivo_Categoria` y `Origen`.
- Las hojas `Programas` y `Alias_Programas`.

Sin ese archivo no se pueden sembrar los catálogos ni comprobar el criterio de aceptación 1. Los
encabezados de este plan salen del ZIP de ejemplo, que los trae completos. **Lo que no sabemos es
cuáles columnas son obligatorias.**

### 3.2 Preguntas que deben responder

| # | Pregunta | Nuestra propuesta |
|---|---|---|
| P1 | `Cumple_Max_3h`: ¿se compara contra 3 h fijas o contra el máximo configurado? Hoy el préstamo es de 3 h por defecto y 4 h como máximo (`system_config`). | 3 h fijas, que es lo que dice el nombre de la columna. Si cambia la regla, cambia el nombre de la columna (versión mayor). |
| P2 | `Horas_Hasta_Respuesta`: la especificación dice «primer cambio de estado». Nosotros medimos hasta la **primera respuesta del personal** (aprobar, rechazar o proponer fecha). Una cancelación del propio usuario no es una respuesta. | Mantener nuestra regla. En tablets va vacío, porque se reservan solas y nadie las responde. |
| P3 | `Estado_Entrega` / `Estado_Devolucion` de tablets: internamente son `GOOD`, `MINOR_ISSUES` y `DAMAGED`. ¿Cuáles son los códigos en el contrato? | El contrato v1.1.0 no les da catálogo: se usa `BUENO`, `NOVEDADES`, `DANADA`. |
| P4 | `Tipo_Espacio`: internamente `STUDY_ROOM`, `MEETING_ROOM`, `MULTIMEDIA_ROOM`, `CUBICLE` y `LABORATORY`. ¿Qué códigos esperan? | El contrato v1.1.0 no les da catálogo: se usa `SALA_ESTUDIO`, `SALA_REUNIONES`, `SALA_MULTIMEDIA`, `CUBICULO`, `LABORATORIO`. |
| P5 | `Facilitador_ID`: el id interno de un funcionario es un identificador real de usuario, y la sección 10 de la especificación los prohíbe. | El contrato lo tipa `Entero` y el id es un UUID: se exporta el HMAC del facilitador convertido a número (los mismos 12 hexadecimales, en decimal). Estable y sin revelar quién es. |
| P6 | `Facultad_Declarada` (asesorías) la escribe el usuario. ¿Cuenta como texto libre? | Exportarla tal cual; es un dato corto, no una descripción. Si la consideran texto libre, va vacía. |
| P7 | Sede de los espacios: `Space.location` solo distingue «Biblioteca piso 1» y «piso 2». | `VUP` para todos los espacios. **Por confirmar internamente** que no hay espacios en Aguachica. |
| P8 | Nombre del periodo académico: ¿`2026-2`? Hoy `AcademicPeriod.name` es libre. | Formato `AAAA-N`, validado al crear el periodo. |
| P9 | Sin solicitudes en el rango: ¿un ZIP con solo encabezados o un error? | El ZIP con encabezados, los catálogos completos y el Manifiesto con 0 filas: Power BI carga igual. |
| P10 | `Creado_En` / `Actualizado_En` y `Fecha_Solicitud`: la especificación los toma de `StatisticalRecord`. | Tomarlos de `ServiceRequest` (ver 4.3). |

## 4. Diagnóstico: qué existe y qué falta

### 4.1 Ya existe

| Dato | Dónde |
|---|---|
| Sede | `StatisticalRecord.campus`, desde 2.1.0. Sale del formulario («Tus datos») o, si falta, del perfil (`statistics/services.py:_details`). Guarda la etiqueta: `Valledupar`, `Aguachica` o `No informado`. |
| Programa, dependencia, semestre y tipo de usuario | `StatisticalRecord`, como copia del perfil del momento de la solicitud. |
| Inicio y fin del servicio | `StatisticalRecord.start_datetime` / `end_datetime`. |
| Horas hasta la respuesta | `StatisticalRecord.response_hours`. |
| Usuario | `StatisticalRecord.user` (UUID), base para el HMAC. |
| Historial de estados | `ServiceRequestHistory`, con quién, cuándo y motivo en texto libre. |
| Tablets | `TabletLoan` (fecha, hora y límite), `LoanDelivery.delivered_at` y `device_condition`, `LoanReturn.returned_at`, `is_late`, `late_minutes` y `device_condition`, `LoanIncident`, `Tablet.internal_code`. |
| Espacios | `SpaceReservation` (fecha, horas, asistentes estimados), `Space` (nombre, tipo, capacidad). |
| Asesorías | `AdvisoryAppointment`: tema, modalidad, fechas, facilitador, `attended`, `quality_rating`, `rescheduled_from`. |
| Capacitaciones | `TrainingRequest`: línea, modalidad, fecha deseada, `held_at`, `estimated_participants` y `actual_participants` (este es obligatorio al cerrar). |
| Periodos académicos | `system_config.AcademicPeriod` (nombre, inicio, fin). |
| Permiso de reportes | `statistics.view_reports`, que solo tiene el rol Administrador. |

### 4.2 Falta

| Dato | Trabajo |
|---|---|
| `Motivo_Categoria` | Campo nuevo y cambio en los formularios (sección 9). |
| Catálogo de programas y alias | Dos tablas nuevas y la normalización (sección 10). |
| Eventos de exámenes y recesos | Modelo nuevo en `system_config`. |
| Auditoría de exportaciones | Modelo nuevo. Hoy no existe una tabla de auditoría general. |
| Clave HMAC | Variable de entorno. |
| `Tipo_Prestamo`, `Origen = PAPEL` | Fuera de alcance (sección 2). |

### 4.3 Dos correcciones a la especificación

1. **`Fecha_Solicitud` no puede salir de `StatisticalRecord.created_at`.** Los registros que creó
   `backfill_usage` (las solicitudes anteriores a HU-25) tienen la fecha del backfill. La fecha
   real está en `ServiceRequest.created_at`, y de ahí salen también `Creado_En` y `Actualizado_En`.
2. **El rango no filtra igual que las estadísticas de hoy.** `summary` y `export` filtran por
   inicio del servicio (`start_datetime`). Power BI pide filtrar por fecha de solicitud. Las dos
   pantallas pueden dar totales distintos para el mismo rango, y hay que avisarlo.

## 5. Diseño del endpoint

```
GET /api/v1/statistics/powerbi/?from=AAAA-MM-DD&to=AAAA-MM-DD
```

Usamos `statistics/` y `from`/`to` para seguir las convenciones del proyecto: son los mismos
nombres de `summary/` y `export/`. La especificación propone `/admin/exportaciones/powerbi?desde=&hasta=`.

| Aspecto | Comportamiento |
|---|---|
| Permiso | `statistics.view_reports` (rol Administrador). Sin sesión, 401. Sin permiso, 403. |
| Parámetros | `from` y `to` son opcionales. Sin `from`: desde la primera solicitud. Sin `to`: hoy, en hora de Bogotá. `from > to` o una fecha inválida: 400 con el error en JSON. |
| Rango | `ServiceRequest.created_at` convertido a America/Bogota, con los dos extremos incluidos: `[from 00:00, to+1 00:00)` en Bogotá. |
| Respuesta | `200`, `Content-Type: application/zip`, `Content-Disposition: attachment; filename="BiblioUPC_Exportacion_<from>_<to>.zip"`. |
| Contenido | 12 CSV en la raíz del ZIP, sin carpetas. Los `Dim_*` salen completos, sin importar el rango. |
| Sin datos | ZIP válido con encabezados (P9). |
| Clave HMAC sin configurar | `503` con `{"message": "La exportación no está configurada."}`. Nunca se exporta con una clave por defecto. |
| Auditoría | Cada descarga crea una fila con usuario, fecha, rango y filas por tabla. |
| OpenAPI | Documentado con `extend_schema`, como `ExportView`. |

**Implementación.** Va en un módulo nuevo `apps/statistics/powerbi.py`, para no mezclarlo con
`exports.py`, que es el reporte para leer:

- `CODES`: diccionarios de traducción (servicio, estado, resultado, tipo de usuario, modalidad,
  sede y condición del equipo).
- `COLUMNS`: el orden de columnas de cada tabla, copiado del contrato.
- Una función por tabla, `solicitudes(rango) -> list[dict]`, etc., con `select_related` /
  `prefetch_related` para que el número de consultas no crezca con las filas.
- `build_zip(rango) -> bytes`: escribe cada CSV en memoria, calcula SHA-256 y filas, agrega el
  Manifiesto y comprime con `zipfile`.
- Sin dependencias nuevas: `csv`, `zipfile`, `hashlib` y `hmac` son de la librería estándar.

> shortcut: el ZIP se arma en memoria; alcanza para decenas de miles de filas. Si una exportación
> sin rango pasa de ~100 MB, habrá que generarlo en segundo plano.

## 6. Reglas comunes a todas las tablas

Las aplica un único escritor de CSV, no cada tabla por su cuenta:

| Regla | Implementación |
|---|---|
| UTF-8 con BOM | Se escribe `﻿` al inicio de cada archivo. |
| Separador y fin de línea | `csv.writer` con coma y `\r\n`, y comillas solo cuando hacen falta. |
| Fecha / hora / fecha-hora | `timezone.localtime(x, Bogota)` y luego `%Y-%m-%d`, `%H:%M:%S` o `%Y-%m-%dT%H:%M:%S`, sin zona. |
| Vacíos | `None`, `""` y `"No informado"` se escriben vacíos, salvo en `Programa_Original`. Un helper central lo garantiza. |
| Sí/No | `"Sí"` (con tilde) / `"No"`. |
| Decimales | Horas con `f"{x:.2f}"` y punto decimal. |
| Columnas | Se escriben desde `COLUMNS[tabla]`: ni una más, ni una menos, en el orden del contrato. |
| Inyección de fórmulas | Programa, dependencia y semestre los escribe la persona: un valor que empieza con `=`, `+`, `-` o `@` sale con apóstrofo delante, igual que en `exports.py`. |

## 7. Origen de cada columna

`SR` = `ServiceRequest`, `REC` = `StatisticalRecord` de esa solicitud. Las tablas de hechos por
servicio incluyen solo las solicitudes que están en `Hecho_Solicitudes`, para que el validador no
encuentre `Solicitud_ID` huérfanos.

### 7.1 Hecho_Solicitudes: una fila por solicitud

| Columna | Origen | Regla |
|---|---|---|
| Solicitud_ID | `SR.id` | Estable entre exportaciones. |
| Servicio_ID | `SR.request_type` | `TABLET_LOAN→SRV-03`, `SPACE_RESERVATION→SRV-04`, `TRAINING→SRV-05`, `ADVISORY→SRV-06`. |
| Fecha_Solicitud | `SR.created_at` | Fecha en Bogotá. |
| Anio | año de `Fecha_Solicitud` | |
| Periodo_Academico | `AcademicPeriod` que contiene `Fecha_Solicitud` | Su `name`. Vacío si no cae en ningún periodo. Incluye periodos inactivos. |
| Fecha_Inicio / Hora_Inicio | `REC.start_datetime` | Dos columnas. |
| Fecha_Fin / Hora_Fin | `REC.end_datetime` | Vacías si no hay fin (asesoría sin hora de fin). |
| Programa_ID | `REC.program` normalizado | Sección 10. Sin coincidencia: `P35`. |
| Programa_Original | `REC.program` | Tal cual, incluso `No informado`. |
| Dependencia | `REC.department` | `No informado` → vacío. |
| TipoUsuario_ID | `REC.user_type` | `STUDENT→EST`, `TEACHER→DOC`, `ADMINISTRATIVE→ADM`, vacío→`NI`. |
| Semestre | `REC.semester` | `No informado` → vacío. |
| Sede_ID | `REC.campus` | `Valledupar→VUP`, `Aguachica→AGU`, otro→`TODAS`. |
| Modalidad | `REC.modality` | `IN_PERSON→PRESENCIAL`, `VIRTUAL→VIRTUAL`, `HYBRID→HIBRIDA`, vacío→`NI`. |
| Estado_ID | `SR.status` | Tabla de la sección 6 de la especificación (`PENDING→PEND`, …). |
| Resultado_Atencion | `SR.status` | `PENDIENTE` / `ATENDIDA` / `NO_ATENDIDA` / `CANCELADA`. |
| Motivo_Categoria | último `ServiceRequestHistory` a `REJECTED`/`CANCELLED` | Su `reason_category`. Vacío en los demás estados y en el histórico. |
| Horas_Hasta_Respuesta | `REC.response_hours` | 2 decimales (P2). |
| Usuario_Anonimo | `SR.requester_id` | `hmac_sha256(clave, str(uuid))[:12]`. Se usa el solicitante y no `REC.user`: es `PROTECT`, así que nunca queda vacío. |
| Origen | constante | `SISTEMA`. |
| Creado_En / Actualizado_En | `SR.created_at` / `SR.updated_at` | Fecha-hora en Bogotá (4.3). |

Las solicitudes sin `StatisticalRecord` (si falló la captura) se exportan igual desde `SR`, con
los campos de perfil vacíos. La prueba de cobertura de la sección 13 lo verifica.

### 7.2 Hecho_Tablets: una fila por préstamo

| Columna | Origen | Regla |
|---|---|---|
| Prestamo_ID | `TabletLoan.id` | |
| Solicitud_ID | `TabletLoan.service_request_id` | |
| Tipo_Prestamo | | Vacío (sección 2). |
| Fecha_Prestamo / Hora_Prestamo | `LoanDelivery.delivered_at`, o si no hubo entrega `reserved_date` + `start_time` | |
| Fecha_Devolucion / Hora_Devolucion | `LoanReturn.returned_at` | Vacías si no se devolvió. |
| Fecha_Limite / Hora_Limite | `due_date` / `due_time` | |
| Programa_ID, Sede_ID, Semestre | los mismos de `Hecho_Solicitudes` | |
| Servicio_ID | constante | `SRV-03`. |
| Dispositivo | `Tablet.brand` + `Tablet.model` | Marca y modelo (contrato). Vacío hasta la entrega: la tablet se asigna al entregar. |
| Estado_Entrega / Estado_Devolucion | `device_condition` | Códigos por definir (P3). |
| Con_Novedad | existe algún `LoanIncident` | `Sí` / `No`. |
| Usuario_Anonimo | igual que 7.1 | |
| Duracion_Horas | `returned_at − delivered_at` | Vacío si falta una de las dos. |
| Cumple_Max_3h | `Duracion_Horas ≤ 3` | `Sí` / `No` / `Sin hora` (P1). |
| Devuelto_Mismo_Dia | fecha de devolución = fecha de préstamo | `Sí` / `No` / `Sin dato`. |
| Devolucion_Tardia | `LoanReturn.is_late` | Obligatoria en el contrato: sin devolución, `Sí` si el préstamo está vencido (`VENC`) y `No` si no. |
| Minutos_Retraso | `LoanReturn.late_minutes` | Vacío si no hay devolución. |
| Estado_ID | `SR.status` | |
| Origen | constante | `SISTEMA`. |

### 7.3 Hecho_Espacios: una fila por reserva

| Columna | Origen | Regla |
|---|---|---|
| Reserva_ID | `SpaceReservation.id` | |
| Solicitud_ID | `service_request_id` | |
| Espacio_ID / Espacio | `Space.id` / `Space.name` | |
| Tipo_Espacio | `Space.kind` | Código por definir (P4). |
| Capacidad | `Space.capacity` | |
| Asistentes_Estimados | `estimated_attendees` | |
| Fecha_Reserva / Hora_Inicio / Hora_Fin | `date` / `start_time` / `end_time` | |
| Duracion_Horas | `end_time − start_time` | 2 decimales. |
| Programa_ID, TipoUsuario_ID, Estado_ID, Resultado_Atencion, Motivo_Categoria, Usuario_Anonimo | igual que 7.1 | |
| Sede_ID | `VUP` (P7); si no se confirma, la de 7.1 | |
| Servicio_ID / Origen | `SRV-04` / `SISTEMA` | |

### 7.4 Hecho_Asesorias: una fila por cita

| Columna | Origen | Regla |
|---|---|---|
| Cita_ID | `AdvisoryAppointment.id` | |
| Solicitud_ID | `service_request_id` | |
| Tema | `AdvisoryTopic.name` | Catálogo, no texto libre. |
| Modalidad | `modality` | Traducido como en 7.1. |
| Facultad_Declarada | `faculty` | P6. |
| Fecha_Cita / Hora_Inicio | `scheduled_date` / `start_time` | Vacías hasta que la bibliotecóloga asigna la cita (el contrato no usa la fecha deseada). |
| Hora_Fin | `end_time` | Vacía si no hay. |
| Facilitador_ID | `facilitator_id` | HMAC convertido a número (P5). |
| Programa_ID, Sede_ID, TipoUsuario_ID, Estado_ID, Usuario_Anonimo | igual que 7.1 | |
| Servicio_ID | `SRV-06` | |
| Asistio | `attended` | `True→Sí`, `False→No`, `None→Pendiente`. |
| Calificacion_Calidad | `quality_rating` | 1–5. El comentario no se exporta. |
| Reprogramada | `rescheduled_from_id` no nulo | `Sí` / `No`. |
| Origen | `SISTEMA` | |

### 7.5 Hecho_Capacitaciones: una fila por solicitud

| Columna | Origen | Regla |
|---|---|---|
| Capacitacion_ID | `TrainingRequest.id` | |
| Solicitud_ID | `service_request_id` | |
| Linea_Formacion | `TrainingLine.name` | |
| Modalidad | `modality` | Traducido. |
| Fecha_Solicitada | `desired_date` | |
| Fecha_Realizacion | `held_at` | Fecha en Bogotá. Vacía si no se realizó. |
| Participantes_Estimados / Participantes_Asistentes | `estimated_participants` / `actual_participants` | El segundo queda vacío hasta el cierre: el 0 del archivo anterior era eso. |
| Programa_ID, Sede_ID, TipoUsuario_ID, Estado_ID, Resultado_Atencion, Motivo_Categoria, Usuario_Anonimo | igual que 7.1 | |
| Servicio_ID / Origen | `SRV-05` / `SISTEMA` | |

### 7.6 Catálogos

| Tabla | Columnas | Fuente |
|---|---|---|
| Dim_Programa | Programa_ID, Programa, Nivel, Facultad, Categoria_Reporte, Nota, Incluir_En_Ranking | Tabla `Program` (sección 8). |
| Dim_Servicio | Servicio_ID, Servicio, Unidad_de_medida, Origen_del_dato | Constante en código (6 filas, incluye SRV-01 y SRV-02). |
| Dim_Sede | Sede_ID, Sede | Constante (VUP, AGU, TODAS). |
| Dim_TipoUsuario | TipoUsuario_ID, Tipo_de_usuario | Constante (EST, DOC, ADM, NI). |
| Dim_Estado | Estado_ID, Estado, Resultado_Atencion, Orden | Constante (8 filas, con el orden del ejemplo). |
| Dim_CalendarioAcademico | Periodo_Academico, Fecha_Inicio, Fecha_Fin, Tipo | `AcademicPeriod` (`PERIODO`) + `AcademicEvent` (`EXAMENES`, `RECESO`). |

Servicio, sede, tipo de usuario y estado van como **constantes en código, no como tablas**. Son
pocos y estables, y cambiarlos es una versión del contrato, no una tarea del administrador.
Programas sí va en tabla, porque el administrador agrega alias.

### 7.7 Manifiesto

Una fila por cada uno de los 11 archivos, con estas columnas: `Esquema_Version` (`1.0.0`),
`Generado_En` (ahora, en Bogotá), `Rango_Desde`, `Rango_Hasta`, `Zona_Horaria`
(`America/Bogota`), `Tabla`, `Filas` (sin encabezado) y `Hash_SHA256` de los bytes exactos del CSV,
BOM incluido.

## 8. Cambios en el modelo de datos

Todas las migraciones **agregan**: no renombran ni borran nada, y no bloquean tablas grandes. En
Render corren solas al hacer merge a `main`.

| Modelo | App | Campos | Migración |
|---|---|---|---|
| `ServiceRequestHistory.reason_category` | core | `CharField(30, choices=ReasonCategory, blank=True)` | Columna nueva con default `""`. |
| `Program` | statistics | `code` (P01…, único), `name`, `level`, `faculty`, `report_category`, `note`, `include_in_ranking` | Tabla nueva + datos sembrados desde la hoja `Programas`. |
| `ProgramAlias` | statistics | `alias` (normalizado, único), `program` FK | Tabla nueva + datos desde `Alias_Programas`. |
| `AcademicEvent` | statistics | `kind` (`EXAMS`/`RECESS`), `start_date`, `end_date`, `description` | Tabla nueva, vacía: la llena el administrador. |
| `PowerBIExport` | statistics | `user` FK, `created_at`, `date_from`, `date_to`, `rows` (JSON por tabla) | Tabla nueva. |
| `AcademicPeriod.name` | system_config | Validar el formato `AAAA-N` (P8) | Solo validación, sin cambio de esquema. |

Los modelos nuevos se registran en el admin. En `Program` se ve una lista de **programas sin
alias**: los distintos `StatisticalRecord.program` que hoy caen en `P35`, con cuántas veces
aparecen. Así el administrador ve qué alias faltan sin que mantengamos una «tabla de pendientes».

## 9. Motivo de rechazo y cancelación

### 9.1 Dónde se guarda

En `ServiceRequestHistory.reason_category`, junto al motivo escrito. `change_status`
(`core/services.py`) recibe un parámetro nuevo `reason_category=""`. Todos los cambios de estado
pasan por esa función, así que es un único punto. El texto libre sigue guardándose y no se exporta.

### 9.2 Lugares que hay que tocar

| Módulo | Acción | Quién | Categoría |
|---|---|---|---|
| Asesorías | Rechazar (`advisories/services.py:305`) | Personal | La elige quien rechaza. |
| Asesorías | Cancelar (`:173`) | Usuario o personal | La elige quien cancela. |
| Espacios | Rechazar (`spaces/services.py:467`) | Gestor de espacios | La elige quien rechaza. |
| Espacios | Cancelar (`:320`) | Usuario o personal | La elige quien cancela. |
| Espacios | Vencida sin aprobar (`:700`) | Sistema | Fija, por ejemplo `VENCIDA_SIN_RESPUESTA`. |
| Tablets | Cancelar (`tablets/services.py:329`) | Usuario o personal | La elige quien cancela. |
| Tablets | No recogida (`:444`) | Sistema | Fija, por ejemplo `NO_RECOGIDA`. |
| Capacitaciones | `REJECT`, `CANCEL`, `CANCEL_OWN` (`trainings/services.py:143`) | Personal / usuario | La elige quien actúa. |

Los códigos definitivos salen de la hoja `Catalogos` del contrato. Las dos categorías automáticas
**tienen que estar en ese catálogo**, y hay que pedírselas a análisis de datos si no están.

### 9.3 Transición sin romper web y móvil

Si el campo fuera obligatorio desde el primer día, los formularios actuales empezarían a fallar.
Por eso va en dos pasos:

1. **Backend 2.4.0**: el campo es **opcional** en los serializers de rechazo y cancelación. Si
   llega, se valida contra el catálogo. Los códigos se publican en OpenAPI como `enum`.
2. **Web y móvil** agregan la lista al formulario (sección 14).
3. **Backend 2.4.x**: cuando los dos frentes estén en producción, el campo pasa a **obligatorio**
   (400 si falta). Las cancelaciones automáticas no pasan por el serializer, así que no las afecta.

## 10. Normalización de programas

```
normalize(texto) = espacios colapsados → mayúsculas → sin tildes (NFKD) → sin puntos
Programa_ID     = ProgramAlias[normalize(REC.program)].program.code  si existe
                = P35                                                si no
```

- Los alias se guardan ya normalizados, con la misma función.
- `No informado`, `N/A` y vacío tienen alias explícito a `P35`.
- La resolución se hace **al exportar**, no se guarda en el registro. Si alguien agrega un alias
  hoy, también corrige lo histórico.
- Se carga un diccionario de alias una sola vez por exportación, no se consulta por fila.
- Los códigos `P01`–`P35` no se renumeran. Un programa nuevo recibe el siguiente código (`P36`…),
  y el admin no deja editar el código de uno existente.

## 11. Seguridad y privacidad

| Requisito | Cómo |
|---|---|
| Solo administrador | Permiso `statistics.view_reports`, el mismo del reporte actual. |
| Nada de datos personales | Las funciones por tabla nunca seleccionan nombre, correo, `institutional_id`, teléfono, `purpose`, `need_description`, `objective`, `notes`, `result`, `quality_comment`, `reason` ni observaciones. Una prueba lo verifica sobre los bytes del ZIP (sección 13). |
| `Usuario_Anonimo` | `hmac.new(POWERBI_HMAC_KEY, str(user_id).encode(), sha256).hexdigest()[:12]`. Es estable entre exportaciones y no se puede revertir sin la clave. |
| Clave | Variable `POWERBI_HMAC_KEY` en Render, leída con `env()` como el resto de `config/settings.py`. Nunca en el repositorio; en `.env.example` va vacía. Hay que guardar una copia fuera de Render (gestor de contraseñas de la biblioteca), porque si se pierde se pierde la continuidad. |
| Rotación | No se rota. Si hay que hacerlo, se avisa a análisis de datos antes, porque todos los `Usuario_Anonimo` cambian. |
| 12 caracteres hexadecimales | 48 bits: la probabilidad de colisión es despreciable para decenas de miles de usuarios. |
| Auditoría | `PowerBIExport` por cada descarga, solo de lectura en el admin. |

## 12. Fases, tareas y estimación

Días de una persona de backend, con pruebas incluidas.

### Fase 0: insumos (sin código)

- [ ] Recibir el contrato `.xlsx` y las respuestas de la sección 3.
- [ ] Confirmar internamente P7 (sede de los espacios) y si los datos de 2026 son de prueba.
- [ ] Copiar el contrato y el validador a `docs/powerbi/` (versionados con el código).

### Fase 1: endpoint y Hecho_Solicitudes (3–4 días)

- [x] `apps/statistics/powerbi.py`: `CODES`, `COLUMNS`, el escritor CSV común (sección 6), el Manifiesto y `build_zip`.
- [x] Constantes de `Dim_Servicio`, `Dim_Sede`, `Dim_TipoUsuario` y `Dim_Estado`.
- [x] Modelos `Program` y `ProgramAlias`, migración con datos sembrados y normalización (sección 10). Sembrados desde el `Dim_Programa` del ejemplo; los alias son el nombre de cada programa y los de sus notas. Cuando llegue la hoja `Alias_Programas`, va en una migración nueva.
- [x] Tabla `Hecho_Solicitudes` completa, salvo `Motivo_Categoria` (vacío por ahora).
- [x] HMAC y `POWERBI_HMAC_KEY` en settings y `.env.example`. Sin clave, 503.
- [x] `PowerBIExport` y su registro en el admin.
- [x] `PowerBIExportView` + ruta `powerbi/` + `extend_schema`; regenerar `docs/schema.yml`.
- [x] Las otras 4 tablas de hechos salen **solo con encabezado**, para que el ZIP tenga los 12 archivos desde ya. `Dim_CalendarioAcademico` ya trae los periodos (`PERIODO`); faltan los eventos (fase 4).
- [x] Pruebas de la sección 13 que aplican.

**Resultado:** el ZIP descarga, carga en Power BI y el validador solo reclama lo de las fases siguientes.

### Fase 2: Motivo_Categoria y programas pendientes (2–3 días + frontend)

- [x] `ReasonCategory` (TextChoices) con el catálogo del contrato.
- [x] `ServiceRequestHistory.reason_category` + migración.
- [x] `change_status(..., reason_category="")` y los 9 lugares de la tabla 9.2.
- [x] Serializers de rechazo y cancelación con el campo opcional (paso 1 de 9.3).
- [x] `Motivo_Categoria` en la exportación.
- [x] Lista de «programas sin alias» en el admin (adelantada en la fase 1).
- [x] Avisar a web y móvil con `docs/CAMBIOS_FRONTEND.md`.

Hecho así (2.4.0, sin publicar):
- Los códigos internos van en inglés (`ReasonCategory` en `core.models`, RNF-16) y la exportación los traduce a los del contrato (`REASON` en `powerbi.py`).
- El personal elige la categoría; el sistema la pone sola en la cancelación del usuario (también al reprogramar una asesoría), en los bloqueos de espacios y en los cierres automáticos. Así los formularios del usuario no cambian.
- Opcional en los serializers (paso 1 de 9.3). Falta el paso 3: hacerla obligatoria cuando web y móvil la envíen.

### Fase 3: las 4 tablas de hechos por servicio (3–4 días)

- [x] `Hecho_Tablets` (7.2), con las reglas de duración, 3 h, mismo día y novedad.
- [x] `Hecho_Espacios` (7.3).
- [x] `Hecho_Asesorias` (7.4), con el HMAC del facilitador.
- [x] `Hecho_Capacitaciones` (7.5).
- [x] Prueba de número de consultas fijo para cada una.

Decisiones tomadas mientras análisis de datos responde (se cambian en una línea de `powerbi.py`):
- P1: `Cumple_Max_3h` contra 3 h fijas (`MAX_LOAN_HOURS`).
- P3: `Estado_Entrega`/`Estado_Devolucion` = `BUENO`, `NOVEDADES`, `DANADA` (`CONDITION`).
- P4: `Tipo_Espacio` = `SALA_ESTUDIO`, `SALA_REUNIONES`, `SALA_MULTIMEDIA`, `CUBICULO`, `LABORATORIO` (`SPACE_KIND`).
- P5: `Facilitador_ID` con el mismo HMAC que `Usuario_Anonimo`.
- P6: `Facultad_Declarada` tal cual (con apóstrofo si parece fórmula).
- P7: `Sede_ID` de espacios = la sede de la solicitud, no `VUP` fijo, porque no está confirmado.


### Fase 4: calendario, datos reales y aceptación (2 días)

- [x] Modelo `AcademicEvent` + admin + `Dim_CalendarioAcademico`. Quedó en la app `statistics` (no en `system_config`), ligado a `AcademicPeriod`, para no tocar otros módulos. El admin no deja fechas fuera del periodo.
- [ ] Validación del nombre de `AcademicPeriod` (P8). Pendiente: toca `system_config`.
- [ ] En producción: `backfill_usage --refresh` si no se corrió con 2.1.0, cargar los periodos y eventos de 2025-2 y 2026-1/2, y revisar los programas sin alias.
- [ ] Generar el ZIP con datos reales, correr el validador hasta ver `CUMPLE` y entregarlo a análisis de datos para probarlo en Power BI.
- [ ] Paso 3 de 9.3 (motivo obligatorio), cuando web y móvil estén en producción.
- [ ] `CHANGELOG.md` y la versión 2.4.0.

| Fase | Días |
|---|---|
| 1 | 3–4 |
| 2 | 2–3 |
| 3 | 3–4 |
| 4 | 2 |
| **Total** | **10–13** |

## 13. Pruebas

En `apps/statistics/tests/test_powerbi.py`, con el mismo estilo que `test_reports_api.py`:

| Prueba | Verifica |
|---|---|
| Estructura | El ZIP tiene exactamente los 12 nombres, en la raíz, cada uno con BOM. |
| Encabezados | Cada CSV tiene las columnas de `COLUMNS` en orden. |
| **Validador** | Genera un ZIP con datos de todos los servicios y estados y ejecuta `validar_exportacion.main(zip, contrato)` → 0. Necesita `pandas` en `requirements/dev.txt`. Es el criterio de aceptación 1 automatizado. |
| Determinismo | Dos exportaciones del mismo rango dan los mismos `Solicitud_ID` y `Usuario_Anonimo` (criterio 2). |
| Privacidad | Ningún archivo contiene el nombre, correo, `institutional_id`, teléfono, finalidad ni comentarios de los usuarios de prueba (criterio 3). |
| Manifiesto | Las filas y el hash coinciden con cada archivo. |
| Rango | Una solicitud creada a las 23:30 de `to` en Bogotá entra; una de las 00:00 del día siguiente no. Sin parámetros, entra todo. |
| Traducciones | Cada valor interno de servicio, estado, tipo de usuario, modalidad y sede da su código. Vacío y `No informado` dan `NI` / `TODAS` / `P35` / vacío según la columna. |
| Programas | Tildes, puntos, mayúsculas y espacios resuelven al mismo `Programa_ID`; uno desconocido va a `P35`. |
| Reglas de tablets | Duración, `Cumple_Max_3h` (incluido `Sin hora`), mismo día y `Sin dato`. |
| Permisos | 401 sin sesión, 403 sin permiso, 200 para administrador, y se crea `PowerBIExport`. |
| Sin clave | 503 y no se crea `PowerBIExport`. |
| Consultas | El número de consultas no crece con las filas. |
| Cobertura | Una solicitud sin `StatisticalRecord` aparece igual en `Hecho_Solicitudes`. |
| Motivo | Rechazar o cancelar con categoría la guarda en el historial y sale en la exportación; una categoría inválida da 400. |

## 14. Cambios en web y móvil

| Cambio | Web | Móvil | Cuándo |
|---|---|---|---|
| Botón «Exportar a Power BI» (solo administrador): rango de fechas, `GET statistics/powerbi/`, descargar el blob | Sí | Sí: guardar o compartir con las opciones del sistema | Desde la fase 1 |
| Lista «Motivo» en los formularios de rechazo y cancelación de los 4 módulos, con los códigos del `enum` de OpenAPI | Sí | Sí (cancelaciones del usuario) | Fase 2 |
| Nombre del archivo desde `Content-Disposition` | Sí | Sí | Fase 1 |

**Hay que ajustar algo en el backend:** hoy `CORS_EXPOSE_HEADERS` no está configurado, así que la
web no puede leer `Content-Disposition` y no recibe el nombre del archivo. Le pasa también al
reporte de Excel actual. Se agrega `CORS_EXPOSE_HEADERS = ["Content-Disposition"]` en la fase 1.

Ninguno de los dos frentes arma, traduce ni resume nada: solo llaman y descargan.

## 15. Despliegue

1. Crear `POWERBI_HMAC_KEY` en Render (32 bytes aleatorios en hexadecimal) **antes** del merge, y guardar una copia fuera de Render.
2. Merge a `main`: Render despliega y corre las migraciones solo.
3. Correr `python manage.py backfill_usage --refresh` en la consola de Render, si no se corrió con 2.1.0.
4. Cargar en el admin los periodos académicos y los eventos de exámenes y recesos.
5. Revisar «programas sin alias» y asignar los que falten.
6. Exportar, validar y enviar a análisis de datos.

## 16. Riesgos

| Riesgo | Impacto | Mitigación |
|---|---|---|
| El contrato tarda | Bloquea la fase 1 | Avanzar con los encabezados del ejemplo y ajustar cuando llegue. |
| Se pierde o se cambia la clave HMAC | Se rompe la continuidad de `Usuario_Anonimo` | Copia fuera de Render; no se rota sin avisar. |
| Pocos usuarios llenan la sede | Muchas filas en `TODAS` | Hacer la sede obligatoria en los formularios (decisión de producto, no de este plan). |
| Datos de 2026 de prueba | El tablero no se puede validar con datos reales | Confirmar antes de la fase 4 y limpiar si hace falta. |
| Totales distintos entre la pantalla de estadísticas y Power BI | Confusión | Avisar que una filtra por inicio del servicio y la otra por fecha de solicitud (4.3). |
| Web y móvil no implementan el motivo | `Motivo_Categoria` queda vacío | El campo es opcional hasta que los dos frentes estén en producción (9.3). |
