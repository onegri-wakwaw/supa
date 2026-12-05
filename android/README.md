# Android

Native Android client, implemented in Kotlin.

Planned structure:
- app/: application composition and navigation.
- core/: networking, authentication, database, sync, design system, common utilities.
- feature/<feature>/: independently organized UI and state for shipped features.

Baseline: Jetpack Compose, ViewModel/StateFlow, repository/use-case boundaries, Retrofit/OkHttp, Room, WorkManager, Navigation Compose, and dependency injection.

The server controls tenant entitlements. Hidden navigation is not authorization. Offline mutations use stable client IDs and idempotency keys; sync and conflict behavior must be explicit.
