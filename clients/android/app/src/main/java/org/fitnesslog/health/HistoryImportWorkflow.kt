package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import org.json.JSONObject
import java.time.LocalDate
import java.time.ZoneId

internal enum class HistoryImportStatus {
    RUNNING, COMPLETED, NEEDS_ACCESS, SLEEP_STAGES_UNAVAILABLE, HRV_RMSSD_UNAVAILABLE, TOTAL_ENERGY_UNAVAILABLE,
    REPORTING_TIMEZONE_CHANGED, CONFLICT, PAUSED,
}

internal data class HistoryImportReport(
    val status: HistoryImportStatus,
    val nextDay: LocalDate?,
    val updatedDays: Int,
    val batchesUploaded: Int,
)

internal fun HealthQueueState.beginHistoryImport(
    first: LocalDate,
    last: LocalDate,
    zone: ZoneId,
    allowedMeasurements: Set<String>,
    requiresHistoryAccess: Boolean,
    includeSleepStages: Boolean,
    today: LocalDate = LocalDate.now(zone),
): HealthQueueState {
    check(historyImport == null && pending == null && conflictExpected == null) {
        "Finish the saved health work before starting another import."
    }
    check(nextSequence in 1..MAX_HEALTH_SEQUENCE) { "This device has no sequences left." }
    require(last < today) { "Choose completed dates before $today in the reporting timezone." }
    val progress = HistoryImportProgress(first, last, first, zone.id, allowedMeasurements.toSet(),
        requiresHistoryAccess, includeSleepStages)
    progress.validate()
    return copy(historyImport = progress)
}

internal fun HealthQueueState.advanceHistoryChunk(accepted: HealthBatchResult.Accepted?): HealthQueueState {
    val progress = checkNotNull(historyImport) { "Approve a history import before advancing it." }
    val received = if (accepted == null) {
        check(pending == null) { "The saved history batch needs a receipt before advancing." }
        this
    } else {
        val batch = checkNotNull(pending) { "There is no saved history batch for this receipt." }
        val submittedDays = JSONObject(batch.body).getJSONObject("days").length()
        check(accepted.sequence == batch.sequence && accepted.daysUpdated in 0..submittedDays) {
            "The server returned a receipt that does not match the saved history batch."
        }
        recordResult(accepted)
    }
    val nextProgress = if (progress.chunkEnd == progress.last) null else progress.copy(
        nextDay = progress.chunkEnd.plusDays(1), updatedDays = progress.updatedDays + (accepted?.daysUpdated ?: 0),
    )
    return received.copy(historyImport = nextProgress)
}

// The caller holds healthSyncMutex and saves the owner's approved scope before starting the runner.
internal suspend fun runHistoryImport(
    initial: HealthQueueState,
    permissions: suspend () -> Set<String>,
    read: suspend (HistoryImportProgress) -> Map<LocalDate, DailyTotals>,
    save: suspend (previous: HealthQueueState, next: HealthQueueState) -> Unit,
    upload: suspend (PendingHealthBatch, suspend () -> Set<String>) -> HealthBatchResult,
    shouldContinue: () -> Boolean = { true },
    onProgress: (HistoryImportReport) -> Unit = {},
    sharesSleepStages: () -> Boolean = { false },
    sleepStagesSupported: suspend () -> Boolean = { false },
    hrvRmssdAllowed: suspend () -> Boolean = { false },
    totalEnergyAllowed: suspend () -> Boolean = { false },
    retryConflictedBatch: Boolean = false,
    serverReportingTimezone: suspend () -> ZoneId? = { null },
): HistoryImportReport {
    var progress = checkNotNull(initial.historyImport) { "Approve a history import before starting it." }
    val zone = ZoneId.of(progress.zoneId)
    var state = initial
    var updatedDays = progress.updatedDays
    var batchesUploaded = 0
    val canRetrySavedConflict = retryConflictedBatch && initial.initialResumeSequence == null

    fun report(status: HistoryImportStatus) = HistoryImportReport(status, state.historyImport?.nextDay,
        updatedDays, batchesUploaded)

    suspend fun persist(next: HealthQueueState) {
        save(state, next)
        state = next
    }

    suspend fun retainHistoryGrant(granted: Set<String>): Boolean {
        if (progress.requiresHistoryAccess || PERMISSION_READ_HEALTH_DATA_HISTORY !in granted) return false
        val upgraded = progress.copy(requiresHistoryAccess = true)
        persist(state.copy(historyImport = upgraded))
        progress = upgraded
        return true
    }

    while (true) {
        currentCoroutineContext().ensureActive()
        if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
        if (state.nextSequence > MAX_HEALTH_SEQUENCE || (state.conflictExpected != null && !canRetrySavedConflict)) {
            return report(HistoryImportStatus.CONFLICT)
        }

        if (state.pending == null) {
            val beforeRead = permissions()
            if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
            if (!beforeRead.containsAll(progress.requiredPermissions())) return report(HistoryImportStatus.NEEDS_ACCESS)
            val reportingTimezone = serverReportingTimezone()
            currentCoroutineContext().ensureActive()
            if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
            if (reportingTimezone != null && reportingTimezone != zone) {
                return report(HistoryImportStatus.REPORTING_TIMEZONE_CHANGED)
            }
            // Future retries must require the same grant if an older-access read could have used it.
            if (retainHistoryGrant(beforeRead)) continue

            // A confirmed RMSSD history must not skip dates while the server capability is unavailable.
            if (ReviewedMetric.HRV_RMSSD.readPermission in progress.allowedMeasurements && !hrvRmssdAllowed()) {
                return report(HistoryImportStatus.HRV_RMSSD_UNAVAILABLE)
            }
            if (ReviewedMetric.TOTAL_ENERGY.readPermission in progress.allowedMeasurements && !totalEnergyAllowed()) {
                return report(HistoryImportStatus.TOTAL_ENERGY_UNAVAILABLE)
            }
            val includeStages = progress.includeSleepStages && sharesSleepStages()
            if (includeStages && !sleepStagesSupported()) {
                return report(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE)
            }
            currentCoroutineContext().ensureActive()
            if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
            val readings = read(progress.copy(includeSleepStages = includeStages))
            val afterRead = permissions()
            currentCoroutineContext().ensureActive()
            if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
            if (!afterRead.containsAll(progress.requiredPermissions())) return report(HistoryImportStatus.NEEDS_ACCESS)
            // Re-read an unsaved chunk when older access changed while the provider was working.
            if (retainHistoryGrant(afterRead)) continue

            check(readings.keys.all { it in progress.nextDay..progress.chunkEnd }) {
                "Health Connect returned dates outside the approved history chunk."
            }
            val shareStages = includeStages && sharesSleepStages()
            val days = readings.mapValues { (_, totals) ->
                if (shareStages || totals.sleepStages == null) totals else totals.copy(sleepStages = null)
            }.filterValues { it.hasData }
            if (days.isNotEmpty()) {
                coverageOf(days).checkHistoryScope(progress)
                persist(state.queueReport(zone, days, requiresHistoryAccess = progress.requiresHistoryAccess))
            }
        }

        val accepted = state.pending?.let { batch ->
            check(batch.automaticConsentId == null && batch.nextWeightToken == null &&
                batch.requiresHistoryAccess == progress.requiresHistoryAccess) { "The saved batch does not match the history import." }
            val coverage = batch.coverage(zone, requireCompleteCoverage = true).also { it.checkHistoryScope(progress) }
            val stagesAllowed = coverage.sleepStageDays == 0 || (sharesSleepStages() && sleepStagesSupported())
            val granted = permissions()
            currentCoroutineContext().ensureActive()
            if (!shouldContinue()) return report(HistoryImportStatus.PAUSED)
            if (!granted.containsAll(progress.requiredPermissions())) return report(HistoryImportStatus.NEEDS_ACCESS)
            if (!stagesAllowed) return report(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE)
            var blockedAtTransport: HistoryImportStatus? = null
            val receipt = try {
                upload(batch) {
                    val latest = permissions()
                    blockedAtTransport = when {
                        !shouldContinue() -> HistoryImportStatus.PAUSED
                        !latest.containsAll(progress.requiredPermissions()) -> HistoryImportStatus.NEEDS_ACCESS
                        coverage.sleepStageDays > 0 && !sharesSleepStages() -> HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE
                        else -> null
                    }
                    if (blockedAtTransport != null) throw HealthReadAccessChanged()
                    latest
                }
            } catch (_: HealthReadAccessChanged) {
                return report(blockedAtTransport ?: HistoryImportStatus.NEEDS_ACCESS)
            } catch (_: HealthReportingTimezoneChanged) {
                return report(HistoryImportStatus.REPORTING_TIMEZONE_CHANGED)
            }
            when (receipt) {
                is HealthBatchResult.Conflict -> {
                    persist(state.recordResult(receipt))
                    return report(HistoryImportStatus.CONFLICT)
                }
                is HealthBatchResult.Accepted -> receipt
            }
        }

        persist(state.advanceHistoryChunk(accepted))
        updatedDays = progress.updatedDays + (accepted?.daysUpdated ?: 0)
        if (accepted != null) batchesUploaded += 1
        progress = state.historyImport ?: return report(HistoryImportStatus.COMPLETED)
        onProgress(report(HistoryImportStatus.RUNNING))
    }
}

private fun HistoryImportProgress.requiredPermissions(): Set<String> =
    if (requiresHistoryAccess) allowedMeasurements + PERMISSION_READ_HEALTH_DATA_HISTORY else allowedMeasurements

internal fun ReportCoverage.checkHistoryScope(progress: HistoryImportProgress) {
    check(firstDay >= progress.nextDay && lastDay <= progress.chunkEnd &&
        progress.allowedMeasurements.containsAll(requiredPermissions()) &&
        (progress.includeSleepStages || sleepStageDays == 0) && weightRemovals.isEmpty()) {
        "This health batch contains dates or readings outside the approved history import."
    }
}
