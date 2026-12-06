package com.supa.mobile.core.notifications

import android.content.Context
import android.provider.Settings
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import com.supa.mobile.core.data.PushDeviceRegistrationDto
import com.supa.mobile.core.data.PushDeviceRevocationDto
import com.supa.mobile.core.data.SupaApiClient
import kotlinx.coroutines.tasks.await

class PushTokenManager(private val context: Context) {
    fun isConfigured(): Boolean = FirebaseApp.getApps(context).isNotEmpty()

    suspend fun register(accessToken: String) {
        if (!isConfigured() || accessToken.isBlank()) return
        val token = FirebaseMessaging.getInstance().token.await()
        SupaApiClient({ accessToken }, { null }).create().registerPushToken(
            PushDeviceRegistrationDto(
                token = token,
                platform = "android",
                device_id = Settings.Secure.getString(
                    context.contentResolver,
                    Settings.Secure.ANDROID_ID
                ).orEmpty()
            )
        )
    }

    suspend fun revoke(accessToken: String) {
        if (!isConfigured() || accessToken.isBlank()) return
        val token = FirebaseMessaging.getInstance().token.await()
        SupaApiClient({ accessToken }, { null }).create().revokePushToken(
            PushDeviceRevocationDto(token)
        )
    }
}
