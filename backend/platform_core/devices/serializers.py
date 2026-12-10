from rest_framework import serializers

from .models import (
    Device,
    DeviceAssignment,
    DeviceCapability,
    DeviceCredential,
    DeviceStatus,
    validate_json_object,
)


class RejectUnknownFieldsSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown_fields = set(data) - set(self.fields)
            if unknown_fields:
                raise serializers.ValidationError(
                    {field: "Unknown or disallowed field." for field in sorted(unknown_fields)}
                )
        return super().to_internal_value(data)


class DeviceRegistrationSerializer(RejectUnknownFieldsSerializer):
    device_identifier = serializers.CharField(max_length=160, trim_whitespace=True)
    device_type = serializers.CharField(max_length=80, trim_whitespace=True)
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    serial_number = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")
    metadata = serializers.JSONField(required=False, default=dict)

    def validate_metadata(self, value):
        try:
            validate_json_object(value)
        except Exception as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value


class DeviceMetadataUpdateSerializer(RejectUnknownFieldsSerializer):
    device_type = serializers.CharField(max_length=80, required=False, trim_whitespace=True)
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True, trim_whitespace=True)
    model = serializers.CharField(max_length=120, required=False, allow_blank=True, trim_whitespace=True)
    serial_number = serializers.CharField(max_length=160, required=False, allow_blank=True, trim_whitespace=True)
    metadata = serializers.JSONField(required=False)

    def validate_metadata(self, value):
        try:
            validate_json_object(value)
        except Exception as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("At least one allowed field must be supplied.")
        return attrs


class DeviceCredentialAttachSerializer(RejectUnknownFieldsSerializer):
    certificate_serial_number = serializers.CharField(max_length=160, trim_whitespace=True)
    certificate_fingerprint = serializers.RegexField(r"\A[0-9a-fA-F]{64}\Z")
    issuer_reference = serializers.CharField(max_length=512, trim_whitespace=True)
    valid_from = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()
    external_credential_reference = serializers.CharField(
        max_length=512, required=False, allow_blank=True, default="", write_only=True
    )

    def validate(self, attrs):
        if attrs["expires_at"] <= attrs["valid_from"]:
            raise serializers.ValidationError({"expires_at": "Must be later than valid_from."})
        return attrs


class DeviceCredentialActivateSerializer(RejectUnknownFieldsSerializer):
    intent_id = serializers.UUIDField()


class DeviceCapabilityUpdateSerializer(RejectUnknownFieldsSerializer):
    capability_version = serializers.CharField(max_length=40, trim_whitespace=True)
    configuration = serializers.JSONField(required=False, default=dict)

    def validate_configuration(self, value):
        try:
            validate_json_object(value)
        except Exception as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value


class DeviceReassignmentSerializer(RejectUnknownFieldsSerializer):
    previous_tenant_id = serializers.UUIDField()
    new_tenant_id = serializers.UUIDField()


class DeviceStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceStatus
        fields = (
            "connection_state",
            "last_seen_at",
            "last_heartbeat_at",
            "firmware_version",
            "health_metadata",
            "updated_at",
        )


class DeviceSerializer(serializers.ModelSerializer):
    current_status = DeviceStatusSerializer(source="status", read_only=True)

    class Meta:
        model = Device
        fields = (
            "id",
            "device_identifier",
            "device_type",
            "manufacturer",
            "model",
            "serial_number",
            "firmware_version",
            "metadata",
            "lifecycle_status",
            "current_status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class PlatformDeviceRegistrySerializer(DeviceSerializer):
    tenant_id = serializers.UUIDField(allow_null=True, read_only=True)
    last_assigned_tenant_id = serializers.UUIDField(allow_null=True, read_only=True)
    assignment_status = serializers.ChoiceField(
        choices=("active", "released"), allow_null=True, read_only=True
    )

    class Meta(DeviceSerializer.Meta):
        fields = DeviceSerializer.Meta.fields + (
            "tenant_id",
            "last_assigned_tenant_id",
            "assignment_status",
        )
        read_only_fields = fields


class DeviceAssignmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceAssignment
        fields = (
            "id",
            "device_id",
            "tenant_id",
            "assigned_at",
            "released_at",
            "status",
            "assigned_by_id",
            "released_by_id",
        )
        read_only_fields = fields


class DeviceCredentialSerializer(serializers.ModelSerializer):
    device_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = DeviceCredential
        fields = (
            "id",
            "device_id",
            "credential_type",
            "certificate_serial_number",
            "certificate_fingerprint",
            "issuer_reference",
            "valid_from",
            "expires_at",
            "revoked_at",
            "status",
            "created_at",
        )
        read_only_fields = fields


class DeviceCapabilitySerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceCapability
        fields = (
            "id",
            "capability_code",
            "capability_version",
            "configuration",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields
