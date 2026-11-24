"""Print daily telemetry/alert reconciliation summary across one or all orgs."""

from __future__ import annotations

import json
from datetime import date

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.monitoring.ops_services import daily_reconciliation
from apps.tenants.context import admin_alias, tenant_context
from apps.tenants.models import Organization


class Command(BaseCommand):
    help = "Run daily reconciliation across organizations."

    def add_arguments(self, parser):
        parser.add_argument("--day", default=None, help="Target date YYYY-MM-DD (default: today)")
        parser.add_argument("--org-id", default=None, help="Optional single organization UUID")

    def handle(self, *args, **options):
        day = date.fromisoformat(options["day"]) if options["day"] else timezone.now().date()
        qs = Organization.objects.using(admin_alias()).order_by("created_at")
        if options["org_id"]:
            qs = qs.filter(org_id=options["org_id"])
        reports = []
        for org in qs:
            with tenant_context(org.org_id):
                reports.append(daily_reconciliation(str(org.org_id), target_day=day))
        self.stdout.write(json.dumps(reports, indent=2))
