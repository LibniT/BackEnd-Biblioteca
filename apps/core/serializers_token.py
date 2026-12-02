from rest_framework import exceptions
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.tokens import AccessToken

from .models import User

INVALID_CREDENTIALS_MESSAGE = "El correo o la contraseña no son correctos."
INACTIVE_ACCOUNT_MESSAGE = "Tu cuenta está desactivada. Comunícate con la biblioteca."
PENDING_ACCOUNT_MESSAGE = (
    "Tu solicitud de cuenta está en revisión. Podrás ingresar cuando la biblioteca la apruebe."
)
# simplejwt's Spanish catalog marks these as fuzzy, so they would come out in English.
SESSION_EXPIRED_MESSAGE = "Tu sesión expiró o no es válida. Inicia sesión de nuevo."


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    default_error_messages = {"no_active_account": INVALID_CREDENTIALS_MESSAGE}

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except exceptions.AuthenticationFailed:
            # Only someone who knows the password learns that the account is deactivated:
            # a wrong password stays a 401, so this does not reveal which accounts exist.
            user = User.objects.filter(email=attrs.get(self.username_field)).first()
            if user and not user.is_active and user.check_password(attrs.get("password")):
                pending = user.approved_at is None
                message = PENDING_ACCOUNT_MESSAGE if pending else INACTIVE_ACCOUNT_MESSAGE
                raise exceptions.PermissionDenied(message) from None
            raise

    @classmethod
    def get_token(cls, user: User) -> AccessToken:
        token = super().get_token(user)
        token["institutional_id"] = user.institutional_id
        token["user_type"] = user.user_type
        token["email"] = user.email
        token["is_superuser"] = user.is_superuser
        token["is_active"] = user.is_active

        # Roles (por código) y permisos del sistema RBAC, no los del User de Django.
        token["roles"] = sorted(user.get_role_codes())
        token["permissions"] = sorted(user.get_role_permission_codes())

        return token


class CustomTokenRefreshSerializer(TokenRefreshSerializer):
    default_error_messages = {"no_active_account": INACTIVE_ACCOUNT_MESSAGE}

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except TokenError:
            raise TokenError(SESSION_EXPIRED_MESSAGE) from None
