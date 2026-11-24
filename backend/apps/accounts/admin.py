"""Django Admin registration for Parsense accounts."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as AuthUserAdmin

from apps.accounts.models import User
from apps.common.admin_support import BypassRLSModelAdmin, register_app_models


@admin.register(User)
class UserAdmin(BypassRLSModelAdmin, AuthUserAdmin):
    list_display = (
        "username",
        "email",
        "phone_number",
        "is_staff",
        "is_superuser",
        "is_platform_staff",
        "staff_role",
        "is_active",
    )
    list_filter = ("is_staff", "is_superuser", "is_platform_staff", "staff_role", "is_active")
    fieldsets = AuthUserAdmin.fieldsets + (
        ("Contact & Platform", {"fields": ("phone_number", "is_platform_staff", "staff_role")}),
    )
    add_fieldsets = AuthUserAdmin.add_fieldsets + (
        ("Contact & Platform", {"fields": ("phone_number", "is_platform_staff", "staff_role")}),
    )


register_app_models("accounts", skip=(User,))
