from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header

from .models import User


class ApiKeyAuthentication(BaseAuthentication):
    keyword = 'ApiKey'

    def authenticate(self, request):
        auth = get_authorization_header(request).split()
        if not auth:
            return None

        if auth[0].decode('utf-8') != self.keyword:
            return None

        if len(auth) != 2:
            raise exceptions.AuthenticationFailed('Invalid API key header format.')

        try:
            raw_key = auth[1].decode('utf-8').strip()
        except UnicodeDecodeError:
            raise exceptions.AuthenticationFailed('Invalid API key.')

        if not raw_key:
            raise exceptions.AuthenticationFailed('Invalid API key.')

        prefix = User.build_api_key_prefix(raw_key)
        candidates = User.objects.filter(api_key_prefix=prefix, is_active=True)
        for user in candidates:
            if user.verify_api_key(raw_key):
                return (user, None)

        raise exceptions.AuthenticationFailed('Invalid API key.')
