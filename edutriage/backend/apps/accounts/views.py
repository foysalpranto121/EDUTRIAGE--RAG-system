from rest_framework import generics
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenObtainPairView

from .serializers import EmailTokenObtainPairSerializer, RegisterSerializer, UserSerializer


class RegisterView(generics.CreateAPIView):
    """Create a student account. Log in afterwards with auth/token/."""

    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_scope = "auth"


class LoginView(TokenObtainPairView):
    """Exchange email + password for an access token (15 min) and a refresh token (7 days)."""

    serializer_class = EmailTokenObtainPairSerializer
    throttle_scope = "auth"


class MeView(generics.RetrieveAPIView):
    """The logged-in user and their role."""

    serializer_class = UserSerializer

    def get_object(self):
        return self.request.user
