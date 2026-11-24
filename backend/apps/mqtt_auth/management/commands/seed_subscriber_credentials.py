"""Seed backend MQTT subscriber credentials + service DeviceUnit/SensorSlot rows."""

from __future__ import annotations

import uuid

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.devices.models import DeviceUnit, SensorSlot
from apps.mqtt_auth.models import MqttAclRule, MqttDeviceCredential
from apps.mqtt_auth.services import hash_password
from apps.tenants.context import admin_alias, tenant_context
from apps.tenants.models import Organization

PLATFORM_ORG_NAME = "Parsense Platform"

SUBSCRIBER_TOPICS = (
    "+/p/+/t",
    "+/p/+/live",
    "+/p/+/st",
    "d/+/rep",
    "d/+/ack",
)


class Command(BaseCommand):
    help = "Seed one subscriber service account cleanly into EMQX authn & ACL tables."

    def add_arguments(self, parser):
        parser.add_argument("--client-id", required=True, help="e.g. subscriber-01")
        parser.add_argument("--username", required=True, help="MQTT username (SUBSCRIBER_USERNAME)")
        parser.add_argument("--password", required=True, help="MQTT password (hashed with bcrypt)")
        parser.add_argument("--org-id", default=None, help="Platform org UUID (optional)")

    def handle(self, *args, **options):
        client_id = options["client_id"].strip()
        username = options["username"].strip()
        password = options["password"]
        if not client_id or not username or not password:
            raise CommandError("client-id, username and password are all required")

        alias = admin_alias()
        with transaction.atomic():
            if options["org_id"]:
                org = Organization.objects.using(alias).filter(org_id=options["org_id"]).first()
                if org is None:
                    raise CommandError(f"org {options['org_id']} not found")
            else:
                org = Organization.objects.using(alias).filter(name=PLATFORM_ORG_NAME).first()
                if org is None:
                    new_org_id = uuid.uuid4()
                    with tenant_context(new_org_id):
                        org = Organization.objects.create(org_id=new_org_id, name=PLATFORM_ORG_NAME)
                        self.stdout.write(f"created platform org {org.org_id}")

            unit, _ = DeviceUnit.objects.update_or_create(
                unit_id=client_id,
                defaults={
                    "hardware_id": f"infra:{client_id}",
                    "state": "BOUND",
                    "model": "INFRA-SUB",
                },
            )
            with tenant_context(org.org_id):
                SensorSlot.objects.update_or_create(
                    org=org,
                    name=client_id,
                    defaults={
                        "active_unit": unit,
                        "provisioning_status": "PROVISIONED",
                    },
                )

            MqttDeviceCredential.objects.update_or_create(
                device_id=client_id,
                defaults={
                    "username": username,
                    "password_hash": hash_password(password),
                    "is_active": True,
                    "pending_password_hash": None,
                    "pending_since": None,
                },
            )
            MqttAclRule.objects.filter(username=username).delete()
            for topic in SUBSCRIBER_TOPICS:
                MqttAclRule.objects.create(
                    username=username,
                    topic=topic,
                    permission="allow",
                    action="subscribe",
                )
        self.stdout.write(f"seeded subscriber credential '{username}' with {len(SUBSCRIBER_TOPICS)} ACLs")
