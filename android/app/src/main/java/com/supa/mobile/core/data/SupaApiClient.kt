package com.supa.mobile.core.data

import com.supa.mobile.BuildConfig
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory

class SupaApiClient(
    private val accessToken: () -> String?,
    private val tenantSlug: () -> String?
) {
    fun create(): SupaApi {
        val baseUrl = BuildConfig.SUPA_API_BASE_URL
        require(baseUrl.startsWith("https://")) { "SUPA API base URL must use HTTPS." }
        val interceptor = Interceptor { chain ->
            val request = chain.request().newBuilder().apply {
                accessToken()?.takeIf(String::isNotBlank)?.let { header("Authorization", "Bearer $it") }
                tenantSlug()?.takeIf(String::isNotBlank)?.let { header("X-Tenant-Slug", it) }
            }.build()
            chain.proceed(request)
        }
        val client = OkHttpClient.Builder().addInterceptor(interceptor).build()
        return Retrofit.Builder().baseUrl(baseUrl).client(client)
            .addConverterFactory(GsonConverterFactory.create()).build()
            .create(SupaApi::class.java)
    }
}
