"""Role-based permissions (plan §7.5). Admins pass every role check."""

from rest_framework.permissions import BasePermission


class RolePermission(BasePermission):
    roles: tuple[str, ...] = ()
    message = "You don't have access to this resource."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.has_role(*self.roles))


def role_required(*roles: str) -> type[RolePermission]:
    """Build a permission class that allows the given roles (and admins)."""
    return type(f"RoleRequired_{'_'.join(roles)}", (RolePermission,), {"roles": roles})
