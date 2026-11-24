"""Serializers for installation requests/jobs and DeviceCommand APIs."""

from __future__ import annotations

from rest_framework import serializers


class InstallationRequestCreateSerializer(serializers.Serializer):
    requested_slot_count = serializers.IntegerField(min_value=1, max_value=500, default=1)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class InstallationRequestOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    org_id = serializers.UUIDField()
    requested_by_id = serializers.IntegerField()
    requested_slot_count = serializers.IntegerField()
    notes = serializers.CharField(allow_null=True)
    status = serializers.CharField()
    rejection_reason = serializers.CharField(allow_null=True)
    reviewed_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)


class InstallationReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["approve", "reject"])
    installer_id = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class InstallationJobOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    org_id = serializers.UUIDField()
    request_id = serializers.IntegerField(allow_null=True)
    assigned_installer_id = serializers.IntegerField()
    status = serializers.CharField()
    slots_bound_count = serializers.IntegerField()
    notes = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)


class InstallerSessionResponseSerializer(serializers.Serializer):
    access_token = serializers.CharField()
    org_id = serializers.UUIDField()
    job_id = serializers.IntegerField()
    expires_in_sec = serializers.IntegerField()


class InstallerBindRequestSerializer(serializers.Serializer):
    unit_id = serializers.CharField(max_length=100)
    claim_code = serializers.CharField(max_length=100)
    slot_id = serializers.IntegerField(required=False, allow_null=True)
    slot_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    group_id = serializers.IntegerField(required=False, allow_null=True)
    location_note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class InstallerBindResponseSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    unit_id = serializers.CharField()
    provisioning_status = serializers.CharField()
    desired_config_published = serializers.BooleanField()


class InstallerSubmitRequestSerializer(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class DeviceCommandIssueSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["DIAG", "REBOOT", "REFRESH_CFG", "SET_ROC"])
    params = serializers.DictField(required=False, default=dict)
    ttl_sec = serializers.IntegerField(min_value=30, max_value=3600, required=False)


class DeviceCommandOutSerializer(serializers.Serializer):
    command_id = serializers.UUIDField()
    slot_id = serializers.IntegerField()
    unit_id = serializers.CharField()
    action = serializers.CharField()
    params = serializers.DictField()
    status = serializers.CharField()
    result = serializers.DictField(allow_null=True)
    error_detail = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)
    ack_at = serializers.DateTimeField(allow_null=True)
    completed_at = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField()
