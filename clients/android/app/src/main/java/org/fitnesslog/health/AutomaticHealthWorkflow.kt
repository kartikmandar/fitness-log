package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import org.json.JSONObject
import java.time.LocalDate
import java.time.ZoneId

// Review, pairing and both upload producers share this lock in the default application process.
internal val healthSyncMutex = Mutex()

internal enum class AutomaticSyncStatus {
    WAITING, UNAVAILABLE, NEEDS_ACCESS, SLEEP_STAGES_OFF, KEY_REQUIRED, MANUAL_PENDING, CONFLICT, NO_DATA, UPLOADED,
    REPORTING_TIMEZONE_CHANGED, RETRYING, STOPPED,
}

internal fun automaticStatusForDisplay(status: AutomaticSyncStatus, queue: HealthQueueState?): AutomaticSyncStatus {
    val waitingForBatch = status == AutomaticSyncStatus.MANUAL_PENDING || status == AutomaticSyncStatus.SLEEP_STAGES_OFF
    val queueEmpty = queue != null && queue.pending == null && queue.historyImport == null
    return if (waitingForBatch && queueEmpty) {
        AutomaticSyncStatus.WAITING
    } else status
}

internal fun hasBackgroundReadAccess(granted: Set<String>): Boolean =
    PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in granted && granted.any(HealthConnectReader.permissions::contains)

internal val originalAutomaticMeasurements: Set<String> = setOf(
    ReviewedMetric.STEPS, ReviewedMetric.SLEEP, ReviewedMetric.EXERCISE, ReviewedMetric.ACTIVE_ENERGY, ReviewedMetric.WEIGHT,
).mapTo(mutableSetOf()) { it.readPermission }

internal fun scopedAutomaticPermissions(granted: Set<String>, measurements: Set<String>): Set<String> =
    granted.intersect(measurements + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND)

internal suspend fun healthCapabilitiesForScope(
    granted: Set<String>,
    shareSleepStages: Boolean,
    load: suspend () -> HealthCapabilities,
): HealthCapabilities {
    val sleepStages = shareSleepStages && ReviewedMetric.SLEEP.readPermission in granted
    val nutrition = ReviewedMetric.NUTRITION.readPermission in granted
    val hrvRmssd = ReviewedMetric.HRV_RMSSD.readPermission in granted
    val totalEnergy = ReviewedMetric.TOTAL_ENERGY.readPermission in granted
    if (!sleepStages && !nutrition && !hrvRmssd && !totalEnergy) return HealthCapabilities()
    val supported = load()
    return HealthCapabilities(
        sleepStages = sleepStages && supported.sleepStages,
        micronutrients = nutrition && supported.micronutrients,
        expandedMicronutrients = nutrition && supported.expandedMicronutrients,
        hrvRmssd = hrvRmssd && supported.hrvRmssd,
        recordedTotalEnergy = totalEnergy && supported.recordedTotalEnergy,
    )
}

internal suspend fun syncAutomaticRecentReport(
    zone: ZoneId,
    consentId: String,
    initial: HealthQueueState,
    isEnabled: () -> Boolean,
    permissions: suspend () -> Set<String>,
    sharesSleepStages: () -> Boolean,
    readRecent: suspend (granted: Set<String>) -> Map<LocalDate, DailyTotals>,
    save: (previous: HealthQueueState, next: HealthQueueState) -> Unit,
    upload: suspend (PendingHealthBatch, suspend () -> Set<String>) -> HealthBatchResult,
    onAccepted: () -> Unit = {},
    serverReportingTimezone: suspend () -> ZoneId? = { null },
): AutomaticSyncStatus {
    if (!isEnabled()) return AutomaticSyncStatus.STOPPED
    if (initial.historyImport != null) return AutomaticSyncStatus.MANUAL_PENDING
    val pending = initial.pending
    if (pending != null && pending.automaticConsentId != consentId) return AutomaticSyncStatus.MANUAL_PENDING
    if (initial.conflictExpected != null || initial.nextSequence > MAX_HEALTH_SEQUENCE) return AutomaticSyncStatus.CONFLICT

    var checkpoint = initial
    suspend fun submit(state: HealthQueueState, coverage: ReportCoverage, fresh: Boolean): AutomaticSyncStatus {
        val batch = checkNotNull(state.pending)
        val required = coverage.requiredPermissions() + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        var blockedAtTransport: AutomaticSyncStatus? = null
        val result = try {
            upload(batch) {
                val latest = permissions()
                blockedAtTransport = automaticAccessBlock(required, latest, isEnabled(), fresh)
                if (blockedAtTransport == null && coverage.sleepStageDays > 0 && !sharesSleepStages()) {
                    blockedAtTransport = if (fresh) AutomaticSyncStatus.RETRYING else AutomaticSyncStatus.SLEEP_STAGES_OFF
                }
                if (blockedAtTransport != null) throw HealthReadAccessChanged()
                latest
            }
        } catch (_: HealthReadAccessChanged) {
            // The transport stopped before opening HTTPS. Retain any batch from an earlier run.
            if (fresh) save(state, checkpoint)
            return blockedAtTransport ?: AutomaticSyncStatus.NEEDS_ACCESS
        } catch (_: HealthDeviceKeyRejected) {
            return if (isEnabled()) AutomaticSyncStatus.KEY_REQUIRED else AutomaticSyncStatus.STOPPED
        } catch (_: HealthReportingTimezoneChanged) {
            // Only an explicit owner review can clear a server-rejected batch.
            return if (isEnabled()) AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED else AutomaticSyncStatus.STOPPED
        }
        val next = state.recordResult(result)
        save(state, next)
        checkpoint = next
        return when (result) {
            is HealthBatchResult.Accepted -> AutomaticSyncStatus.UPLOADED.also { onAccepted() }
            is HealthBatchResult.Conflict -> AutomaticSyncStatus.CONFLICT
        }
    }

    if (pending != null) {
        val replayGrants = permissions()
        if (!isEnabled()) return AutomaticSyncStatus.STOPPED
        if (!hasBackgroundReadAccess(replayGrants)) return AutomaticSyncStatus.NEEDS_ACCESS
        val coverage = pending.coverage(zone)
        val required = coverage.requiredPermissions() + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        automaticAccessBlock(required, permissions(), isEnabled(), fresh = false)?.let { return it }
        currentCoroutineContext().ensureActive()
        val replay = submit(initial, coverage, fresh = false)
        if (replay != AutomaticSyncStatus.UPLOADED || checkpoint.nextSequence > MAX_HEALTH_SEQUENCE) return replay
    }

    // A replay can finish days after the report was prepared. Read current totals once after its receipt.
    currentCoroutineContext().ensureActive()
    if (!isEnabled()) return AutomaticSyncStatus.STOPPED
    val granted = permissions()
    if (!isEnabled()) return AutomaticSyncStatus.STOPPED
    if (!hasBackgroundReadAccess(granted)) return AutomaticSyncStatus.NEEDS_ACCESS

    val days = try {
        val reportingTimezone = serverReportingTimezone()
        currentCoroutineContext().ensureActive()
        if (!isEnabled()) return AutomaticSyncStatus.STOPPED
        if (reportingTimezone != null && reportingTimezone != zone) {
            return AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED
        }
        readRecent(granted)
    } catch (_: HealthDeviceKeyRejected) {
        return if (isEnabled()) AutomaticSyncStatus.KEY_REQUIRED else AutomaticSyncStatus.STOPPED
    } catch (_: RetryableHealthCapabilitiesFailure) {
        return automaticAccessBlock(granted, permissions(), isEnabled(), fresh = true) ?: AutomaticSyncStatus.RETRYING
    } catch (_: SecurityException) {
        return automaticAccessBlock(granted, permissions(), isEnabled(), fresh = true) ?: AutomaticSyncStatus.NEEDS_ACCESS
    }
    if (!isEnabled()) return AutomaticSyncStatus.STOPPED
    if (days.isEmpty()) {
        val status = if (pending == null) AutomaticSyncStatus.NO_DATA else AutomaticSyncStatus.UPLOADED
        return automaticAccessBlock(granted, permissions(), isEnabled(), fresh = true) ?: status
    }
    val state = checkpoint.queueReport(zone, days, automaticConsentId = consentId)
    val batch = checkNotNull(state.pending)
    val coverage = batch.coverage(zone)
    val required = coverage.requiredPermissions() + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
    check(granted.containsAll(required)) { "The fresh Health report exceeds the original automatic scope." }
    automaticAccessBlock(required, permissions(), isEnabled(), fresh = true)?.let { return it }
    currentCoroutineContext().ensureActive()
    if (pending != null && JSONObject(batch.body).getJSONObject("days").toString() ==
        JSONObject(pending.body).getJSONObject("days").toString()) return AutomaticSyncStatus.UPLOADED
    save(checkpoint, state)

    val blocked = try {
        val result = automaticAccessBlock(required, permissions(), isEnabled(), fresh = true)
        currentCoroutineContext().ensureActive()
        result
    } catch (error: Exception) {
        try {
            save(state, checkpoint)
        } catch (rollback: Exception) {
            if (error !== rollback) error.addSuppressed(rollback)
        }
        throw error
    }
    if (blocked != null) {
        // Only this invocation can prove that its newly staged report never reached transport.
        save(state, checkpoint)
        return blocked
    }
    return submit(state, coverage, fresh = true)
}

private fun automaticAccessBlock(
    required: Set<String>,
    granted: Set<String>,
    enabled: Boolean,
    fresh: Boolean,
): AutomaticSyncStatus? = when {
    !enabled -> AutomaticSyncStatus.STOPPED
    granted.containsAll(required) -> null
    fresh && hasBackgroundReadAccess(granted) -> AutomaticSyncStatus.RETRYING
    else -> AutomaticSyncStatus.NEEDS_ACCESS
}
