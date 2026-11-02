"""Close the requests whose time already passed, so nobody has to do it by hand.

- Space reservation: approved and over → Finalizada; still pending at its start →
  Cancelada, with an e-mail.
- Tablet loan: reserved and its block ended without a delivery → Cancelada, with an
  e-mail.
- Advisory: booked and over without a record → Finalizada; the facilitator can still
  record the real result.

Meant to run every hour (cron or Celery beat), like send_reminders; see the README.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.advisories.services import close_unrecorded_appointments
from apps.spaces.services import close_past_reservations
from apps.tablets.services import close_unclaimed_loans


class Command(BaseCommand):
    help = "Cierra reservas, préstamos y asesorías cuyo tiempo ya pasó."

    def handle(self, *args, **options):
        completed, expired, failed_spaces = close_past_reservations()
        unclaimed, failed_tablets = close_unclaimed_loans()
        unrecorded, failed_advisories = close_unrecorded_appointments()
        self.stdout.write(
            f"Reservas finalizadas: {completed}. Reservas canceladas sin aprobar: {expired}.\n"
            f"Préstamos cancelados sin recoger: {unclaimed}.\n"
            f"Asesorías finalizadas sin registro: {unrecorded}."
        )
        failed = failed_spaces + failed_tablets + failed_advisories
        if failed:
            # Non-zero exit, so cron or Celery report it; details are in the log.
            raise CommandError(f"{failed} solicitud(es) no se pudieron cerrar; revisa el log.")
