package com.supa.mobile.core.offline

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.supa.mobile.SupaApplication

class MutationReplayWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val tenant = inputData.getString(KEY_TENANT_SLUG) ?: return Result.failure()
        return try {
            val summary = (applicationContext as SupaApplication).replayEngine.replay(tenant)
            if (summary.deferred > 0) Result.retry() else Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object { const val KEY_TENANT_SLUG = "tenant_slug" }
}
