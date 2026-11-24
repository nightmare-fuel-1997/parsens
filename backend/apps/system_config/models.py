"""System configuration — centralized tunable constants (org-less global table)."""

from django.db import models
from django.db.models.functions import Now


class SystemConfiguration(models.Model):
    key = models.CharField(max_length=100, primary_key=True)
    value = models.CharField(max_length=255)
    description = models.TextField(null=True, blank=True)
    updated_at = models.DateTimeField(null=True, db_default=Now())
    updated_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        db_table = "system_configuration"
