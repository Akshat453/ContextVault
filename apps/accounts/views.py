from django.contrib.auth import get_user_model
from rest_framework import generics, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .permissions import IsAdminManagedUserAccess
from .serializers import (
    ApiKeyRotateSerializer,
    CustomTokenObtainPairSerializer,
    LogoutSerializer,
    UserCreateSerializer,
    UserListSerializer,
    UserProfileSerializer,
    UserUpdateSerializer,
)

User = get_user_model()


class LoginView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer


class RefreshView(TokenRefreshView):
    pass


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            refresh = RefreshToken(serializer.validated_data['refresh'])
            refresh.blacklist()
        except TokenError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({'message': 'Logged out successfully.'}, status=status.HTTP_200_OK)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserProfileSerializer(request.user).data, status=status.HTTP_200_OK)


class UserListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAdminManagedUserAccess]
    queryset = User.objects.all().order_by('id')

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return UserCreateSerializer
        return UserListSerializer


class UserDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = [IsAdminManagedUserAccess]
    queryset = User.objects.all().order_by('id')
    serializer_class = UserListSerializer
    lookup_url_kwarg = 'user_id'

    def get_serializer_class(self):
        if self.request.method in {'PATCH', 'PUT'}:
            return UserUpdateSerializer
        return UserListSerializer

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)


class RotateApiKeyView(APIView):
    permission_classes = [IsAdminManagedUserAccess]

    def post(self, request, user_id):
        user = generics.get_object_or_404(User, pk=user_id)
        raw_key = user.set_api_key()
        user.save(update_fields=['api_key_prefix', 'api_key_hash'])
        return Response(
            ApiKeyRotateSerializer({'api_key': raw_key, 'api_key_prefix': user.api_key_prefix}).data,
            status=status.HTTP_200_OK,
        )
