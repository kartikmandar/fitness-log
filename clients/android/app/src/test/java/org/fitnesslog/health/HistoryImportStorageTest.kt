package org.fitnesslog.health

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class HistoryImportStorageTest {
    private val zone = ZoneId.of("Europe/Rome")
    private val key = "10000000-0000-4000-8000-000000000001"
    private val first = LocalDate.of(2020, 1, 1)
    private val history = HistoryImportProgress(
        first = first,
        last = first.plusDays(310),
        nextDay = first.plusDays(90),
        zoneId = zone.id,
        allowedMeasurements = setOf(ReviewedMetric.WEIGHT.readPermission, ReviewedMetric.STEPS.readPermission,
            ReviewedMetric.SLEEP.readPermission),
        requiresHistoryAccess = true,
        includeSleepStages = true,
        updatedDays = 17,
    )

    @Test
    fun oldQueueHasNoCheckpointAndStillRoundTrips() {
        assertEquals(HealthQueueState(nextSequence = 7L), decodeHealthQueueState("""{"nextSequence":7}"""))
        val state = HealthQueueState().queueReport(zone, mapOf(first to DailyTotals(steps = 42))) { key }
        val encoded = encodeHealthQueueState(state)

        assertFalse(JSONObject(encoded).has("historyImport"))
        assertEquals(state, decodeHealthQueueState(encoded))
    }

    @Test
    fun historyCheckpointRoundTripsWithSparseBatchAndWeightSourceBookkeeping() {
        assertEquals(history.nextDay.plusDays(89), history.chunkEnd)
        val nearbyDay = history.nextDay.plusDays(3)
        val original = HealthQueueState(weightMonitor = WeightChangeMonitor("weight-token", zone.id)).queueReport(
            zone, mapOf(nearbyDay to DailyTotals(weightKg = 76.0, weightSourceId = "sample-id"),
                history.chunkEnd to DailyTotals(steps = 0)), requiresHistoryAccess = true,
        ) { key }
        val state = original.copy(historyImport = history, conflictExpected = 7L)
        val encoded = encodeHealthQueueState(state)
        val data = JSONObject(encoded)
        val permissions = data.getJSONObject("historyImport").getJSONArray("allowedMeasurements")

        assertEquals(history.allowedMeasurements.sorted(), (0 until permissions.length()).map(permissions::getString))
        assertEquals(JSONObject(encodeHealthQueueState(original)).getJSONObject("pending").toString(),
            data.getJSONObject("pending").toString())
        assertEquals(state, decodeHealthQueueState(encoded))
    }

    @Test
    fun finalChunkStopsAtTheLastSupportedDateAndAllowsSkippedDays() {
        val last = LocalDate.of(9999, 12, 31)
        val progress = history.copy(first = last.minusDays(12), nextDay = last.minusDays(2), last = last, updatedDays = 0)
        val state = HealthQueueState(historyImport = progress)

        assertEquals(last, progress.chunkEnd)
        assertEquals(state, decodeHealthQueueState(encodeHealthQueueState(state)))
    }

    @Test
    fun invalidCheckpointsCannotBeSaved() {
        val steps = setOf(ReviewedMetric.STEPS.readPermission)
        val invalid = listOf(
            history.copy(first = firstHealthDate.minusDays(1)),
            history.copy(last = LocalDate.of(10000, 1, 1)),
            history.copy(last = history.nextDay.minusDays(1)),
            history.copy(nextDay = first.minusDays(1)),
            history.copy(updatedDays = -1),
            history.copy(updatedDays = 91),
            history.copy(zoneId = " Europe/Rome "),
            history.copy(zoneId = "+02:00"),
            history.copy(allowedMeasurements = emptySet(), includeSleepStages = false),
            history.copy(allowedMeasurements = steps + "android.permission.health.READ_HEALTH_DATA_HISTORY",
                includeSleepStages = false),
            history.copy(allowedMeasurements = steps),
        )
        for (progress in invalid) {
            assertThrows(IllegalArgumentException::class.java) {
                encodeHealthQueueState(HealthQueueState(historyImport = progress))
            }
        }
    }

    @Test
    fun malformedCheckpointIsRejectedDuringDecode() {
        val encoded = encodeHealthQueueState(HealthQueueState(historyImport = history))
        val steps = ReviewedMetric.STEPS.readPermission
        val corruptions = listOf<(JSONObject) -> Unit>(
            { it.getJSONObject("historyImport").put("first", "2020-02-31") },
            { it.getJSONObject("historyImport").put("first", "+02020-01-01") },
            { it.getJSONObject("historyImport").put("updatedDays", 1.5) },
            { it.getJSONObject("historyImport").put("requiresHistoryAccess", "true") },
            { it.getJSONObject("historyImport").put("allowedMeasurements", JSONArray(listOf(steps, steps))) },
            { it.getJSONObject("historyImport").put("unexpected", true) },
            { it.put("historyImport", JSONObject.NULL) },
        )
        for (corrupt in corruptions) {
            val queue = JSONObject(encoded)
            corrupt(queue)
            assertThrows(IllegalStateException::class.java) { decodeHealthQueueState(queue.toString()) }
        }
    }

    @Test
    fun pendingBatchMustMatchTheActiveDateWindowZoneAndHistoryPermission() {
        val inWindow = history.nextDay
        val invalid = listOf(
            batch(inWindow.minusDays(1)),
            batch(history.chunkEnd.plusDays(1)),
            batch(inWindow, ZoneId.of("UTC")),
            batch(inWindow, requiresHistoryAccess = false),
        )
        for (state in invalid) {
            assertThrows(IllegalArgumentException::class.java) {
                encodeHealthQueueState(state.copy(historyImport = history))
            }
            val serialized = JSONObject(encodeHealthQueueState(state))
            serialized.put("historyImport", JSONObject(encodeHealthQueueState(HealthQueueState(historyImport = history)))
                .getJSONObject("historyImport"))
            assertThrows(IllegalStateException::class.java) { decodeHealthQueueState(serialized.toString()) }
        }
    }

    @Test
    fun activeImportRejectsAutomaticAndWeightCorrectionBatches() {
        val activeProgress = history.copy(requiresHistoryAccess = false)
        val automatic = HealthQueueState().queueReport(zone, mapOf(history.nextDay to DailyTotals(steps = 42)),
            automaticConsentId = key) { key }
        val correction = HealthQueueState(weightMonitor = WeightChangeMonitor("initial-token", zone.id)).queueReport(
            zone, mapOf(history.nextDay to DailyTotals(clearWeight = true)), nextWeightToken = "correction-token",
        ) { key }

        for (state in listOf(automatic, correction)) {
            assertEquals(state, decodeHealthQueueState(encodeHealthQueueState(state)))
            assertThrows(IllegalArgumentException::class.java) {
                encodeHealthQueueState(state.copy(historyImport = activeProgress))
            }
        }
    }

    @Test
    fun storedImportRejectsMeasurementsOutsideTheApprovedCategories() {
        val scope = history.copy(allowedMeasurements = setOf(ReviewedMetric.STEPS.readPermission), includeSleepStages = false)
        val state = HealthQueueState().queueReport(zone, mapOf(history.nextDay to DailyTotals(steps = 42, proteinG = 0.0)),
            requiresHistoryAccess = true) { key }

        assertPendingRejectedForHistory(state, scope)
        val approved = state.copy(historyImport = scope.copy(allowedMeasurements =
            scope.allowedMeasurements + ReviewedMetric.NUTRITION.readPermission))
        assertEquals(approved, decodeHealthQueueState(encodeHealthQueueState(approved)))
    }

    @Test
    fun storedImportRequiresSeparateApprovalForSleepStages() {
        val scope = history.copy(includeSleepStages = false)
        val staged = DailyTotals(sleepMinutes = 395, sleepStages = DailySleepStages(241, 53, 65, 36))
        val state = HealthQueueState().queueReport(zone, mapOf(history.nextDay to staged), requiresHistoryAccess = true) { key }

        assertPendingRejectedForHistory(state, scope)
        val approved = state.copy(historyImport = history)
        assertEquals(approved, decodeHealthQueueState(encodeHealthQueueState(approved)))
        val durationOnly = HealthQueueState().queueReport(zone,
            mapOf(history.nextDay to staged.copy(sleepStages = null)), requiresHistoryAccess = true) { key }
            .copy(historyImport = scope)
        assertEquals(durationOnly, decodeHealthQueueState(encodeHealthQueueState(durationOnly)))
    }

    @Test
    fun storedImportRejectsServerFieldsThatCoverageCannotAccountFor() {
        val state = batch(history.nextDay)
        val pending = checkNotNull(state.pending)
        val untrackedFields = listOf<(JSONObject) -> Unit>(
            { it.put("health", JSONObject().put("restingEnergyKcal", 420.0)) },
            { it.put("health", JSONObject().put("activeEnergyKcal", JSONObject.NULL)) },
            { it.put("sleepMinutes", JSONObject.NULL) },
        )
        for (addUntrackedField in untrackedFields) {
            val body = JSONObject(pending.body)
            addUntrackedField(body.getJSONObject("days").getJSONObject(history.nextDay.toString()))
            assertPendingRejectedForHistory(state.copy(pending = pending.copy(body = body.toString())), history)
        }
    }

    private fun assertPendingRejectedForHistory(state: HealthQueueState, scope: HistoryImportProgress) {
        assertThrows(IllegalArgumentException::class.java) { encodeHealthQueueState(state.copy(historyImport = scope)) }
        val legacy = encodeHealthQueueState(state)
        assertEquals(state, decodeHealthQueueState(legacy))
        val checkpoint = JSONObject(encodeHealthQueueState(HealthQueueState(historyImport = scope))).getJSONObject("historyImport")
        assertThrows(IllegalStateException::class.java) {
            decodeHealthQueueState(JSONObject(legacy).put("historyImport", checkpoint).toString())
        }
    }

    private fun batch(day: LocalDate, zone: ZoneId = this.zone, requiresHistoryAccess: Boolean = true) =
        HealthQueueState().queueReport(zone, mapOf(day to DailyTotals(steps = 42)), requiresHistoryAccess) { key }
}
