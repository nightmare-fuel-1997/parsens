"""System configuration — centralized tunable constants (org-less global table)."""

from django.db import models
from django.db.models.functions import Now
from django.utils import timezone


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

    def save(self, *args, **kwargs):
        self.updated_at = timezone.now()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            fields = set(update_fields)
            fields.add("updated_at")
            kwargs["update_fields"] = list(fields)
        super().save(*args, **kwargs)
        from apps.system_config.services import invalidate_config_cache

        invalidate_config_cache(self.key)

    def delete(self, *args, **kwargs):
        key = self.key
        res = super().delete(*args, **kwargs)
        from apps.system_config.services import invalidate_config_cache

        invalidate_config_cache(key)
        return res
