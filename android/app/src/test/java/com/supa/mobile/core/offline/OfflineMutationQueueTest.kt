package com.supa.mobile.core.offline

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class OfflineMutationQueueTest {
    private class FakeDao : PendingMutationDao {
        val items = mutableListOf<PendingMutation>()
        override suspend fun insert(mutation: PendingMutation) { items += mutation }
        override suspend fun pendingForTenant(tenantSlug: String) = items.filter { it.tenantSlug == tenantSlug }
        override suspend fun markSynced(id: String) = Unit
        override suspend fun markConflict(id: String) = Unit
        override suspend fun markFailed(id: String) = Unit
        override suspend fun incrementAttempts(id: String) = Unit
    }

    @Test
    fun unregisteredOperationIsRejectedByDefault() = runBlocking {
        val queue = OfflineMutationQueue(
            FakeDao(),
            RegisteredOfflineMutationPolicy(),
            { "encrypted:$it" }
        )
        try {
            queue.enqueue("tenant-a", "POST", "/api/v1/anything/", "{}")
            fail("Default policy must reject unregistered mutations.")
        } catch (expected: IllegalArgumentException) {
            assertTrue(expected.message.orEmpty().contains("not approved"))
        }
    }

    @Test
    fun registeredOperationGetsStableMutationAndIdempotencyIdentity() = runBlocking {
        val dao = FakeDao()
        val queue = OfflineMutationQueue(
            dao,
            RegisteredOfflineMutationPolicy(setOf("POST" to "/api/v1/drafts/")),
            { "encrypted:$it" },
            { 1234L }
        )
        val queued = queue.enqueue("tenant-a", "post", "/api/v1/drafts/", "{}")
        assertEquals(queued.mutationId, queued.idempotencyKey)
        assertEquals("encrypted:{}", queued.encryptedPayload)
        assertEquals(1234L, queued.createdAtEpochMillis)
        assertEquals(listOf(queued), dao.items)
    }
}
