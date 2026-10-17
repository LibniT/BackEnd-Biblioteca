"""Queue notifications. Sending the e-mails is HU-27; here they are only recorded."""

import logging

from apps.core.models import ServiceRequest, User

from .models import EventType, Notification, NotificationTemplate

logger = logging.getLogger(__name__)


def notify(
    event: str,
    user: User,
    context: dict | None = None,
    service_request: ServiceRequest | None = None,
) -> None:
    """Entry point for user notifications. Never raises to the caller.

    Until HU-27 it only validates `event` against EventType and logs. HU-27 will
    render the template picked by event + service_request.request_type and send
    the e-mail (e.g. a reservation created = EventType.REQUEST_CREATED + a
    SPACE_RESERVATION request).
    """
    try:
        if event not in EventType.values:
            logger.error("Unknown notification event %r for %s", event, user.email)
            return
        # shortcut: only logs until HU-27 sends the e-mails.
        logger.info(
            "Notification %s for %s (request %s): %s",
            event,
            user.email,
            service_request.pk if service_request else None,
            context or {},
        )
    except Exception:
        logger.exception(
            "Could not notify %r (user %r, request %r)",
            event,
            getattr(user, "pk", user),
            getattr(service_request, "pk", None),
        )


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
