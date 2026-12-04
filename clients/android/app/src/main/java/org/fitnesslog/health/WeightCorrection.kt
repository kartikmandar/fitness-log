package org.fitnesslog.health

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.changes.Change
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.changes.UpsertionChange
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.ChangesTokenRequest
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import java.io.IOException
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

// The default window extends thirty days before the first measurement grant.
private val defaultWeightHistory = Duration.ofDays(30)
internal const val MAX_DEFERRED_WEIGHT_EVIDENCE = 400
internal const val MAX_WEIGHT_REVIEW_PAGES = 4
private const val MAX_WEIGHT_REVIEW_CHANGES = 2_000

internal data class WeightEvidence(val id: String, val measuredAt: Instant, val modifiedAt: Instant) : Comparable<WeightEvidence> {
    // Keep this order consistent with HealthConnectReader.latestWeight.
    override fun compareTo(other: WeightEvidence): Int = compareValuesBy(this, other,
        WeightEvidence::measuredAt, WeightEvidence::modifiedAt, WeightEvidence::id)

    fun awaits(visible: WeightEvidence): Boolean = if (id == visible.id) {
        // A newer revision may have moved the measurement earlier within the same date.
        modifiedAt > visible.modifiedAt || (modifiedAt == visible.modifiedAt && measuredAt != visible.measuredAt)
    } else this > visible

    override fun toString(): String = "WeightEvidence"
}

private fun WeightRecord.evidence() = WeightEvidence(metadata.id, time, metadata.lastModifiedTime)

internal data class WeightChangeMonitor(
    val token: String,
    val zoneId: String,
    val sourceIds: Map<LocalDate, String> = emptyMap(),
    val deferredWeightEvidence: Map<LocalDate, Set<WeightEvidence>> = emptyMap(),
)

private data class WeightChangePage(
    val changes: List<Change>,
    val nextChangesToken: String,
    val hasMore: Boolean,
)

internal sealed interface WeightCorrectionResult {
    data class Continue(
        val token: String,
        val hasMore: Boolean,
        val expired: Boolean = false,
        val hasMovedWeights: Boolean = false,
        val deferredWeightEvidence: Map<LocalDate, Set<WeightEvidence>> = emptyMap(),
    ) : WeightCorrectionResult
    data class Review(
        val token: String,
        val days: Map<LocalDate, DailyTotals>,
        val requiresHistory: Boolean,
        val hasMovedWeights: Boolean = false,
        val deferredWeightEvidence: Map<LocalDate, Set<WeightEvidence>>? = null,
    ) : WeightCorrectionResult
    data object NeedWeightAccess : WeightCorrectionResult
    data object NeedHistoryAccess : WeightCorrectionResult
    data object ChangedDuringReview : WeightCorrectionResult
}

internal suspend fun startWeightTracking(client: HealthConnectClient): String =
    client.getChangesToken(ChangesTokenRequest(recordTypes = setOf(WeightRecord::class)))

internal suspend fun inspectWeightChanges(
    client: HealthConnectClient,
    zone: ZoneId,
    monitor: WeightChangeMonitor,
    clock: Clock = Clock.systemUTC(),
): WeightCorrectionResult {
    check(zone.id == monitor.zoneId)
    val weightPermission = ReviewedMetric.WEIGHT.readPermission
    val granted = client.permissionController.getGrantedPermissions()
    if (weightPermission !in granted) return WeightCorrectionResult.NeedWeightAccess
    val first = try {
        client.getChanges(monitor.token)
    } catch (_: IllegalArgumentException) {
        return WeightCorrectionResult.Continue(startWeightTracking(client), hasMore = false, expired = true,
            deferredWeightEvidence = monitor.deferredWeightEvidence)
    }
    if (first.changesTokenExpired) {
        return WeightCorrectionResult.Continue(startWeightTracking(client), hasMore = false, expired = true,
            deferredWeightEvidence = monitor.deferredWeightEvidence)
    }

    val visited = mutableSetOf(monitor.token)
    var changePage = WeightChangePage(first.changes, first.nextChangesToken, first.hasMore)
    for (pageNumber in 1..MAX_WEIGHT_REVIEW_PAGES) {
        evaluateWeightChanges(client, zone, monitor, clock, granted, changePage)?.let { return it }
        // A deletion on a later page may settle whether the unseen candidate still exists.
        // The persisted monitor stays at its original token until a verified review is acknowledged.
        val nextToken = changePage.nextChangesToken
        if (!changePage.hasMore || pageNumber == MAX_WEIGHT_REVIEW_PAGES ||
            changePage.changes.size >= MAX_WEIGHT_REVIEW_CHANGES || nextToken.isBlank() || nextToken.length > 16_384 ||
            !visited.add(nextToken)) {
            return WeightCorrectionResult.ChangedDuringReview
        }
        currentCoroutineContext().ensureActive()
        if (weightPermission !in client.permissionController.getGrantedPermissions()) {
            return WeightCorrectionResult.NeedWeightAccess
        }
        val next = try {
            client.getChanges(nextToken)
        } catch (_: SecurityException) {
            return WeightCorrectionResult.NeedWeightAccess
        } catch (_: IllegalArgumentException) {
            return WeightCorrectionResult.ChangedDuringReview
        } catch (_: IOException) {
            return WeightCorrectionResult.ChangedDuringReview
        }
        if (next.changesTokenExpired || next.nextChangesToken.isBlank() || next.nextChangesToken.length > 16_384 ||
            next.changes.size > MAX_WEIGHT_REVIEW_CHANGES - changePage.changes.size ||
            (next.nextChangesToken in visited && (next.hasMore || next.changes.isNotEmpty()))) {
            return WeightCorrectionResult.ChangedDuringReview
        }
        val deletedEarlier = changePage.changes.filterIsInstance<DeletionChange>().mapTo(mutableSetOf()) { it.recordId }
        if (next.changes.filterIsInstance<UpsertionChange>().any { it.record.metadata.id in deletedEarlier }) {
            return WeightCorrectionResult.ChangedDuringReview
        }
        changePage = WeightChangePage(changePage.changes + next.changes, next.nextChangesToken, next.hasMore)
    }
    return WeightCorrectionResult.ChangedDuringReview
}

// Null means an explicit deletion is still blocked by positive evidence and may need a continuation page.
private suspend fun evaluateWeightChanges(
    client: HealthConnectClient,
    zone: ZoneId,
    monitor: WeightChangeMonitor,
    clock: Clock,
    granted: Set<String>,
    changePage: WeightChangePage,
): WeightCorrectionResult? {
    val deleted = changePage.changes.filterIsInstance<DeletionChange>().mapTo(mutableSetOf()) { it.recordId }
    val edits = changePage.changes.filterIsInstance<UpsertionChange>()
        .mapNotNull { it.record as? WeightRecord }
        .map(WeightRecord::evidence)
        .groupBy { it.id }
        .mapValues { (_, records) ->
            // The page can contain both an earlier insertion and a newer edit or move.
            val latest = records.maxOf { it.modifiedAt }
            records.filter { it.modifiedAt == latest }
        }
    val editedDates = edits.mapValues { (_, records) -> records.map { it.measuredAt.atZone(zone).toLocalDate() }.distinct() }
    val upsertedByDate = editedDates.entries.mapNotNull { (id, dates) ->
        dates.singleOrNull()?.takeIf { id.isNotBlank() && id.length <= 256 && id !in deleted }
            ?.let { it to edits.getValue(id).max() }
    }.groupBy({ it.first }, { it.second })
    val ambiguousDates = editedDates.entries.asSequence().filter { (id, dates) ->
        id.isNotBlank() && id.length <= 256 && id !in deleted && dates.size > 1
    }.flatMap { it.value.asSequence() }.toSet()
    // At first grant the default window starts thirty days before that instant. A full window
    // more recent than thirty days before this review is therefore safe even on a new install.
    val now = clock.instant()
    val earliestGuaranteed = now.minus(defaultWeightHistory)
    val historyDatesRead = mutableSetOf<LocalDate>()
    var hasMovedWeights = false
    val days = mutableMapOf<LocalDate, DailyTotals>()
    val deferred = mutableMapOf<LocalDate, Set<WeightEvidence>>()
    for ((date, trackedId) in monitor.sourceIds) {
        val hasDeletion = trackedId in deleted
        val dates = editedDates[trackedId]
        val hasTrackedEdit = dates?.singleOrNull() == date
        if (!hasDeletion && dates != null && !hasTrackedEdit) {
            // A move or conflicting latest dates cannot verify a correction on this date.
            hasMovedWeights = true
            continue
        }
        val editsForDate = upsertedByDate[date].orEmpty().associateBy { it.id }
        val remembered = monitor.deferredWeightEvidence[date].orEmpty().filter { evidence ->
            evidence.id !in deleted && (editedDates[evidence.id]?.singleOrNull() == date || evidence.id !in editedDates)
        }.associateBy { it.id }
        val candidates = remembered.toMutableMap()
        for ((id, edit) in editsForDate) {
            if (candidates[id]?.modifiedAt?.let { it > edit.modifiedAt } != true) candidates[id] = edit
        }
        if (!hasDeletion && candidates.isEmpty()) continue
        val day = date.reportingDay(zone) ?: return WeightCorrectionResult.ChangedDuringReview
        if (day.dayEnd > now) return WeightCorrectionResult.ChangedDuringReview
        if (day.dayStart < earliestGuaranteed) {
            if (PERMISSION_READ_HEALTH_DATA_HISTORY !in granted || !HealthConnectReader.historyAvailable(client)) {
                if (hasDeletion || editsForDate.isNotEmpty()) return WeightCorrectionResult.NeedHistoryAccess
                // Retain already-saved evidence without blocking a current review on another date.
                deferred[date] = candidates.values.toSet()
                continue
            }
            historyDatesRead += date
        }
        val replacement = HealthConnectReader.latestWeight(client, day)
        if (replacement == null) {
            if (hasTrackedEdit && !hasDeletion) return WeightCorrectionResult.ChangedDuringReview
            if (hasDeletion && (candidates.isNotEmpty() || date in ambiguousDates)) {
                return null
            }
            if (hasDeletion) days[date] = DailyTotals(clearWeight = true)
            if (candidates.isNotEmpty()) deferred[date] = candidates.values.toSet()
            continue
        }
        val replacementId = replacement.metadata.id
        val weight = replacement.weight.inKilograms
        if (replacementId.isBlank() || replacementId in deleted || weight !in 0.0..1_000.0) {
            return WeightCorrectionResult.ChangedDuringReview
        }
        val visible = replacement.evidence()
        val unverified = candidates.values.filterTo(mutableSetOf()) { it.awaits(visible) }
        if (unverified.isNotEmpty()) deferred[date] = unverified
        val candidate = candidates[replacementId]
        if (!hasDeletion && (candidate == null || candidate.awaits(visible))) {
            if (hasTrackedEdit && replacementId != trackedId) return WeightCorrectionResult.ChangedDuringReview
            // A new reading only matters if it is still the latest native reading for the date.
            continue
        }
        days[date] = DailyTotals(weightKg = weight, weightSourceId = replacementId)
    }
    val finalAccess = client.permissionController.getGrantedPermissions()
    if (ReviewedMetric.WEIGHT.readPermission !in finalAccess) return WeightCorrectionResult.NeedWeightAccess
    if (historyDatesRead.isNotEmpty() && PERMISSION_READ_HEALTH_DATA_HISTORY !in finalAccess) {
        return WeightCorrectionResult.NeedHistoryAccess
    }
    if (deferred.values.sumOf { it.size } > MAX_DEFERRED_WEIGHT_EVIDENCE) return WeightCorrectionResult.ChangedDuringReview
    return if (days.isEmpty()) {
        WeightCorrectionResult.Continue(changePage.nextChangesToken, changePage.hasMore, hasMovedWeights = hasMovedWeights,
            deferredWeightEvidence = deferred)
    } else {
        WeightCorrectionResult.Review(changePage.nextChangesToken, days,
            requiresHistory = days.keys.any(historyDatesRead::contains), hasMovedWeights = hasMovedWeights,
            deferredWeightEvidence = deferred.takeUnless { it == monitor.deferredWeightEvidence })
    }
}


internal suspend fun HealthQueueState.stageReviewedWeightCorrection(
    client: HealthConnectClient,
    zone: ZoneId,
    review: WeightCorrectionResult.Review,
    clock: Clock = Clock.systemUTC(),
    isForeground: () -> Boolean,
): HealthQueueState? {
    val monitor = weightMonitor ?: return null
    if (pending != null || monitor.zoneId != zone.id || review.days.isEmpty() ||
        !monitor.sourceIds.keys.containsAll(review.days.keys)) return null

    val windows = review.days.keys.map { it.reportingDay(zone) ?: return null }
    fun hasSameReportingScope(now: Instant): Boolean =
        windows.all { it.dayEnd <= now } &&
            (windows.any { it.dayStart < now.minus(defaultWeightHistory) } == review.requiresHistory)

    suspend fun hasReadAccess(): Boolean {
        val granted = client.permissionController.getGrantedPermissions()
        return ReviewedMetric.WEIGHT.readPermission in granted && (!review.requiresHistory ||
            (PERMISSION_READ_HEALTH_DATA_HISTORY in granted && HealthConnectReader.historyAvailable(client)))
    }

    if (!isForeground() || !hasSameReportingScope(clock.instant()) || !hasReadAccess()) return null
    for (day in windows) {
        currentCoroutineContext().ensureActive()
        if (!isForeground()) return null
        val expected = review.days.getValue(day.date)
        val current = HealthConnectReader.latestWeight(client, day)
        // An empty reread can only confirm a removal that the owner already reviewed.
        val unchanged = if (expected.clearWeight) current == null else current != null &&
            current.metadata.id == expected.weightSourceId && current.weight.inKilograms == expected.weightKg
        if (!unchanged) return null
    }
    if (!hasReadAccess() || !isForeground() || !hasSameReportingScope(clock.instant())) return null
    currentCoroutineContext().ensureActive()
    // Keep the original cursor so a newly observed provider change cannot be skipped.
    return queueReport(zone, review.days, review.requiresHistory, nextWeightToken = review.token,
        nextWeightEvidence = review.deferredWeightEvidence)
}
