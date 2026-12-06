package com.supa.mobile.core.auth

import android.content.Context
import net.openid.appauth.AuthState
import com.supa.mobile.core.security.EncryptedStringStore

class AuthStateStore(context: Context) {
    private val storage = EncryptedStringStore(context, "supa_auth")

    fun read(): AuthState? = storage.read(KEY)?.let {
        runCatching { AuthState.jsonDeserialize(it) }.getOrNull()
    }

    fun write(state: AuthState) = storage.write(KEY, state.jsonSerialize().toString())

    fun clear() = storage.clear(KEY)

    private companion object {
        const val KEY = "auth_state"
    }
}
