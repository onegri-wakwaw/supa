import uuid
from django.db import models
from .identity import User

class PushPlatform(models.TextChoices):
    ANDROID = "android", "Android"
    IOS = "ios", "iOS"
    WEB = "web", "Web"


class PushDevice(models.Model):
    """A globally scoped push endpoint owned by one authenticated SUPA identity."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="push_devices")
    platform = models.CharField(max_length=12, choices=PushPlatform.choices, default=PushPlatform.ANDROID)
    token = models.CharField(max_length=4096)
    token_hash = models.CharField(max_length=64, unique=True)
    device_id = models.CharField(max_length=160, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=("user", "is_active"), name="ix_pushdev_user_active")]

    def __str__(self):
        return f"{self.platform} push device for {self.user_id}"
