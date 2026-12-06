package com.supa.mobile.core.offline

import android.content.Context
import androidx.work.Constraints
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.workDataOf

class MutationScheduler(context: Context) {
    private val manager = WorkManager.getInstance(context)

    fun schedule(tenantSlug: String) {
        val request = OneTimeWorkRequestBuilder<MutationReplayWorker>()
            .setInputData(workDataOf(MutationReplayWorker.KEY_TENANT_SLUG to tenantSlug))
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .build()
        manager.enqueueUniqueWork("supa-mutation-replay-$tenantSlug", ExistingWorkPolicy.KEEP, request)
    }
}
