package org.fitnesslog.health

import android.content.Context
import android.content.SharedPreferences
import androidx.health.connect.client.HealthConnectClient
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.await
import androidx.work.workDataOf
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID
import java.util.concurrent.TimeUnit

internal const val AUTOMATIC_SYNC_WORK_NAME = "fitness-log-recent-health"
internal const val AUTOMATIC_SYNC_CONSENT_KEY = "consent"

internal data class AutomaticSyncConsent(val id: String, val scope: String, val measurements: Set<String>)

internal class AutomaticSyncStore(context: Context) {
    private val preferences = context.applicationContext.getSharedPreferences("fitness_log_health_automatic", Context.MODE_PRIVATE)

    fun current(): AutomaticSyncConsent? = synchronized(lock) {
        val id = preferences.getString("id", null) ?: return@synchronized null
        val scope = preferences.getString("scope", null) ?: return@synchronized null
        // Existing enrollments covered the original measurement types. A grant for a newly
        // added type must not extend an existing automatic upload choice.
        val saved = preferences.getStringSet("measurements", null) ?: originalAutomaticMeasurements
        AutomaticSyncConsent(id, scope, saved.intersect(HealthConnectReader.permissions))
    }

    fun enable(settings: PairingSettings, identity: HealthQueueIdentity, granted: Set<String>): AutomaticSyncConsent = synchronized(lock) {
        val measurements = granted.intersect(HealthConnectReader.permissions)
        require(measurements.isNotEmpty()) { "Allow at least one measurement type." }
        val consent = AutomaticSyncConsent(UUID.randomUUID().toString(), automaticScope(settings, identity), measurements)
        check(preferences.edit().clear().putString("id", consent.id).putString("scope", consent.scope)
            .putStringSet("measurements", consent.measurements).commit()) {
            "Could not save your automatic sync choice."
        }
        consent
    }

    fun disable() = synchronized(lock) {
        check(preferences.edit().clear().commit()) { "Could not save your automatic sync choice." }
    }

    fun status(): AutomaticSyncStatus = synchronized(lock) {
        val name = preferences.getString("status", null)
        AutomaticSyncStatus.entries.firstOrNull { it.name == name } ?: AutomaticSyncStatus.WAITING
    }

    fun lastUpload(): Instant? = synchronized(lock) {
        preferences.getLong("lastUpload", 0).takeIf { it > 0 }?.let(Instant::ofEpochMilli)
    }

    fun record(consent: AutomaticSyncConsent, status: AutomaticSyncStatus) = synchronized(lock) {
        if (current() != consent) return@synchronized
        val change = preferences.edit().putString("status", status.name)
        if (status == AutomaticSyncStatus.UPLOADED) change.putLong("lastUpload", System.currentTimeMillis())
        change.apply()
    }

    fun clearKeyRejection(scope: String) = synchronized(lock) {
        val consent = current()?.takeIf { it.scope == scope } ?: return@synchronized
        if (status() == AutomaticSyncStatus.KEY_REQUIRED) record(consent, AutomaticSyncStatus.WAITING)
    }

    fun listen(listener: SharedPreferences.OnSharedPreferenceChangeListener) =
        preferences.registerOnSharedPreferenceChangeListener(listener)

    fun stopListening(listener: SharedPreferences.OnSharedPreferenceChangeListener) =
        preferences.unregisterOnSharedPreferenceChangeListener(listener)

    private companion object {
        val lock = Any()
    }
}

internal fun automaticScope(settings: PairingSettings, identity: HealthQueueIdentity): String =
    MessageDigest.getInstance("SHA-256").digest(
        "${identity.origin}\n${identity.deviceId}\n${settings.zone.id}".toByteArray(Charsets.UTF_8),
    ).joinToString("") { "%02x".format(it.toInt() and 0xff) }

internal suspend fun scheduleAutomaticHealthSync(context: Context, consent: AutomaticSyncConsent) {
    val request = PeriodicWorkRequestBuilder<AutomaticHealthSyncWorker>(24, TimeUnit.HOURS)
        .setInputData(workDataOf(AUTOMATIC_SYNC_CONSENT_KEY to consent.id))
        .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
        .build()
    WorkManager.getInstance(context)
        .enqueueUniquePeriodicWork(AUTOMATIC_SYNC_WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE, request).await()
}

internal fun cancelAutomaticHealthSync(context: Context) {
    WorkManager.getInstance(context).cancelUniqueWork(AUTOMATIC_SYNC_WORK_NAME)
}

class AutomaticHealthSyncWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = withContext(Dispatchers.IO) {
        healthSyncMutex.withLock {
            val store = AutomaticSyncStore(applicationContext)
            val consent = store.current()?.takeIf { it.id == inputData.getString(AUTOMATIC_SYNC_CONSENT_KEY) }
                ?: return@withLock Result.success()
            val status = try {
                sync(store, consent)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: SecurityException) {
                AutomaticSyncStatus.NEEDS_ACCESS
            } catch (_: Exception) {
                AutomaticSyncStatus.RETRYING
            }
            if (status != AutomaticSyncStatus.STOPPED && status != AutomaticSyncStatus.UPLOADED) store.record(consent, status)
            if (status == AutomaticSyncStatus.RETRYING && store.current() == consent) Result.retry() else Result.success()
        }
    }

    private suspend fun sync(store: AutomaticSyncStore, consent: AutomaticSyncConsent): AutomaticSyncStatus {
        val pairing = PairingRepository(applicationContext)
        val settings = pairing.read() ?: return AutomaticSyncStatus.STOPPED
        val token = pairing.token(settings)
        val deviceId = healthDeviceId(token) ?: return AutomaticSyncStatus.STOPPED
        val identity = HealthQueueIdentity(settings.origin.toASCIIString(), deviceId)
        if (automaticScope(settings, identity) != consent.scope) return AutomaticSyncStatus.STOPPED

        if (HealthConnectClient.getSdkStatus(applicationContext) != HealthConnectClient.SDK_AVAILABLE) {
            return AutomaticSyncStatus.UNAVAILABLE
        }
        val client = HealthConnectClient.getOrCreate(applicationContext)
        if (!HealthConnectReader.backgroundAvailable(client)) return AutomaticSyncStatus.UNAVAILABLE
        val queue = HealthQueueRepository(applicationContext)
        var capabilities: HealthCapabilities? = null
        suspend fun serverCapabilities(): HealthCapabilities = capabilities
            ?: HealthUploader.readCapabilities(settings, token, retryOnTransientError = true).also { capabilities = it }
        return syncAutomaticRecentReport(
            zone = settings.zone,
            consentId = consent.id,
            initial = queue.read(identity),
            isEnabled = { store.current() == consent },
            permissions = { scopedAutomaticPermissions(client.permissionController.getGrantedPermissions(), consent.measurements) },
            sharesSleepStages = { pairing.sharesSleepStages(settings, identity) },
            readRecent = { granted ->
                val scoped = healthCapabilitiesForScope(granted, pairing.sharesSleepStages(settings, identity), ::serverCapabilities)
                HealthConnectReader.read(client, settings.zone, allowedMeasurements = granted,
                    includeSleepStages = scoped.sleepStages,
                    includeMicronutrients = scoped.micronutrients, includeHrvRmssd = scoped.hrvRmssd,
                    includeExpandedMicronutrients = scoped.expandedMicronutrients,
                    includeTotalEnergy = scoped.recordedTotalEnergy)
            },
            save = { previous, next -> queue.write(identity, previous, next) },
            upload = { batch, readPermissions ->
                HealthUploader.uploadVersioned(settings, token, batch, readPermissions = readPermissions)
            },
            onAccepted = { store.record(consent, AutomaticSyncStatus.UPLOADED) },
            serverReportingTimezone = { serverCapabilities().reportingTimezone },
        )
    }
}
