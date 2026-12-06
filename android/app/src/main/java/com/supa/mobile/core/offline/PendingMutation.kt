package com.supa.mobile.core.offline

import androidx.room.Entity
import androidx.room.PrimaryKey

@Entity(tableName = "pending_mutations")
data class PendingMutation(
    @PrimaryKey val mutationId: String,
    val tenantSlug: String,
    val method: String,
    val path: String,
    val encryptedPayload: String,
    val idempotencyKey: String,
    val createdAtEpochMillis: Long,
    val attemptCount: Int = 0,
    val state: String = STATE_PENDING
) {
    companion object {
        const val STATE_PENDING = "pending"
        const val STATE_CONFLICT = "conflict"
        const val STATE_FAILED = "failed"
        const val STATE_SYNCED = "synced"
    }
}
