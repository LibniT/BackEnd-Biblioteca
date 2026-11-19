"""Step 2 of 3: keep what each existing appointment says before slots are removed.

Its topic, modality, facilitator, date and hours come from its slot and schedule, and the
program and semester from the requester's profile. The booked slot was both the desired
and the assigned date. Reverse does nothing: 0006 cannot be undone either.
"""

from django.db import migrations


def copy(apps, schema_editor):
    AdvisoryAppointment = apps.get_model("advisories", "AdvisoryAppointment")
    appointments = AdvisoryAppointment.objects.select_related(
        "slot__schedule", "service_request__requester"
    )
    for appointment in appointments.iterator():
        slot, schedule = appointment.slot, appointment.slot.schedule
        requester = appointment.service_request.requester
        appointment.topic_id = schedule.topic_id
        appointment.modality = schedule.modality
        appointment.facilitator_id = schedule.facilitator_id
        appointment.desired_date = appointment.scheduled_date = slot.date
        appointment.desired_time = appointment.start_time = slot.start_time
        appointment.end_time = slot.end_time
        appointment.program = requester.program
        appointment.semester = requester.semester
        appointment.save()


class Migration(migrations.Migration):
    dependencies = [("advisories", "0004_appointment_request_fields")]

    operations = [migrations.RunPython(copy, migrations.RunPython.noop)]
