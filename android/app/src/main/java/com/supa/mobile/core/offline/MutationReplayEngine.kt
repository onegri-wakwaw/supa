package com.supa.mobile.core.offline

interface MutationStore {
    suspend fun pending(tenantSlug: String): List<PendingMutation>
    suspend fun synced(id: String)
    suspend fun conflict(id: String)
    suspend fun failed(id: String)
    suspend fun retry(id: String)
}

enum class DeliveryResult { SUCCESS, CONFLICT, RETRYABLE, PERMANENT_FAILURE }

fun interface MutationTransport {
    suspend fun deliver(mutation: PendingMutation): DeliveryResult
}

class MutationReplayEngine(
    private val store: MutationStore,
    private val transport: MutationTransport
) {
    suspend fun replay(tenantSlug: String): ReplaySummary {
        var synced = 0
        var conflicts = 0
        var failed = 0
        var deferred = 0
        for (mutation in store.pending(tenantSlug)) {
            when (transport.deliver(mutation)) {
                DeliveryResult.SUCCESS -> {
                    store.synced(mutation.mutationId)
                    synced++
                }
                DeliveryResult.CONFLICT -> {
                    store.conflict(mutation.mutationId)
                    conflicts++
                }
                DeliveryResult.PERMANENT_FAILURE -> {
                    store.failed(mutation.mutationId)
                    failed++
                }
                DeliveryResult.RETRYABLE -> {
                    store.retry(mutation.mutationId)
                    deferred++
                    break
                }
            }
        }
        return ReplaySummary(synced, conflicts, failed, deferred)
    }
}

data class ReplaySummary(val synced: Int, val conflicts: Int, val failed: Int, val deferred: Int)
