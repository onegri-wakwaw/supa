package com.supa.mobile.core.offline

import java.util.UUID

class OfflineMutationQueue(
    private val dao: PendingMutationDao,
    private val policy: OfflineMutationPolicy,
    private val encryptPayload: (String) -> String,
    private val clock: () -> Long = System::currentTimeMillis
) {
    suspend fun enqueue(tenantSlug: String, method: String, path: String, jsonPayload: String): PendingMutation {
        require(tenantSlug.isNotBlank()) { "Tenant context is required." }
        require(path.startsWith("/api/v1/")) { "Only versioned API paths may be queued." }
        val normalizedMethod = method.uppercase()
        require(normalizedMethod in setOf("POST", "PUT", "PATCH", "DELETE")) {
            "Only state-changing methods may be queued."
        }
        require(policy.isAllowed(normalizedMethod, path)) {
            "This operation is not approved for offline execution."
        }
        val id = UUID.randomUUID().toString()
        val mutation = PendingMutation(
            mutationId = id,
            tenantSlug = tenantSlug,
            method = normalizedMethod,
            path = path,
            encryptedPayload = encryptPayload(jsonPayload),
            idempotencyKey = id,
            createdAtEpochMillis = clock()
        )
        dao.insert(mutation)
        return mutation
    }
}
