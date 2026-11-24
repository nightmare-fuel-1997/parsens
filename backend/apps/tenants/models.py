"""Tenants — Organization root for Parsense multi-tenancy."""

import uuid

from django.db import models
from django.db.models.functions import Now


class Organization(models.Model):
    """Tenant root: organizations are created via controlled platform operations."""

    org_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    contact_email = models.EmailField(max_length=254, null=True, blank=True)
    contact_phone = models.CharField(max_length=20, null=True, blank=True)
    is_active = models.BooleanField(default=True, null=True)
    created_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "organizations"

    def __str__(self) -> str:
        return f"{self.name} ({self.org_id})"
