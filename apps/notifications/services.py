"""E-mail notifications built from the configured templates (RF-27 / HU-27)."""

import logging
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.utils import timezone

from apps.core.models import ServiceRequest, User
from apps.system_config.models import GeneralParameter

from .models import EventType, Notification, NotificationStatus, NotificationTemplate

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3


def notify(
    event: str,
    user: User,
    context: dict | None = None,
    service_request: ServiceRequest | None = None,
) -> Notification | None:
    """E-mail `user` the active template of `event` (an EventType value). Never raises.

    Returns the Notification, or None for an unknown event or an error (both logged).
    Without an active template the user still gets a generic notice in the bell
    (status NOT_SENT) and no e-mail goes out.

    Reservations, trainings, etc. share the generic events: the template for
    service_request.request_type wins over the generic one (empty type). Templates
    always get first_name, full_name, request_id and request_type; `context` adds
    or overrides variables. The e-mail goes out once the caller's transaction
    commits, so a rolled-back operation sends nothing.
    """
    try:
        if event not in EventType.values:
            logger.error("Unknown notification event %r for %s", event, user.email)
            return
        # Savepoint: a database error here must not break the caller's transaction.
        with transaction.atomic():
            request_type = service_request.request_type if service_request else ""
            template = (
                NotificationTemplate.objects.filter(
                    is_active=True, event_type=event, request_type__in=[request_type, ""]
                )
                .order_by("-request_type")
                .first()
            )
            if template is None:
                logger.warning(
                    "No active template for %s (%s): e-mail to %s not sent, bell notice only",
                    event,
                    request_type or "generic",
                    user.email,
                )
                return Notification.objects.create(
                    user=user,
                    service_request=service_request,
                    event_type=event,
                    recipient_email=user.email,
                    subject=EventType(event).label,
                    body=_generic_body(event, service_request),
                    status=NotificationStatus.NOT_SENT,
                )
            values = _SafeDict(
                {
                    "first_name": user.first_name,
                    "full_name": user.get_full_name(),
                    "request_id": service_request.pk if service_request else "",
                    "request_type": (
                        service_request.get_request_type_display() if service_request else ""
                    ),
                    **(context or {}),
                }
            )
            notification = Notification.objects.create(
                user=user,
                template=template,
                service_request=service_request,
                event_type=event,
                recipient_email=user.email,
                # A subject with line breaks is rejected by send_mail.
                subject=" ".join(_render(template.subject, values).split())[:255],
                body=_render(template.body, values),
            )
        transaction.on_commit(lambda: send_notification(notification))
        return notification
    except Exception:
        logger.exception(
            "Could not notify %r (user %r, request %r)",
            event,
            getattr(user, "pk", user),
            getattr(service_request, "pk", None),
        )
        return None


def _parameter(code: str) -> str:
    parameter = GeneralParameter.objects.filter(code=code).first()
    return parameter.value.strip() if parameter else ""


def _email(notification: Notification) -> EmailMessage:
    """The e-mail with the institutional parameters: the sender's name (the address stays
    DEFAULT_FROM_EMAIL, the one the SMTP server accepts), the reply-to address and the
    signature at the end of the body."""
    name = _parameter("email-sender-name")
    address = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
    sender = formataddr((name, address)) if name and address else None
    reply_to = _parameter("email-reply-to")
    signature = _parameter("email-signature")
    body = f"{notification.body}\n\n--\n{signature}" if signature else notification.body
    return EmailMessage(
        notification.subject,
        body,
        sender,
        [notification.recipient_email],
        reply_to=[reply_to] if reply_to else None,
    )


def send_notification(notification: Notification, tries: int = MAX_ATTEMPTS) -> None:
    """Send the e-mail, trying up to `tries` times now (HU-27, CA3).

    `attempts` keeps counting across calls (retry_failed_notifications tries once more
    per run). Every failure is kept in error_message; after the last try the
    notification stays FAILED. Never raises: it runs after the caller's commit.
    """
    for _ in range(tries):
        notification.attempts += 1
        try:
            _email(notification).send()
        # shortcut: immediate synchronous retries; move to a Celery task with backoff
        # if the SMTP server needs time to recover.
        except Exception as exc:
            notification.error_message = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "E-mail %s to %s failed (attempt %s): %s",
                notification.pk,
                notification.recipient_email,
                notification.attempts,
                notification.error_message,
            )
            continue
        notification.status = NotificationStatus.SENT
        notification.sent_at = timezone.now()
        break
    else:
        notification.status = NotificationStatus.FAILED
        logger.error(
            "E-mail %s to %s failed after %s attempts",
            notification.pk,
            notification.recipient_email,
            notification.attempts,
        )
    try:
        notification.save(
            update_fields=["status", "attempts", "sent_at", "error_message", "updated_at"]
        )
    except Exception:
        logger.exception(
            "Notification %s: status %s after %s attempts was not saved",
            notification.pk,
            notification.status,
            notification.attempts,
        )


def _generic_body(event: str, service_request: ServiceRequest | None) -> str:
    if service_request is None:
        return f"{EventType(event).label}."
    # Neutral wording: staff notices (overdue loans) are about someone else's request.
    return (
        f"Solicitud #{service_request.pk} ({service_request.get_request_type_display()}): "
        f"{service_request.get_status_display()}."
    )


class _SafeDict(dict):
    """Leave unknown {placeholders} as they are instead of failing."""

    def __missing__(self, key):
        return "{" + key + "}"


def _render(text: str, values: dict) -> str:
    try:
        return text.format_map(values)
    except (ValueError, IndexError, AttributeError, KeyError, TypeError):
        # A template with stray braces is sent as written rather than lost.
        logger.warning("Template with broken placeholders sent as written: %r", text)
        return text
