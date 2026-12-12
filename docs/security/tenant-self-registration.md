# Tenant self-registration: deployment and abuse controls

The public tenant registration flow is intentionally staged:

1. The applicant submits owner and business details.
2. SUPA creates an inactive account and sends a signed verification link.
3. The link expires after 24 hours. Verification enables login but does not grant tenant membership.
4. A Platform Admin reviews the application.
5. Approval creates a pending tenant and an invited Tenant Admin membership.
6. Workspace access begins only after a Platform Admin activates that tenant.

## Required production configuration

Set these values through the deployment secret/environment manager, not in Git:

- `DJANGO_SECRET_KEY`: unique, high-entropy secret.
- `DJANGO_ALLOWED_HOSTS`: exact public hostnames.
- `SUPA_PUBLIC_BASE_URL`: canonical HTTPS origin, for example `https://app.example.com`. Verification emails use this origin instead of the incoming request Host header.
- `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`.
- `DJANGO_EMAIL_HOST`, `DJANGO_EMAIL_PORT`, `DJANGO_EMAIL_HOST_USER`, `DJANGO_EMAIL_HOST_PASSWORD`.
- `DJANGO_EMAIL_USE_TLS=true` for submission ports using STARTTLS (commonly 587), or `DJANGO_EMAIL_USE_SSL=true` for implicit TLS (commonly 465), never both.
- `DJANGO_DEFAULT_FROM_EMAIL`: sender address authorized by the configured mail provider.
- `SUPA_REDIS_URL`: shared Redis URL for rate-limit state across application workers.

Local development uses Django's console email backend when `DJANGO_DEBUG=true`. Do not use the console backend in production. Keep SMTP credentials and Redis credentials outside the repository.

## Abuse controls

The public POST endpoint currently applies fixed-window limits of 10 submissions per source IP per hour and 5 per normalized email per hour. It also includes a honeypot field. Duplicate email submissions receive the same generic confirmation page as a new application, avoiding account-existence disclosure.

When Redis is configured, the limits are shared across workers. Without `SUPA_REDIS_URL`, Django uses process-local memory cache; that is suitable only for local development or a single process and is not a production multi-worker control. Put the app behind a correctly configured trusted reverse proxy so `REMOTE_ADDR` represents the real client address; do not blindly trust client-supplied forwarding headers.

These controls reduce basic automated abuse but are not a substitute for edge/WAF rate limiting, monitoring, email-provider quotas, or an operational abuse-response process. Consider CAPTCHA only if observed abuse justifies the added applicant friction.

## Operational verification

Before opening public registration:

1. Configure the canonical HTTPS URL and valid TLS certificate.
2. Configure SMTP credentials and verify sender-domain authentication (SPF, DKIM, and DMARC).
3. Configure shared Redis and verify the application can reach it.
4. Submit a test application using a controlled mailbox; verify delivery, link host, and 24-hour expiry.
5. Verify that an unverified account cannot log in, a verified applicant has no workspace, and a pending tenant grants no workspace access.
6. Verify the Platform Admin approval and tenant activation workflow.
7. Monitor SMTP failures, HTTP 429 responses, and registration queue age.
