"""Django Admin registration for Parsense accounts."""

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as AuthUserAdmin

from apps.accounts.models import User
from apps.common.admin_support import BypassRLSModelAdmin, register_app_models


STAFF_ROLE_CHOICES = [
    ("", "--------- (بدون نقش کارکنان)"),
    ("admin", "admin — مدیر پلتفرم"),
    ("support", "support — پشتیبانی"),
    ("hardware", "hardware — سخت‌افزار"),
    ("installer", "installer — نصاب"),
]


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
        ("Contact & Platform", {"fields": ("email", "phone_number", "is_platform_staff", "staff_role")}),
    )

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.name == "staff_role":
            return forms.TypedChoiceField(
                label="Staff role",
                choices=STAFF_ROLE_CHOICES,
                required=False,
                empty_value=None,
                help_text="فقط برای حساب‌های کارکنان پلتفرم (is_platform_staff=True) انتخاب شود.",
            )
        return super().formfield_for_dbfield(db_field, request, **kwargs)


register_app_models("accounts", skip=(User,))
