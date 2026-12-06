import uuid
from django.db import models
from django.utils import timezone
from .tenants import Tenant

class IdempotencyState(models.TextChoices):

class IdempotencyRecord(models.Model):

class OutboxEvent(models.Model):

class InboxMessage(models.Model):

