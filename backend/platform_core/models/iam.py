from django.db import models
from django.utils import timezone
from .identity import User
from .tenants import Tenant

class PlatformRole(models.TextChoices):

class UserPlatformRole(models.Model):

class MembershipStatus(models.TextChoices):

class TenantRole(models.TextChoices):

class Membership(models.Model):

