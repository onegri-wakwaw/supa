# Android feature boundary

Feature-owned UI and workflows belong here (for example QR scanning, buyer, supplier, producer, inventory, and production experiences).

Features depend on core abstractions; core must not depend on feature implementations. Keep the current single Gradle application module until there is a demonstrated reason to extract independently buildable Gradle modules.
