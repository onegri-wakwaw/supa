package com.supa.mobile.data

import retrofit2.http.GET
import retrofit2.http.Header

interface SupaApi {
    @GET("api/v1/me/")
    suspend fun me(): Map<String, Any?>

    @GET("api/v1/tenants/")
    suspend fun tenants(): PageDto<MembershipDto>

    @GET("api/v1/tenant/modules/")
    suspend fun modules(@Header("X-Tenant-Slug") tenantSlug: String): PageDto<EntitlementDto>
}
