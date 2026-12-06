package com.supa.mobile

import android.app.Application
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import androidx.room.Room
import com.supa.mobile.core.offline.DeliveryResult
import com.supa.mobile.core.offline.MutationReplayEngine
import com.supa.mobile.core.offline.MutationStore
import com.supa.mobile.core.offline.MutationTransport
import com.supa.mobile.core.offline.OfflineMutationQueue
import com.supa.mobile.core.offline.RegisteredOfflineMutationPolicy
import com.supa.mobile.core.offline.RoomMutationStore
import com.supa.mobile.core.offline.SupaDatabase
import com.supa.mobile.core.security.EncryptedStringStore

class SupaApplication : Application() {
    lateinit var replayEngine: MutationReplayEngine
        private set
    lateinit var offlineMutationQueue: OfflineMutationQueue
        private set

    override fun onCreate() {
        super.onCreate()
        initializeFirebase()
        val database = Room.databaseBuilder(this, SupaDatabase::class.java, "supa-mobile.db").build()
        val dao = database.pendingMutationDao()
        val store: MutationStore = RoomMutationStore(dao)
        val payloadCipher = EncryptedStringStore(this, "supa_offline_payloads")
        offlineMutationQueue = OfflineMutationQueue(
            dao = dao,
            policy = RegisteredOfflineMutationPolicy(),
            encryptPayload = payloadCipher::encryptValue
        )
        // Safe placeholder: no mutation is sent until authenticated transport and API contracts exist.
        val transport = MutationTransport { DeliveryResult.RETRYABLE }
        replayEngine = MutationReplayEngine(store, transport)
    }

    private fun initializeFirebase() {
        if (FirebaseApp.getApps(this).isNotEmpty()) return
        val options = FirebaseOptions.Builder()
            .setApiKey(BuildConfig.SUPA_FIREBASE_API_KEY)
            .setApplicationId(BuildConfig.SUPA_FIREBASE_APP_ID)
            .setProjectId(BuildConfig.SUPA_FIREBASE_PROJECT_ID)
            .setGcmSenderId(BuildConfig.SUPA_FIREBASE_SENDER_ID)
            .build()
        if (
            BuildConfig.SUPA_FIREBASE_API_KEY.isNotBlank() &&
            BuildConfig.SUPA_FIREBASE_APP_ID.isNotBlank() &&
            BuildConfig.SUPA_FIREBASE_PROJECT_ID.isNotBlank() &&
            BuildConfig.SUPA_FIREBASE_SENDER_ID.isNotBlank()
        ) {
            FirebaseApp.initializeApp(this, options)
        }
    }
}
