package com.supa.mobile.core.data

data class TenantDto(val id: Long, val name: String, val slug: String, val status: String)
data class MembershipDto(val id: Long, val tenant: TenantDto, val role: String, val status: String)
data class ModuleDto(
    val key: String,
    val name: String,
    val description: String?,
    val version: String,
    val status: String,
    val manifest: Map<String, Any>?
)
data class EntitlementDto(val module: ModuleDto, val status: String)
data class PageDto<T>(
    val count: Int,
    val next: String?,
    val previous: String?,
    val results: List<T>
)
