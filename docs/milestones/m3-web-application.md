# M3 — Web Application Foundation

## Scope delivered

M3 adds a server-rendered Django web application. The original styling-only Bootstrap setup has since been migrated to a build-time Tailwind CSS toolchain under ADR-022; Node.js is not a runtime dependency.

### Authentication shell
- Django session authentication provides the web login/logout flow.
- Login form uses the existing email-based custom user model.
- Logout is POST-only and protected by Django CSRF middleware.
- Anonymous users are redirected to the login screen.

### Tenant workspace lifecycle
- Browser workspace selection is stored as a session slug, never trusted as authorization.
- Every request re-resolves the active tenant and validates the user's active membership.
- Platform administrators may select an active tenant without a tenant membership; this does not grant database-wide RLS bypass.
- Revoked membership, suspended tenant, or deleted tenant clears the stale browser selection.
- Tenant switching is a POST operation protected by CSRF.
- API clients continue to use the explicit X-Tenant-Slug header; API tenant context is not silently inherited from browser session state.

### Permission- and entitlement-aware shell
- Middleware preloads the validated membership and enabled, installed module entitlements inside the tenant database scope.
- Navigation is rendered only for enabled modules and manifest entries whose role list permits the current membership.
- Module manifest navigation uses Django URL names, resolved server-side.
- Platform console is separately protected by the platform administrator role.
- Hiding a navigation item is not route authorization. The reusable `require_tenant_module` decorator protects server-rendered module views using middleware-validated tenant entitlement and optional tenant-role restrictions; API endpoints continue to enforce their own DRF permissions.

### Extensible settings
- A central workspace settings page discovers settings entries from enabled module manifests.
- Each module can register settings labels, descriptions, and Django URL names.
- Uninstalled/disabled modules are not included.
- No production workflow or business module is rebuilt as part of M3.

### Desktop/mobile presentation
- Django Templates, Tailwind CSS v4 CLI (build-only), and the LumaFold design system.
- Desktop uses a navigation rail and command strip; tablet reflows the workspace grid; small screens use a compact bottom dock and stacked content.
- Light/dark themes use semantic CSS variables; user choice is persisted and the initial default follows system preference.
- Forms use semantic HTML, labels, POST, and CSRF tokens; the shell does not require JavaScript for core navigation.

## Routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/` | Route to login, workspace selector, or dashboard |
| GET/POST | `/app/login/` | Session login |
| POST | `/app/logout/` | Session logout |
| GET | `/app/` | Active tenant dashboard |
| GET/POST | `/app/tenants/switch/` | List and select an authorized tenant |
| POST | `/app/tenants/clear/` | Clear selected tenant |
| GET | `/app/settings/` | Module-provided workspace settings index |
| GET | `/app/platform/` | Platform-admin console |

## Manifest contract

A platform-managed module may publish navigation and settings metadata:

```json
{
  "navigation": [
    {
      "label": "Persediaan",
      "url_name": "inventory:dashboard",
      "roles": ["tenant_admin", "manager"]
    }
  ],
  "settings": [
    {
      "label": "Lokasi gudang",
      "description": "Kelola lokasi penyimpanan.",
      "url_name": "inventory:settings"
    }
  ]
}
```

Only URL names that resolve in the installed Django URL configuration are rendered. Module manifest data is trusted platform-managed metadata, not tenant-provided executable code.

## Verification

CI runs the existing platform-core tests and the webapp view tests. Coverage includes login page and authentication, active membership filtering, tenant selection authorization, platform-admin selection, stale/revoked session cleanup, enabled-vs-disabled module navigation, role-filtered navigation, settings registry, and platform-console access control.

## Deliberate limits

- Django session authentication is the web baseline; OAuth2/OIDC Authorization Code with PKCE, MFA, password recovery, invitation delivery, and identity-provider integration remain future work.
- No self-service registration or customer/supplier portals are introduced.
- The settings index is an extension point; module-specific settings pages belong to their owning modules.
- The platform console is a read-only summary; privileged lifecycle actions remain in the existing platform services/API until a dedicated administration workflow is scoped.
- Business modules, production lifecycle, and cultivation workflows are outside M3.
- The original M3 Bootstrap CSS baseline is superseded by ADR-022 and the LumaFold/Tailwind CSS v4 migration; Node.js is build-only, not required in production runtime.
