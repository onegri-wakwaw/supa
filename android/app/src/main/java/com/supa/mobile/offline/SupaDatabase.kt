package com.supa.mobile.offline

import androidx.room.Database
import androidx.room.RoomDatabase

@Database(entities = [PendingMutation::class], version = 1, exportSchema = false)
abstract class SupaDatabase : RoomDatabase() {
    abstract fun pendingMutationDao(): PendingMutationDao
}
