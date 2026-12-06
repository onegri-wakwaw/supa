package com.supa.mobile.core.auth

import android.app.Activity
import android.app.PendingIntent
import android.content.Intent
import android.net.Uri
import com.supa.mobile.BuildConfig
import com.supa.mobile.MainActivity
import net.openid.appauth.AuthorizationException
import net.openid.appauth.AuthorizationRequest
import net.openid.appauth.AuthorizationResponse
import net.openid.appauth.AuthorizationService
import net.openid.appauth.AuthorizationServiceConfiguration
import net.openid.appauth.ResponseTypeValues

class OidcAuthManager(private val activity: Activity, private val store: AuthStateStore) {
    private val service = AuthorizationService(activity)

    fun isConfigured(): Boolean =
        BuildConfig.SUPA_OIDC_DISCOVERY_URL.isNotBlank() &&
            BuildConfig.SUPA_OIDC_CLIENT_ID.isNotBlank()

    fun beginLogin(onError: (String) -> Unit) {
        if (!isConfigured()) {
            onError("Penyedia OIDC belum dikonfigurasi.")
            return
        }
        AuthorizationServiceConfiguration.fetchFromUrl(
            Uri.parse(BuildConfig.SUPA_OIDC_DISCOVERY_URL)
        ) { configuration, exception ->
            if (configuration == null) {
                onError(exception?.localizedMessage ?: "Konfigurasi OIDC tidak dapat dimuat.")
                return@fetchFromUrl
            }
            val request = AuthorizationRequest.Builder(
                configuration,
                BuildConfig.SUPA_OIDC_CLIENT_ID,
                ResponseTypeValues.CODE,
                Uri.parse(BuildConfig.SUPA_REDIRECT_URI)
            ).setScope("openid profile email offline_access").build()

            val completed = PendingIntent.getActivity(
                activity,
                1001,
                Intent(activity, MainActivity::class.java).setAction(ACTION_AUTH_COMPLETE),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
            )
            val canceled = PendingIntent.getActivity(
                activity,
                1002,
                Intent(activity, MainActivity::class.java).setAction(ACTION_AUTH_CANCEL),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
            )
            service.performAuthorizationRequest(request, completed, canceled)
        }
    }

    fun handleAuthorizationResult(intent: Intent, onComplete: (Boolean, String?) -> Unit) {
        val response = AuthorizationResponse.fromIntent(intent)
        val exception = AuthorizationException.fromIntent(intent)
        if (response == null) {
            onComplete(false, exception?.localizedMessage ?: "Autentikasi dibatalkan.")
            return
        }
        val state = net.openid.appauth.AuthState(response.request.configuration)
        state.update(response, exception)
        service.performTokenRequest(response.createTokenExchangeRequest()) { tokenResponse, tokenException ->
            state.update(tokenResponse, tokenException)
            if (tokenException == null && tokenResponse?.accessToken != null) {
                store.write(state)
                onComplete(true, null)
            } else {
                onComplete(false, tokenException?.localizedMessage ?: "Pertukaran token gagal.")
            }
        }
    }

    fun refreshIfNeeded(onComplete: (Boolean) -> Unit) {
        val state = store.read()
        if (state == null || !state.isAuthorized) {
            onComplete(false)
            return
        }
        state.performActionWithFreshTokens(service) { _, _, exception ->
            if (exception == null) store.write(state) else store.clear()
            onComplete(exception == null)
        }
    }

    fun accessToken(): String? = store.read()?.accessToken

    fun logout() = store.clear()

    fun dispose() = service.dispose()

    companion object {
        const val ACTION_AUTH_COMPLETE = "com.supa.mobile.AUTH_COMPLETE"
        const val ACTION_AUTH_CANCEL = "com.supa.mobile.AUTH_CANCEL"
    }
}
