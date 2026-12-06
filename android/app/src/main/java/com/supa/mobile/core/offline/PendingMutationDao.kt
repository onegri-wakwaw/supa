package com.supa.mobile.core.offline

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query

@Dao
interface PendingMutationDao {
    @Insert(onConflict = OnConflictStrategy.ABORT)
    suspend fun insert(mutation: PendingMutation)

    @Query("SELECT * FROM pending_mutations WHERE tenantSlug = :tenantSlug AND state = 'pending' ORDER BY createdAtEpochMillis")
    suspend fun pendingForTenant(tenantSlug: String): List<PendingMutation>

    @Query("UPDATE pending_mutations SET state = 'synced' WHERE mutationId = :id")
    suspend fun markSynced(id: String)

    @Query("UPDATE pending_mutations SET state = 'conflict' WHERE mutationId = :id")
    suspend fun markConflict(id: String)

    @Query("UPDATE pending_mutations SET state = 'failed' WHERE mutationId = :id")
    suspend fun markFailed(id: String)

    @Query("UPDATE pending_mutations SET attemptCount = attemptCount + 1 WHERE mutationId = :id")
    suspend fun incrementAttempts(id: String)
}
