package com.supa.mobile

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.supa.mobile.auth.AuthStateStore
import com.supa.mobile.auth.OidcAuthManager
import com.supa.mobile.data.MembershipDto
import com.supa.mobile.data.SupaApiClient
import com.supa.mobile.data.TenantSessionStore

class MainActivity : ComponentActivity() {
    private lateinit var authManager: OidcAuthManager
    private lateinit var tenantStore: TenantSessionStore

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        authManager = OidcAuthManager(this, AuthStateStore(this))
        tenantStore = TenantSessionStore(this)
        handleAuthIntent(intent)
        if (authManager.accessToken() != null) {
            authManager.refreshIfNeeded { valid ->
                if (!valid) runOnUiThread { recreate() }
            }
        }
        setContent {
            MaterialTheme {
                Surface(Modifier.fillMaxSize()) {
                    SupaHome(
                        authManager = authManager,
                        tenantStore = tenantStore,
                        onLogout = {
                            authManager.logout()
                            tenantStore.clear()
                            recreate()
                        }
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleAuthIntent(intent)
    }

    private fun handleAuthIntent(intent: Intent?) {
        when (intent?.action) {
            OidcAuthManager.ACTION_AUTH_COMPLETE -> {
                intent?.let { authManager.handleAuthorizationResult(it) { _, _ -> runOnUiThread { recreate() } } }
            }
            OidcAuthManager.ACTION_AUTH_CANCEL -> Unit
        }
    }

    override fun onDestroy() {
        if (::authManager.isInitialized) authManager.dispose()
        super.onDestroy()
    }
}

@Composable
private fun SupaHome(
    authManager: OidcAuthManager,
    tenantStore: TenantSessionStore,
    onLogout: () -> Unit
) {
    var authenticated by remember { mutableStateOf(authManager.accessToken() != null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var memberships by remember { mutableStateOf<List<MembershipDto>>(emptyList()) }
    var selectedTenant by remember { mutableStateOf(tenantStore.selectedTenant()) }

    LaunchedEffect(authenticated) {
        if (authenticated) {
            loading = true
            runCatching {
                SupaApiClient(authManager::accessToken, tenantStore::selectedTenant)
                    .create().tenants().results
            }.onSuccess { memberships = it }
                .onFailure { error = it.localizedMessage ?: "Tidak dapat memuat tenant." }
            loading = false
        }
    }

    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("SUPA", style = MaterialTheme.typography.headlineLarge)
        Text("Platform operasional budidaya jamur tiram")
        if (!authenticated) {
            Text("Masuk melalui penyedia identitas organisasi.")
            if (!authManager.isConfigured()) {
                Text("Konfigurasi OIDC belum tersedia. Login server belum dapat digunakan.")
            }
            Button(
                onClick = { authManager.beginLogin { error = it } },
                enabled = authManager.isConfigured()
            ) { Text("Masuk") }
        } else {
            Text("Pilih tenant", style = MaterialTheme.typography.titleLarge)
            if (loading) CircularProgressIndicator()
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(memberships) { membership ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(16.dp)) {
                            Text(membership.tenant.name, style = MaterialTheme.typography.titleMedium)
                            Text("Peran: ${membership.role}")
                            Spacer(Modifier.height(8.dp))
                            Button(onClick = {
                                tenantStore.selectTenant(membership.tenant.slug)
                                selectedTenant = membership.tenant.slug
                            }) {
                                Text(if (selectedTenant == membership.tenant.slug) "Tenant aktif" else "Gunakan tenant")
                            }
                        }
                    }
                }
            }
            selectedTenant?.let { Text("Workspace terpilih: $it") }
            Button(onClick = onLogout) { Text("Keluar") }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }
}
