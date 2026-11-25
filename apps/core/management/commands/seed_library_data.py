"""Load the library's base data confirmed by the librarian. Safe to run again.

- Opening hours (table 2.4): Monday to Friday 7:00-21:00, Saturday 8:00-14:00. Only when
  no schedule is configured yet, so hours edited by the administrator are kept.
- Colombian holidays of this year and the next (or the years given with --years).
- The 5 advisory topics (table 2.2) and the 4 training lines (table 2.6), if missing.

    python manage.py seed_library_data
    python manage.py seed_library_data --years 2027 2028
"""

import datetime

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.advisories.models import AdvisoryTopic
from apps.system_config.holidays import colombian_holidays
from apps.system_config.models import AttentionSchedule, Holiday
from apps.trainings.models import TrainingLine

T = datetime.time
OPENING_HOURS = [(day, T(7), T(21)) for day in range(5)] + [(5, T(8), T(14))]
ADVISORY_TOPICS = [
    "Búsqueda en bases de datos",
    "Búsqueda de información de impacto (apoyo a la investigación)",
    "Gestores bibliográficos",
    "Normas APA y Turnitin",
    "Repositorio institucional (depósito de trabajos)",
]
GROUP = "grupal, de 20 a 25 personas."
TRAINING_LINES = [
    ("Normas APA 7ma edicion", f"Capacitación {GROUP}"),
    ("Búsqueda de información de impacto", f"Apoyo a la investigación; {GROUP}"),
    ("Gestores bibliográficos", f"Capacitación {GROUP}"),
    ("Repositorio institucional", f"Pasos para depositar los trabajos; {GROUP}"),
]


def _create_missing(model, rows) -> int:
    """Create each (name, description) whose name does not exist yet, ignoring case."""
    created = 0
    for name, description in rows:
        if not model.objects.filter(name__iexact=name).exists():
            model.objects.create(name=name, description=description)
            created += 1
    return created


class Command(BaseCommand):
    help = "Carga horario de atención, festivos, temas de asesoría y líneas de formación."

    def add_arguments(self, parser):
        parser.add_argument("--years", nargs="+", type=int, help="Años de los festivos.")

    @transaction.atomic
    def handle(self, *args, years=None, **options):
        this_year = timezone.localdate().year
        years = years or [this_year, this_year + 1]

        hours = 0
        if not AttentionSchedule.objects.exists():
            AttentionSchedule.objects.bulk_create(
                AttentionSchedule(day_of_week=day, opening_time=start, closing_time=end)
                for day, start, end in OPENING_HOURS
            )
            hours = len(OPENING_HOURS)

        holidays = sum(
            Holiday.objects.get_or_create(date=day, defaults={"name": name})[1]
            for year in years
            for day, name in colombian_holidays(year)
        )
        topics = _create_missing(AdvisoryTopic, [(name, "") for name in ADVISORY_TOPICS])
        lines = _create_missing(TrainingLine, TRAINING_LINES)
        self.stdout.write(
            f"Horarios de atención creados: {hours}. Festivos creados: {holidays} "
            f"({', '.join(map(str, years))}). Temas de asesoría creados: {topics}. "
            f"Líneas de formación creadas: {lines}."
        )
