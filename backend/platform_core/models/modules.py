from django.db import models
from django.utils import timezone
from .identity import User
from .tenants import Tenant

class ModuleStatus(models.TextChoices):

class ModuleManifest(models.Model):

class EntitlementStatus(models.TextChoices):

class TenantModuleEntitlement(models.Model):

class TenantOwnedModel(models.Model):

