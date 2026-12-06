plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.google.devtools.ksp")
}
android {
    namespace = "com.supa.mobile"
    compileSdk = 35
    defaultConfig {
        applicationId = "com.supa.mobile"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        manifestPlaceholders["appAuthRedirectScheme"] = "com.supa.mobile"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        val apiBaseUrl = providers.gradleProperty("SUPA_API_BASE_URL").orElse(providers.environmentVariable("SUPA_API_BASE_URL")).orElse("https://api.example.invalid/").get()
        val oidcDiscoveryUrl = providers.gradleProperty("SUPA_OIDC_DISCOVERY_URL").orElse(providers.environmentVariable("SUPA_OIDC_DISCOVERY_URL")).orElse("").get()
        val oidcClientId = providers.gradleProperty("SUPA_OIDC_CLIENT_ID").orElse(providers.environmentVariable("SUPA_OIDC_CLIENT_ID")).orElse("").get()
        val firebaseApiKey = providers.gradleProperty("SUPA_FIREBASE_API_KEY").orElse(providers.environmentVariable("SUPA_FIREBASE_API_KEY")).orElse("").get()
        val firebaseAppId = providers.gradleProperty("SUPA_FIREBASE_APP_ID").orElse(providers.environmentVariable("SUPA_FIREBASE_APP_ID")).orElse("").get()
        val firebaseProjectId = providers.gradleProperty("SUPA_FIREBASE_PROJECT_ID").orElse(providers.environmentVariable("SUPA_FIREBASE_PROJECT_ID")).orElse("").get()
        val firebaseSenderId = providers.gradleProperty("SUPA_FIREBASE_SENDER_ID").orElse(providers.environmentVariable("SUPA_FIREBASE_SENDER_ID")).orElse("").get()
        buildConfigField("String", "SUPA_API_BASE_URL", "\"$apiBaseUrl\"")
        buildConfigField("String", "SUPA_OIDC_DISCOVERY_URL", "\"$oidcDiscoveryUrl\"")
        buildConfigField("String", "SUPA_OIDC_CLIENT_ID", "\"$oidcClientId\"")
        buildConfigField("String", "SUPA_REDIRECT_URI", "\"com.supa.mobile:/oauth2redirect\"")
        buildConfigField("String", "SUPA_FIREBASE_API_KEY", "\"$firebaseApiKey\"")
        buildConfigField("String", "SUPA_FIREBASE_APP_ID", "\"$firebaseAppId\"")
        buildConfigField("String", "SUPA_FIREBASE_PROJECT_ID", "\"$firebaseProjectId\"")
        buildConfigField("String", "SUPA_FIREBASE_SENDER_ID", "\"$firebaseSenderId\"")
    }
    buildFeatures { compose = true; buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    packaging { resources.excludes += "/META-INF/{AL2.0,LGPL2.1}" }
}
dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2025.03.00")
    implementation(composeBom)
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.navigation:navigation-compose:2.8.9")
    implementation("net.openid:appauth:0.11.1")
    implementation("com.squareup.retrofit2:retrofit:2.11.0")
    implementation("com.squareup.retrofit2:converter-gson:2.11.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("androidx.room:room-runtime:2.7.1")
    implementation("androidx.room:room-ktx:2.7.1")
    ksp("androidx.room:room-compiler:2.7.1")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.10.1")
    implementation(platform("com.google.firebase:firebase-bom:33.12.0"))
    implementation("com.google.firebase:firebase-messaging")
    implementation("androidx.camera:camera-camera2:1.4.2")
    implementation("androidx.camera:camera-lifecycle:1.4.2")
    implementation("androidx.camera:camera-view:1.4.2")
    implementation("com.google.mlkit:barcode-scanning:17.3.0")
    debugImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.10.1")
}
