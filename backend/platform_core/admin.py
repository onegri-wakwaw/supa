from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .forms import SUPAUserChangeForm, SUPAUserCreationForm
from .models import (
    ExternalIdentity,
    Membership,
    ModuleManifest,
    PushDevice,
    Tenant,
    TenantModuleEntitlement,
    User,
    UserPlatformRole,
)


@admin.register(User)
class SUPAUserAdmin(UserAdmin):
    form = SUPAUserChangeForm
    add_form = SUPAUserCreationForm
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_active", "is_staff")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "password1", "password2")}),)
    search_fields = ("email",)


admin.site.register((
    Tenant,
    Membership,
    UserPlatformRole,
    ModuleManifest,
    TenantModuleEntitlement,
    ExternalIdentity,
    PushDevice,
))
