# Aceptación del Release 1.0

Cada criterio de aceptación (CA) de la Iteración 4 con la prueba automática que lo cubre. La columna «Resultado en staging» la llena quien pruebe en el servidor de pruebas con el frontend.

Todas las pruebas se corren con `docker compose exec web pytest`. Resultado en local el 1 de noviembre de 2026: **834 pruebas pasan**, también en orden aleatorio (`pytest -p randomly`).

## Iteración 4

### HU-08 · Consultar estado de solicitudes («Mis solicitudes»)

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Ve cada solicitud con su estado | `apps/core/tests/test_my_requests_api.py::TestCA1EveryRequestWithItsStatus::test_lists_all_services_newest_first` | |
| CA1. Filtros por estado y servicio | `apps/core/tests/test_my_requests_api.py::TestCA1EveryRequestWithItsStatus::test_filters` | |
| CA2. Información e historial | `apps/core/tests/test_my_requests_api.py::TestCA2DetailWithHistory::test_training_detail` | |
| CA2. Una solicitud ajena responde 404 | `apps/core/tests/test_my_requests_api.py::TestCA2DetailWithHistory::test_someone_elses_request_is_404` | |
| CA3. Mensaje cuando no hay solicitudes | `apps/core/tests/test_my_requests_api.py::TestCA3NoRequests::test_empty_list_has_a_message` | |

### HU-09 · Gestionar líneas de formación

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. La línea creada queda disponible | `apps/trainings/tests/test_lines_api.py::TestCA1CreatedLineIsAvailable::test_created_line_can_be_requested` | |
| CA2. Nombre repetido (sin importar mayúsculas) | `apps/trainings/tests/test_lines_api.py::TestCA2NameMustBeUnique::test_repeated_name_is_refused_on_create` | |
| CA2. También en la base de datos | `apps/trainings/tests/test_lines_api.py::TestCA2NameMustBeUnique::test_the_database_also_refuses_it` | |
| CA3. Advertencia antes de desactivar | `apps/trainings/tests/test_lines_api.py::TestCA3WarnBeforeDeactivating::test_line_with_active_requests_asks_for_confirmation` | |
| CA3. Desactivar con confirmación | `apps/trainings/tests/test_lines_api.py::TestCA3WarnBeforeDeactivating::test_confirming_deactivates_it` | |

### HU-10 · Solicitar capacitación

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Queda Pendiente y se notifica | `apps/trainings/tests/test_training_request_api.py::TestCreate::test_ca1_valid_request_is_pending_and_notified` | |
| CA1. Queda en el registro estadístico | `apps/trainings/tests/test_lines_api.py::test_new_training_request_is_recorded_for_statistics` | |
| CA2. Pide completar los datos obligatorios | `apps/trainings/tests/test_training_request_api.py::TestCreate::test_ca2_missing_required_fields` | |
| CA3. Día no hábil con fecha sugerida | `apps/trainings/tests/test_training_request_api.py::TestBusinessDays::test_ca3_weekend_is_rejected_with_a_suggestion` | |
| CA3. Festivo | `apps/trainings/tests/test_training_request_api.py::TestBusinessDays::test_ca3_holiday_is_rejected` | |

### HU-11 · Consultar orientación de autoarchivo

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Se ven procedimiento, requisitos, formatos y metadatos | `apps/portal/tests/test_self_archive_api.py::TestCA1PublishedGuide::test_anyone_sees_the_published_guide` | |
| CA1. Sin guía publicada, mensaje informativo | `apps/portal/tests/test_self_archive_api.py::TestCA1PublishedGuide::test_unpublished_guide_shows_a_message` | |
| CA2. Enlace al depósito para redirigir | `apps/portal/tests/test_self_archive_api.py::TestCA2DepositLink::test_available_repository_gives_the_url_to_redirect` | |
| CA3. Repositorio caído (timeout) | `apps/portal/tests/test_self_archive_api.py::TestCA3RepositoryNotAvailable::test_timeout` | |
| CA3. Repositorio con error 5xx | `apps/portal/tests/test_self_archive_api.py::TestCA3RepositoryNotAvailable::test_server_error` | |

Pendiente de la Biblioteca: el texto de la guía y la URL real del repositorio (`[PENDIENTE]`).

### HU-12 · Gestionar solicitudes de formación

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Aprobar | `apps/trainings/tests/test_manage_api.py::TestCA1Decisions::test_approve` | |
| CA1. Proponer nueva fecha | `apps/trainings/tests/test_manage_api.py::TestCA1Decisions::test_propose_date` | |
| CA1. Acción no válida en el estado actual (409) | `apps/trainings/tests/test_manage_api.py::TestCA1Decisions::test_invalid_transition_is_409` | |
| CA2. Rechazar sin motivo no se permite | `apps/trainings/tests/test_manage_api.py::TestCA2RejectNeedsAReason::test_without_reason_is_400` | |
| CA3. Asignar, registrar resultado, cerrar y notificar | `apps/trainings/tests/test_manage_api.py::TestCA3AssignRecordAndClose::test_full_flow_closes_and_notifies` | |
| CA4. El usuario acepta la nueva fecha | `apps/trainings/tests/test_manage_api.py::TestCA4RequesterAnswersTheProposal::test_requester_accepts` | |
| CA4. Otro usuario no puede responder (404) | `apps/trainings/tests/test_manage_api.py::TestCA4RequesterAnswersTheProposal::test_someone_else_gets_404` | |
| Dos decisiones simultáneas: solo una gana | `apps/trainings/tests/test_transition_concurrency.py::test_two_simultaneous_decisions_only_one_wins` | |
| Todas las transiciones válidas e inválidas | `apps/trainings/tests/test_transitions.py::TestTransitionMap` | |

### HU-25 · Registrar información estadística

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Se registran usuario, tipo, programa, servicio, finalidad, fechas, modalidad y estado | `apps/statistics/tests/test_usage_record.py::TestCA1RecordsTheOperation::test_training_copies_profile_and_service_data` | |
| CA1. En cada módulo | `apps/statistics/tests/test_capture.py` (espacios, asesorías y tablets) | |
| CA2. Dato faltante como «No informado» | `apps/statistics/tests/test_usage_record.py::TestCA2MissingProfileData::test_empty_profile_fields_are_saved_as_not_informed` | |
| CA3. Disponible para reportes, sin duplicados | `apps/statistics/tests/test_usage_record.py::TestCA3AvailableForReports::test_recording_twice_keeps_a_single_record` | |
| CA3. Solicitudes anteriores (`backfill_usage`) | `apps/statistics/tests/test_backfill_and_flow.py::TestBackfill::test_creates_the_missing_records_once` | |
| Un fallo del registro no tumba la operación | `apps/statistics/tests/test_backfill_and_flow.py::test_a_statistics_failure_does_not_break_the_reservation` | |

### HU-26 · Consultar y exportar estadísticas

| CA | Prueba automática | Resultado en staging |
|---|---|---|
| CA1. Indicadores y series para gráficos | `apps/statistics/tests/test_reports_api.py::TestCA1IndicatorsWithFilters::test_totals_and_series` | |
| CA1. Filtros | `apps/statistics/tests/test_reports_api.py::TestCA1IndicatorsWithFilters::test_filters` | |
| CA1. «to» incluye todo el día | `apps/statistics/tests/test_reports_api.py::TestCA1IndicatorsWithFilters::test_to_includes_its_whole_day_in_bogota` | |
| CA2. Excel con resumen y detalle | `apps/statistics/tests/test_reports_api.py::TestCA2Export::test_xlsx_has_summary_and_detail` | |
| CA2. CSV con tildes y ñ | `apps/statistics/tests/test_reports_api.py::TestCA2Export::test_csv_keeps_accents_and_has_a_bom` | |
| CA2. Sin correo, documento ni teléfono | `apps/statistics/tests/test_reports_api.py::TestCA2Export::test_no_personal_contact_data` | |
| CA2. Fórmulas neutralizadas | `apps/statistics/tests/test_reports_api.py::TestCA2Export::test_formulas_are_neutralized` | |
| CA3. Sin resultados | `apps/statistics/tests/test_reports_api.py::TestCA3NoResults::test_summary_without_data_has_a_message` | |

### Demo final

Un usuario solicita una capacitación, el personal la gestiona y el usuario sigue su estado en «Mis solicitudes»; el administrador ve los indicadores y exporta el reporte.

| Paso | Prueba automática | Resultado en staging |
|---|---|---|
| Solicitud → correo → registro → Mis solicitudes | `apps/statistics/tests/test_backfill_and_flow.py::test_full_flow_training_to_my_requests` | |
| Gestión: proponer fecha, aceptar, asignar, cerrar | `apps/trainings/tests/test_manage_api.py` | |
| Indicadores y exportación | `apps/statistics/tests/test_reports_api.py` | |

## Iteraciones anteriores

| HU | Pruebas automáticas | Resultado en staging |
|---|---|---|
| HU-01 | `apps/portal/tests/test_services_api.py` | |
| HU-02 | `apps/portal/tests/test_koha_opac_api.py` | |
| HU-03 | `apps/portal/tests/test_resources_api.py` | |
| HU-04 | `apps/portal/tests/test_contents_api.py` | |
| HU-05 (parcial: login JWT) | `apps/advisories/tests/test_demo_fixtures.py`, `apps/spaces/tests/test_e2e_demo.py` (inician sesión con `/api/v1/token/`) | |
| HU-06 | `apps/core/tests/test_profile_api.py` | |
| HU-07 | `apps/core/tests/test_rbac_api.py` | |
| HU-13 | `apps/advisories/tests/test_config_api.py`, `apps/advisories/tests/test_services.py` | |
| HU-14 | `apps/advisories/tests/test_booking_api.py`, `apps/advisories/tests/test_concurrency.py` | |
| HU-15 | `apps/advisories/tests/test_agenda_api.py` | |
| HU-16 | `apps/spaces/tests/test_spaces_api.py` | |
| HU-17 | `apps/spaces/tests/test_availability.py`, `apps/spaces/tests/test_availability_api.py` | |
| HU-18 | `apps/spaces/tests/test_reservation_api.py`, `apps/spaces/tests/test_services.py` | |
| HU-19 | `apps/spaces/tests/test_reservation_management_api.py`, `apps/spaces/tests/test_e2e_demo.py` | |
| HU-20 | `apps/spaces/tests/test_blocks_api.py`, `apps/spaces/tests/test_cancellation.py` | |
| HU-21, HU-22 | `apps/tablets/tests/test_inventory_and_request_api.py`, `apps/tablets/tests/test_concurrency.py` | |
| HU-23, HU-24 | `apps/tablets/tests/test_delivery_and_overdue_api.py`, `apps/tablets/tests/test_services.py` | |
| HU-27 | `apps/notifications/tests/test_notify.py`, `apps/notifications/tests/test_send_reminders.py`, `apps/notifications/tests/test_templates_api.py` | |
| HU-28 | `apps/system_config/tests/test_config_api.py`, `apps/system_config/tests/test_business_days.py` | |
