"""Queue notifications. Sending the e-mails is HU-27; here they are only recorded."""

from apps.core.models import ServiceRequest, User

from .models import Notification, NotificationTemplate


class _SafeDict(dict):
    """Leave unknown {placeholders} as they are instead of failing."""

    def __missing__(self, key):
        return "{" + key + "}"


def queue_notification(
    *,
    user: User,
    event_type: str,
    service_request: ServiceRequest | None,
    context: dict,
    default_subject: str,
    default_body: str,
) -> Notification:
    """Create a PENDING notification using the configured template, if there is one.

    A template for the specific request type wins over a generic one (empty type).
    """
    request_type = service_request.request_type if service_request else ""
    template = (
        NotificationTemplate.objects.filter(
            is_active=True, event_type=event_type, request_type__in=[request_type, ""]
        )
        .order_by("-request_type")
        .first()
    )
    subject = template.subject if template else default_subject
    body = template.body if template else default_body
    values = _SafeDict(context)
    return Notification.objects.create(
        user=user,
        template=template,
        service_request=service_request,
        recipient_email=user.email,
        subject=_render(subject, values),
        body=_render(body, values),
    )


def _render(text: str, values: dict) -> str:
    try:
        return text.format_map(values)
    except (ValueError, IndexError):
        # A template with stray braces is sent as written rather than lost.
        return text
