import pytest
from rest_framework.test import APIClient

from platform_core.models import PushDevice, User


@pytest.mark.django_db
def test_authenticated_user_can_register_and_refresh_push_device():
    user = User.objects.create_user(email="push-user@example.test", password="unused")
    client = APIClient()
    client.force_authenticate(user=user)

    response = client.post(
        "/api/v1/devices/push-token/",
        {"token": "fcm-device-token-1", "platform": "android", "device_id": "pixel-test"},
        format="json",
    )

    assert response.status_code == 200
    assert response.data["active"] is True
    assert PushDevice.objects.filter(user=user, token="fcm-device-token-1", is_active=True).count() == 1

    response = client.post(
        "/api/v1/devices/push-token/",
        {"token": "fcm-device-token-1", "platform": "android", "device_id": "pixel-test"},
        format="json",
    )
    assert response.status_code == 200
    assert PushDevice.objects.filter(user=user).count() == 1


@pytest.mark.django_db
def test_push_token_is_reassigned_to_current_user_and_cannot_be_revoked_by_previous_owner():
    previous_user = User.objects.create_user(email="previous@example.test", password="unused")
    current_user = User.objects.create_user(email="current@example.test", password="unused")
    token = "rotated-fcm-token"

    previous_client = APIClient()
    previous_client.force_authenticate(user=previous_user)
    previous_client.post(
        "/api/v1/devices/push-token/",
        {"token": token, "platform": "android"},
        format="json",
    )

    current_client = APIClient()
    current_client.force_authenticate(user=current_user)
    current_client.post(
        "/api/v1/devices/push-token/",
        {"token": token, "platform": "android"},
        format="json",
    )

    assert PushDevice.objects.get(token=token).user_id == current_user.pk
    response = previous_client.delete(
        "/api/v1/devices/push-token/",
        {"token": token},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["revoked"] is False
    assert PushDevice.objects.filter(token=token, user=current_user).exists()


@pytest.mark.django_db
def test_push_device_registration_requires_authentication():
    response = APIClient().post(
        "/api/v1/devices/push-token/",
        {"token": "anonymous-token", "platform": "android"},
        format="json",
    )
    assert response.status_code == 401
