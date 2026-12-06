# Android features

Feature-owned user workflows live under `com.supa.mobile.feature`. The QR scanner is the first extracted feature at `feature/scanner`.

Future buyer, supplier, producer, inventory, and production experiences should live in their own feature packages. Features may depend on core abstractions; core must not depend on feature implementations. Keep authorization and tenant ownership decisions on the backend.
