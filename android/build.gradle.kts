plugins {
    id("com.android.application") version "9.6.0" apply false
    // AGP 9.6 supplies built-in Kotlin; the Compose compiler plugin selects KGP 2.4.21.
    id("org.jetbrains.kotlin.plugin.compose") version "2.4.21" apply false
    id("com.google.devtools.ksp") version "2.3.15" apply false
}
