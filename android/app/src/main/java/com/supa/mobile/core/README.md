# Android core

Reusable platform capabilities live under the `com.supa.mobile.core` package and matching source directories:

- `auth/`: OIDC authorization and encrypted auth state.
- `data/`: API DTOs, HTTP client, and tenant session persistence.
- `offline/`: Room queue, idempotency metadata, replay policy, and WorkManager scheduling.
- `security/`: encrypted local value storage.
- `notifications/`: push token registration and Firebase message handling.

Core must not depend on feature UI. The project remains a single Gradle application module; this is a source/package boundary, not an unnecessary multi-module Gradle split.
