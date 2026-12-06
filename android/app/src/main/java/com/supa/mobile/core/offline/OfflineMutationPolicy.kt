package com.supa.mobile.core.offline

interface OfflineMutationPolicy {
    fun isAllowed(method: String, path: String): Boolean
}

/** Default-deny. A module must explicitly register an offline-safe operation. */
class RegisteredOfflineMutationPolicy(
    private val allowedOperations: Set<Pair<String, String>> = emptySet()
) : OfflineMutationPolicy {
    override fun isAllowed(method: String, path: String): Boolean =
        (method.uppercase() to path) in allowedOperations
}
