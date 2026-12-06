package com.supa.mobile.core.offline

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test

class MutationReplayEngineTest {
    private class FakeStore(private val items: List<PendingMutation>) : MutationStore {
        val completed = mutableListOf<String>()
        val conflicts = mutableListOf<String>()
        val failedItems = mutableListOf<String>()
        val retried = mutableListOf<String>()
        override suspend fun pending(tenantSlug: String) =
            items.filter { it.tenantSlug == tenantSlug && it.state == PendingMutation.STATE_PENDING }
        override suspend fun synced(id: String) { completed += id }
        override suspend fun conflict(id: String) { conflicts += id }
        override suspend fun failed(id: String) { failedItems += id }
        override suspend fun retry(id: String) { retried += id }
    }

    private fun mutation(id: String, tenant: String = "tenant-a") = PendingMutation(
        mutationId = id, tenantSlug = tenant, method = "POST",
        path = "/api/v1/example/", encryptedPayload = "ciphertext",
        idempotencyKey = id, createdAtEpochMillis = id.hashCode().toLong()
    )

    @Test
    fun successfulDeliveryRetainsStableIdempotencyKey() = runBlocking {
        val store = FakeStore(listOf(mutation("mutation-1")))
        val keys = mutableListOf<String>()
        val engine = MutationReplayEngine(store) {
            keys += it.idempotencyKey
            DeliveryResult.SUCCESS
        }
        val summary = engine.replay("tenant-a")
        assertEquals(1, summary.synced)
        assertEquals(listOf("mutation-1"), keys)
        assertEquals(listOf("mutation-1"), store.completed)
    }

    @Test
    fun retryableDeliveryStopsLaterMutations() = runBlocking {
        val store = FakeStore(listOf(mutation("one"), mutation("two")))
        val attempted = mutableListOf<String>()
        val engine = MutationReplayEngine(store) {
            attempted += it.mutationId
            DeliveryResult.RETRYABLE
        }
        val summary = engine.replay("tenant-a")
        assertEquals(1, summary.deferred)
        assertEquals(listOf("one"), attempted)
        assertEquals(listOf("one"), store.retried)
    }

    @Test
    fun replayIsScopedToSelectedTenant() = runBlocking {
        val store = FakeStore(listOf(mutation("a", "tenant-a"), mutation("b", "tenant-b")))
        val attempted = mutableListOf<String>()
        MutationReplayEngine(store) {
            attempted += it.mutationId
            DeliveryResult.SUCCESS
        }.replay("tenant-a")
        assertEquals(listOf("a"), attempted)
    }

    @Test
    fun conflictIsNotTreatedAsSuccess() = runBlocking {
        val store = FakeStore(listOf(mutation("conflict")))
        val summary = MutationReplayEngine(store) { DeliveryResult.CONFLICT }.replay("tenant-a")
        assertEquals(1, summary.conflicts)
        assertEquals(listOf("conflict"), store.conflicts)
    }
}
