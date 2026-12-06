package com.supa.mobile.notifications

import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import com.supa.mobile.R
import com.supa.mobile.auth.AuthStateStore
import com.supa.mobile.data.SupaApiClient
import com.supa.mobile.data.PushDeviceRegistrationDto
import com.supa.mobile.BuildConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import android.provider.Settings

class SupaFirebaseMessagingService : FirebaseMessagingService() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        val accessToken = AuthStateStore(applicationContext).read()?.accessToken ?: return
        serviceScope.launch {
            runCatching {
                SupaApiClient({ accessToken }, { null }).create().registerPushToken(
                    PushDeviceRegistrationDto(
                        token = token,
                        platform = "android",
                        device_id = Settings.Secure.getString(
                            contentResolver,
                            Settings.Secure.ANDROID_ID
                        ).orEmpty()
                    )
                )
            }
        }
    }

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        val title = message.notification?.title ?: message.data["title"] ?: "Informasi SUPA"
        val body = message.notification?.body ?: message.data["body"] ?: return
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "SUPA", NotificationManager.IMPORTANCE_DEFAULT)
            )
        }
        val notification = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setAutoCancel(true)
            .build()
        runCatching { NotificationManagerCompat.from(this).notify(message.messageId?.hashCode() ?: 0, notification) }
    }

    private companion object {
        const val CHANNEL_ID = "supa_updates"
    }
}
