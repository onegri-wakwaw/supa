import uuid
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone

class UserManager(BaseUserManager):
    use_in_migrations = True
    def _create_user(self, email, password, **extra_fields):
        if not email: raise ValueError("Email is required")
        user = self.model(email=self.normalize_email(email).lower(), **extra_fields)
        user.set_password(password); user.save(using=self._db); return user
    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False); extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)
    def create_superuser(self, email, password, **extra_fields):
        extra_fields.setdefault("is_staff", True); extra_fields.setdefault("is_superuser", True)
        if not extra_fields["is_staff"] or not extra_fields["is_superuser"]: raise ValueError("Superuser requires staff and superuser flags")
        return self._create_user(email, password, **extra_fields)

class User(AbstractUser):
    username = None
    email = models.EmailField(unique=True)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    objects = UserManager()

class PlatformRole(models.TextChoices):
    PLATFORM_ADMIN = "platform_admin", "Platform administrator"
    PLATFORM_SUPPORT = "platform_support", "Platform support"

class UserPlatformRole(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="platform_roles")
    role = models.CharField(max_length=40, choices=PlatformRole.choices)
    granted_at = models.DateTimeField(default=timezone.now)
    granted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="platform_roles_granted")
    class Meta:
        constraints = [models.UniqueConstraint(fields=("user","role"), name="uq_user_platform_role")]

class TenantStatus(models.TextChoices):
    PENDING="pending","Pending approval"
    ACTIVE="active","Active"
    SUSPENDED="suspended","Suspended"
    CLOSED="closed","Closed"

class Tenant(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    name=models.CharField(max_length=180)
    slug=models.SlugField(max_length=80,unique=True)
    status=models.CharField(max_length=20,choices=TenantStatus.choices,default=TenantStatus.PENDING)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta: ordering=("name",)
    def __str__(self): return self.name

class MembershipStatus(models.TextChoices):
    INVITED="invited","Invited"
    ACTIVE="active","Active"
    SUSPENDED="suspended","Suspended"
    REMOVED="removed","Removed"

class TenantRole(models.TextChoices):
    TENANT_ADMIN="tenant_admin","Tenant administrator"
    MANAGER="manager","Manager"
    MEMBER="member","Member"

class Membership(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    tenant=models.ForeignKey(Tenant,on_delete=models.PROTECT,related_name="memberships")
    user=models.ForeignKey(User,on_delete=models.PROTECT,related_name="memberships")
    role=models.CharField(max_length=30,choices=TenantRole.choices,default=TenantRole.MEMBER)
    status=models.CharField(max_length=20,choices=MembershipStatus.choices,default=MembershipStatus.INVITED)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("tenant","user"),name="uq_tenant_user_membership")]
        indexes=[models.Index(fields=("user","status"),name="ix_membership_user_status")]

class ModuleStatus(models.TextChoices):
    AVAILABLE="available","Available"
    INSTALLED="installed","Installed"

class ModuleManifest(models.Model):
    key=models.SlugField(max_length=80,unique=True)
    name=models.CharField(max_length=120)
    description=models.TextField(blank=True)
    version=models.CharField(max_length=40)
    minimum_platform_version=models.CharField(max_length=40,blank=True)
    status=models.CharField(max_length=20,choices=ModuleStatus.choices,default=ModuleStatus.AVAILABLE)
    manifest=models.JSONField(default=dict)
    installed_at=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta: ordering=("key",)

class EntitlementStatus(models.TextChoices):
    ENABLED="enabled","Enabled"
    DISABLED="disabled","Disabled"
    SUSPENDED="suspended","Suspended"

class TenantModuleEntitlement(models.Model):
    tenant=models.ForeignKey(Tenant,on_delete=models.PROTECT,related_name="module_entitlements")
    module=models.ForeignKey(ModuleManifest,on_delete=models.PROTECT,related_name="tenant_entitlements")
    status=models.CharField(max_length=20,choices=EntitlementStatus.choices,default=EntitlementStatus.DISABLED)
    granted_at=models.DateTimeField(null=True,blank=True)
    granted_by=models.ForeignKey(User,null=True,blank=True,on_delete=models.SET_NULL)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=("tenant","module"),name="uq_tenant_module_entitlement")]
        indexes=[models.Index(fields=("tenant","status"),name="ix_entitlement_tenant_status")]
