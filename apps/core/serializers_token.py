from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import AccessToken

from .models import User


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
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
