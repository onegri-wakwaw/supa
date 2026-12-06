package com.supa.mobile.core.data

import android.content.Context

class TenantSessionStore(context: Context) {
    private val preferences = context.getSharedPreferences("supa_workspace", Context.MODE_PRIVATE)
    fun selectedTenant(): String? = preferences.getString(KEY_TENANT, null)
    fun selectTenant(slug: String) { preferences.edit().putString(KEY_TENANT, slug).apply() }
    fun clear() { preferences.edit().remove(KEY_TENANT).apply() }

    private companion object { const val KEY_TENANT = "selected_tenant_slug" }
}
