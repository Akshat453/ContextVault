from rest_framework.permissions import BasePermission


class IsAdminRole(BasePermission):
    message = 'Admin access is required.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'admin')


class IsEditorOrAdminRole(BasePermission):
    message = 'Editor or admin access is required.'

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in {'admin', 'editor'}
        )


class IsAuthenticatedSearchUser(BasePermission):
    message = 'Authentication is required.'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class IsAdminManagedUserAccess(IsAdminRole):
    message = 'Only admins can manage users and roles.'


class IsAdminOrgConfigAccess(IsAdminRole):
    message = 'Only admins can configure organization settings.'

