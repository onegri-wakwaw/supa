package com.supa.mobile.core.offline

class RoomMutationStore(private val dao: PendingMutationDao) : MutationStore {
    override suspend fun pending(tenantSlug: String) = dao.pendingForTenant(tenantSlug)
    override suspend fun synced(id: String) = dao.markSynced(id)
    override suspend fun conflict(id: String) = dao.markConflict(id)
    override suspend fun failed(id: String) = dao.markFailed(id)
    override suspend fun retry(id: String) = dao.incrementAttempts(id)
}
