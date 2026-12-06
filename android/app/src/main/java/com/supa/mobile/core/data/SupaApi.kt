package com.supa.mobile.core.data

import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.HTTP
import retrofit2.http.Header
import retrofit2.http.POST

data class PushDeviceRegistrationDto(
    val token: String,
    val platform: String = "android",
    val device_id: String = ""
)

data class PushDeviceRegistrationResult(val id: String, val active: Boolean)
data class PushDeviceRevocationDto(val token: String)
data class PushDeviceRevocationResult(val revoked: Boolean)

interface SupaApi {
    @GET("api/v1/me/")
    suspend fun me(): Map<String, Any?>

    @GET("api/v1/tenants/")
    suspend fun tenants(): PageDto<MembershipDto>

    @GET("api/v1/tenant/modules/")
    suspend fun modules(@Header("X-Tenant-Slug") tenantSlug: String): PageDto<EntitlementDto>

    @POST("api/v1/devices/push-token/")
    suspend fun registerPushToken(@Body body: PushDeviceRegistrationDto): PushDeviceRegistrationResult

    @HTTP(method = "DELETE", path = "api/v1/devices/push-token/", hasBody = true)
    suspend fun revokePushToken(@Body body: PushDeviceRevocationDto): PushDeviceRevocationResult
}
