package com.supa.mobile

import android.app.Application
import androidx.room.Room
import com.supa.mobile.offline.DeliveryResult
import com.supa.mobile.offline.MutationReplayEngine
import com.supa.mobile.offline.MutationStore
import com.supa.mobile.offline.MutationTransport
import com.supa.mobile.offline.OfflineMutationQueue
import com.supa.mobile.offline.RegisteredOfflineMutationPolicy
import com.supa.mobile.offline.RoomMutationStore
import com.supa.mobile.offline.SupaDatabase
import com.supa.mobile.security.EncryptedStringStore

class SupaApplication : Application() {
    lateinit var replayEngine: MutationReplayEngine
        private set
    lateinit var offlineMutationQueue: OfflineMutationQueue
        private set

    override fun onCreate() {
        super.onCreate()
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
}
