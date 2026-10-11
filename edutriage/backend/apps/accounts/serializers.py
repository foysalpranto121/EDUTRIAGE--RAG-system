from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import User


class UserSerializer(serializers.ModelSerializer):
    institution = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "email", "display_name", "role", "grade_level", "institution"]
        read_only_fields = fields

    def get_institution(self, obj) -> str | None:
        return obj.institution or None


class RegisterSerializer(serializers.ModelSerializer):
    """Public sign-up. New accounts are always students; other roles are set in the Django admin."""

    # Declared explicitly so duplicate emails get one clear, case-insensitive check.
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    institution = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=200)

    class Meta:
        model = User
        fields = ["email", "password", "display_name", "grade_level", "institution"]
        extra_kwargs = {
            "display_name": {
                "required": True,
                "error_messages": {"required": "Enter your name.", "blank": "Enter your name."},
            }
        }

    def validate_email(self, value):
        email = User.objects.normalize_email(value)
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return email

    def validate(self, attrs):
        candidate = User(email=attrs["email"], display_name=attrs["display_name"])
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        attrs["institution"] = (attrs.get("institution") or "").strip()
        return attrs

    def create(self, validated_data):
        return User.objects.create_user(role=User.Role.STUDENT, **validated_data)

    def to_representation(self, instance):
        return UserSerializer(instance).data


class EmailTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Login with email + password; one message for every failure, so emails can't be probed."""

    def validate(self, attrs):
        try:
            return super().validate(attrs)
        except AuthenticationFailed as exc:
            raise AuthenticationFailed("Email or password is incorrect.", code="invalid_credentials") from exc
