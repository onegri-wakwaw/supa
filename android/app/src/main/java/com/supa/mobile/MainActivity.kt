package com.supa.mobile

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.supa.mobile.core.auth.AuthStateStore
import com.supa.mobile.core.auth.OidcAuthManager
import com.supa.mobile.core.data.MembershipDto
import com.supa.mobile.core.data.SupaApiClient
import com.supa.mobile.core.data.TenantSessionStore
import com.supa.mobile.core.notifications.PushTokenManager
import com.supa.mobile.feature.scanner.QrScannerScreen
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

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
                            lifecycleScope.launch {
                                withContext(Dispatchers.IO) {
                                    runCatching {
                                        PushTokenManager(this@MainActivity).revoke(
                                            authManager.accessToken().orEmpty()
                                        )
                                    }
                                }
                                authManager.logout()
                                tenantStore.clear()
                                recreate()
                            }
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
                intent?.let {
                    authManager.handleAuthorizationResult(it) { _, _ ->
                        runOnUiThread { recreate() }
                    }
                }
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
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var authenticated by remember { mutableStateOf(authManager.accessToken() != null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var memberships by remember { mutableStateOf<List<MembershipDto>>(emptyList()) }
    var selectedTenant by remember { mutableStateOf(tenantStore.selectedTenant()) }
    var scannerVisible by remember { mutableStateOf(false) }
    var lastQrPayload by remember { mutableStateOf<String?>(null) }

    fun registerPushToken() {
        scope.launch(Dispatchers.IO) {
            runCatching {
                PushTokenManager(context).register(authManager.accessToken().orEmpty())
            }.onFailure {
                error = it.localizedMessage ?: "Pendaftaran notifikasi gagal."
            }
        }
    }

    val notificationPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) registerPushToken()
        else error = "Izin notifikasi belum diberikan. Kamu tetap dapat memakai aplikasi."
    }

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

    if (scannerVisible) {
        QrScannerScreen(
            onCodeDetected = { payload ->
                lastQrPayload = payload
                scannerVisible = false
            },
            onClose = { scannerVisible = false }
        )
    } else {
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
                LazyColumn(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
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
                Button(
                    onClick = { scannerVisible = true },
                    modifier = Modifier.fillMaxWidth()
                ) { Text("Scan QR-code") }
                Button(
                    onClick = {
                        val granted = Build.VERSION.SDK_INT < 33 ||
                            ContextCompat.checkSelfPermission(
                                context,
                                Manifest.permission.POST_NOTIFICATIONS
                            ) == PackageManager.PERMISSION_GRANTED
                        if (granted) registerPushToken()
                        else notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                    },
                    modifier = Modifier.fillMaxWidth()
                ) { Text("Aktifkan notifikasi") }
                lastQrPayload?.let {
                    Text("Hasil QR (belum dieksekusi): $it", style = MaterialTheme.typography.bodySmall)
                }
                Button(onClick = onLogout) { Text("Keluar") }
            }
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}
