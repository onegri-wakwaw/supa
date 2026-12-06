import uuid
from django.db import models
from django.utils import timezone
from .identity import User
from .tenants import Tenant

class AuditEvent(models.Model):

