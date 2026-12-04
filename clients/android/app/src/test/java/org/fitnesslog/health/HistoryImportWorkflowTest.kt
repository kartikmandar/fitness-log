package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.response.ReadRecordsResponse
import androidx.health.connect.client.testing.AggregationResult
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.FakePermissionController
import androidx.health.connect.client.testing.stubs.Stub
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.time.Duration
import java.time.LocalDate
import java.time.ZoneId

class HistoryImportWorkflowTest {
    @Test
    fun moreThanNinetyDaysUseBoundedChunksAndAnEmptyChunkDoesNotConsumeASequence() = runBlocking {
        val run = Fixture(plan(size = 205))
        run.reader = { chunk ->
            when (chunk.nextDay) {
                first -> mapOf(first.plusDays(89) to DailyTotals(steps = 0))
                first.plusDays(90) -> mapOf(chunk.nextDay to DailyTotals())
                else -> mapOf(chunk.nextDay to DailyTotals(steps = 800))
            }
        }
        run.response = { batch -> HealthBatchResult.Accepted(batch.sequence, if (batch.sequence == 1L) 0 else 1) }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 2), run.sync())
        assertEquals(listOf(first to first.plusDays(89), first.plusDays(90) to first.plusDays(179),
            first.plusDays(180) to first.plusDays(204)), run.reads.map { it.nextDay to it.chunkEnd })
        assertEquals(listOf(1L, 2L), run.uploads.map { it.sequence })
        assertEquals(listOf(listOf(first.plusDays(89)), listOf(first.plusDays(180))), run.uploads.map { it.bodyDates() })
        assertEquals(listOf(
            HistoryImportReport(HistoryImportStatus.RUNNING, first.plusDays(90), 0, 1),
            HistoryImportReport(HistoryImportStatus.RUNNING, first.plusDays(180), 0, 1),
        ), run.progress)
        assertEquals(HealthQueueState(nextSequence = 3), run.state)
    }

    @Test
    fun interruptedHistoryBatchWaitsForRestoredPastDataAccessThenReplaysBeforeReadingMore() = runBlocking {
        val grants = setOf(steps, ReviewedMetric.NUTRITION.readPermission, history)
        val run = Fixture(plan(size = 100, grants = grants - history, olderAccess = true), grants)
        run.reader = { chunk ->
            mapOf(chunk.nextDay to DailyTotals(vitaminDUg = 25.0, ironMg = 0.0, magnesiumMg = 0.0, vitaminCMg = 62.1255))
        }
        run.response = { throw IOException("fixture response lost") }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        val stalled = checkNotNull(run.state.pending)
        assertEquals(stalled, run.uploads.single())
        assertEquals(first, run.state.historyImport?.nextDay)
        val saved = encodeHealthQueueState(run.state)
        val revoked = Fixture(decodeHealthQueueState(saved), grants - history)
        assertEquals(HistoryImportReport(HistoryImportStatus.NEEDS_ACCESS, first, 0, 0), revoked.sync())
        assertEquals(saved, encodeHealthQueueState(revoked.state))
        assertTrue(revoked.writes.isEmpty())
        assertTrue(revoked.reads.isEmpty())
        assertTrue(revoked.uploads.isEmpty())

        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(revoked.state)), grants)
        resumed.reader = { chunk ->
            assertEquals(stalled, resumed.uploads.first())
            mapOf(chunk.nextDay to DailyTotals(steps = 650))
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 2, 2), resumed.sync())
        assertEquals(stalled, resumed.uploads.first())
        assertEquals(listOf(first.plusDays(90)), resumed.reads.map { it.nextDay })
        assertEquals(HealthQueueState(nextSequence = 3), resumed.state)
    }

    @Test
    fun reportingTimezoneIsCheckedBeforeEveryFreshHistoryChunk() = runBlocking {
        val run = Fixture(plan(size = 100))
        var zoneChecks = 0
        run.serverZone = { if (++zoneChecks == 1) zone else ZoneId.of("UTC") }

        assertEquals(HistoryImportReport(HistoryImportStatus.REPORTING_TIMEZONE_CHANGED, first.plusDays(90), 1, 1), run.sync())
        assertEquals(2, zoneChecks)
        assertEquals(listOf(first), run.reads.map { it.nextDay })
        assertEquals(1, run.uploads.size)
        assertEquals(2L, run.state.nextSequence)
        assertEquals(first.plusDays(90), run.state.historyImport?.nextDay)
        assertNull(run.state.pending)
    }

    @Test
    fun reportingTimezoneWaitsForAnExactHistoryReplayAndPreservesRejectedRequest() = runBlocking {
        val staged = plan(size = 100).queueReport(zone, mapOf(first to DailyTotals(steps = 456)))
        val saved = checkNotNull(staged.pending)
        val encoded = encodeHealthQueueState(staged)
        val changedZone = ZoneId.of("UTC")
        val rejected = Fixture(decodeHealthQueueState(encoded))
        rejected.serverZone = { error("An exact saved replay must precede the fresh check") }
        rejected.response = { throw HealthReportingTimezoneChanged(changedZone, it.sequence) }
        assertEquals(HistoryImportReport(HistoryImportStatus.REPORTING_TIMEZONE_CHANGED, first, 0, 0), rejected.sync())
        assertEquals(listOf(saved), rejected.uploads)
        assertEquals(encoded, encodeHealthQueueState(rejected.state))
        assertTrue(rejected.reads.isEmpty())
        assertTrue(rejected.writes.isEmpty())

        val accepted = Fixture(decodeHealthQueueState(encoded))
        accepted.serverZone = {
            assertEquals(listOf(saved), accepted.uploads)
            assertEquals(2L, accepted.state.nextSequence)
            changedZone
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.REPORTING_TIMEZONE_CHANGED, first.plusDays(90), 1, 1), accepted.sync())
        assertEquals(first.plusDays(90), accepted.state.historyImport?.nextDay)
        assertNull(accepted.state.pending)
        assertTrue(accepted.reads.isEmpty())
    }

    @Test
    fun acceptingFinalHistoryChunkDirectlyClearsTheCursorAndMovesTheSequence() {
        val saved = plan().queueReport(zone, mapOf(first to DailyTotals(steps = 456)))
        assertThrows(IllegalStateException::class.java) { saved.advanceHistoryChunk(null) }
        assertThrows(IllegalStateException::class.java) { saved.advanceHistoryChunk(HealthBatchResult.Accepted(1L, 2)) }
        assertEquals(HealthQueueState(nextSequence = 2L), saved.advanceHistoryChunk(HealthBatchResult.Accepted(1L, 1)))
    }

    @Test
    fun unavailableRmssdCapabilityStopsFreshDatesAndNeverBlocksAnExactPendingReplay() = runBlocking {
        val grants = setOf(steps, ReviewedMetric.HRV_RMSSD.readPermission)
        val initial = plan(size = 100, grants = grants)
        val unconfirmed = Fixture(initial, grants)
        assertEquals(HistoryImportReport(HistoryImportStatus.HRV_RMSSD_UNAVAILABLE, first, 0, 0), unconfirmed.sync())
        assertEquals(initial, unconfirmed.state)
        assertTrue(unconfirmed.reads.isEmpty())
        assertTrue(unconfirmed.uploads.isEmpty())
        assertTrue(unconfirmed.writes.isEmpty())

        val original = Fixture(unconfirmed.state, grants)
        original.hrvCapability = { true }
        original.reader = { chunk -> mapOf(chunk.nextDay to DailyTotals(steps = 99, hrvRmssdMs = 47.5)) }
        original.response = { throw IOException("response lost") }
        assertTrue(runCatching { original.sync() }.exceptionOrNull() is IOException)
        val pending = checkNotNull(original.state.pending)

        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(original.state)), grants)
        resumed.hrvCapability = {
            assertEquals(listOf(pending), resumed.uploads)
            assertEquals(first.plusDays(90), resumed.state.historyImport?.nextDay)
            false
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.HRV_RMSSD_UNAVAILABLE, first.plusDays(90), 1, 1), resumed.sync())
        assertEquals(listOf(pending), resumed.uploads)
        assertNull(resumed.state.pending)
        assertTrue(resumed.reads.isEmpty())

        val recovered = Fixture(decodeHealthQueueState(encodeHealthQueueState(resumed.state)), grants)
        recovered.hrvCapability = { true }
        recovered.reader = { chunk -> mapOf(chunk.nextDay to DailyTotals(hrvRmssdMs = 62.25)) }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 2, 1), recovered.sync())
        assertEquals(listOf(first.plusDays(90)), recovered.reads.map { it.nextDay })
        assertEquals(2L, recovered.uploads.single().sequence)
        assertEquals(HealthQueueState(nextSequence = 3), recovered.state)
    }

    @Test
    fun missingTotalEnergyCapabilityPausesFreshDaysButPreservesTheExactPendingBatch() = runBlocking {
        val grants = setOf(steps, ReviewedMetric.TOTAL_ENERGY.readPermission)
        val initial = plan(size = 100, grants = grants)
        val original = Fixture(initial, grants)
        assertEquals(HistoryImportReport(HistoryImportStatus.TOTAL_ENERGY_UNAVAILABLE, first, 0, 0), original.sync())
        assertEquals(initial, original.state)
        assertTrue(original.reads.isEmpty())
        original.totalEnergyCapability = { true }
        original.reader = { chunk -> mapOf(chunk.nextDay to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(1957.25, 3600))) }
        original.response = { throw IOException("response lost") }
        assertTrue(runCatching { original.sync() }.exceptionOrNull() is IOException)
        val pending = checkNotNull(original.state.pending)
        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(original.state)), grants)
        assertEquals(HistoryImportReport(HistoryImportStatus.TOTAL_ENERGY_UNAVAILABLE, first.plusDays(90), 1, 1), resumed.sync())
        assertEquals(listOf(pending), resumed.uploads)
        assertTrue(resumed.reads.isEmpty())
    }

    @Test
    fun revokingAnyApprovedGrantDuringAnEmptyReadStopsBeforeSkippingItsDates() = runBlocking {
        val initial = plan(size = 100, grants = setOf(steps, sleep), olderAccess = true)
        for (revoked in setOf(steps, sleep, history)) {
            val run = Fixture(initial, setOf(steps, sleep, history))
            run.reader = {
                run.granted -= revoked
                emptyMap()
            }
            assertEquals(HistoryImportReport(HistoryImportStatus.NEEDS_ACCESS, first, 0, 0), run.sync())
            assertEquals(initial, run.state)
            assertTrue(run.writes.isEmpty())
            assertTrue(run.uploads.isEmpty())
        }
    }

    @Test
    fun olderGrantAddedInFlightIsSavedAndTheUnsavedChunkIsReadAgain() = runBlocking {
        val run = Fixture(plan())
        run.reader = { chunk ->
            if (!chunk.requiresHistoryAccess) {
                run.granted += history
                mapOf(chunk.nextDay to DailyTotals(steps = 76))
            } else {
                assertTrue(run.state.historyImport?.requiresHistoryAccess == true)
                assertNull(run.state.pending)
                mapOf(chunk.nextDay to DailyTotals(steps = 99))
            }
        }
        run.response = { throw IOException("fixture response lost") }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        assertEquals(listOf(false, true), run.reads.map { it.requiresHistoryAccess })
        assertTrue(run.state.historyImport?.requiresHistoryAccess == true)
        val stalled = checkNotNull(run.state.pending)
        assertTrue(stalled.requiresHistoryAccess)
        assertEquals(99, JSONObject(stalled.body).getJSONObject("days").getJSONObject(first.toString()).getInt("steps"))
        val retry = Fixture(run.state, setOf(steps))
        assertEquals(HistoryImportStatus.NEEDS_ACCESS, retry.sync().status)
        assertEquals(run.state, retry.state)
        assertTrue(retry.reads.isEmpty())
        assertTrue(retry.uploads.isEmpty())
        retry.granted += history
        assertEquals(HistoryImportStatus.COMPLETED, retry.sync().status)
        assertEquals(listOf(stalled), retry.uploads)
    }

    @Test
    fun olderGrantAddedAfterAnUncertainSendDoesNotChangeTheSavedBatch() = runBlocking {
        val run = Fixture(plan(size = 100))
        run.response = { throw IOException("fixture response lost") }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        val stalled = checkNotNull(run.state.pending)
        val retry = Fixture(run.state, setOf(steps, history))
        assertEquals(HistoryImportStatus.COMPLETED, retry.sync().status)
        assertEquals(stalled, retry.uploads.first())
        assertFalse(retry.uploads.first().requiresHistoryAccess)
        assertTrue(retry.uploads.last().requiresHistoryAccess)
        assertEquals(listOf(first.plusDays(90)), retry.reads.map { it.nextDay })
    }

    @Test
    fun sleepStageSharingNarrowsNewReadsAndNeverExpandsDeniedApproval() = runBlocking {
        for (approved in listOf(false, true)) {
            val run = Fixture(plan(grants = setOf(sleep), includeStages = approved), setOf(sleep))
            run.stagesShared = !approved
            run.reader = { chunk ->
                assertFalse(chunk.includeSleepStages)
                mapOf(chunk.nextDay to DailyTotals(sleepMinutes = 395))
            }
            assertEquals(HistoryImportStatus.COMPLETED, run.sync(sleepStagesSupported = {
                error("A duration-only history does not require sleep-stage capability discovery.")
            }).status)
            assertEquals(0, run.uploads.single().coverage(zone).sleepStageDays)
        }
        val narrowed = Fixture(plan(grants = setOf(sleep), includeStages = true), setOf(sleep))
        narrowed.stagesShared = true
        narrowed.reader = { chunk ->
            assertTrue(chunk.includeSleepStages)
            narrowed.stagesShared = false
            mapOf(chunk.nextDay to stagedSleep)
        }
        assertEquals(HistoryImportStatus.COMPLETED, narrowed.sync().status)
        assertEquals(0, narrowed.uploads.single().coverage(zone).sleepStageDays)
    }

    @Test
    fun persistedSleepStageBatchWaitsForCurrentSharingAndReplaysUnchanged() = runBlocking {
        val run = Fixture(plan(grants = setOf(sleep), includeStages = true), setOf(sleep))
        run.stagesShared = true
        run.reader = { chunk -> mapOf(chunk.nextDay to stagedSleep) }
        run.response = { throw IOException("fixture response lost") }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        val stalled = checkNotNull(run.state.pending)
        assertEquals(1, stalled.coverage(zone).sleepStageDays)
        val retry = Fixture(run.state, setOf(sleep))
        assertEquals(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE, retry.sync().status)
        assertEquals(run.state, retry.state)
        assertTrue(retry.writes.isEmpty())
        retry.stagesShared = true
        assertEquals(HistoryImportStatus.COMPLETED, retry.sync().status)
        assertEquals(listOf(stalled), retry.uploads)
        assertTrue(retry.reads.isEmpty())
    }

    @Test
    fun approvedSleepStagesWaitForServerSupportInsteadOfSkippingDates() = runBlocking {
        val initial = plan(size = 91, grants = setOf(sleep), includeStages = true)
        val settings = PairingSettings.parse("https://fitness.example.org:8443", zone.id)
        val token = "h1_" + "d".repeat(22) + "." + "s".repeat(43)
        val replies = listOf(FixtureConnection(200, """{"sleepStages":false}"""), FixtureConnection(404, ""))
        for (unavailable in replies) {
            val stalled = Fixture(initial, setOf(sleep))
            stalled.stagesShared = true
            val result = stalled.sync(sleepStagesSupported = {
                HealthUploader.readResumableHistoryCapabilities(settings, token) { unavailable }.sleepStages
            })
            assertEquals(HistoryImportReport(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE, first, 0, 0), result)
            assertEquals(encodeHealthQueueState(initial), encodeHealthQueueState(stalled.state))
            assertTrue(stalled.writes.isEmpty())
            assertTrue(stalled.uploads.isEmpty())
            assertTrue(stalled.reads.isEmpty())
            assertTrue(unavailable.disconnected)
        }

        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(initial)), setOf(sleep))
        resumed.stagesShared = true
        resumed.reader = { chunk ->
            assertTrue(chunk.includeSleepStages)
            if (chunk.nextDay == first) mapOf(first to stagedSleep) else emptyMap()
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1), resumed.sync())
        assertEquals(listOf(first, first.plusDays(90)), resumed.reads.map { it.nextDay })
        assertEquals(listOf(first), resumed.uploads.single().bodyDates())
        assertEquals(1, resumed.uploads.single().coverage(zone).sleepStageDays)
    }

    @Test
    fun transientCapabilityFailureLeavesApprovedStagesAtTheOriginalHistoryWindow() = runBlocking {
        val initial = plan(size = 91, grants = setOf(sleep), includeStages = true)
        val settings = PairingSettings.parse("https://fitness.example.org:8443", zone.id)
        val token = "h1_" + "d".repeat(22) + "." + "s".repeat(43)
        val replies = listOf(FixtureConnection(503, ""), FixtureConnection(200, "{"),
            FixtureConnection(200, "<html>Unavailable</html>", mimeType = "text/html"))
        for (unavailable in replies) {
            val stalled = Fixture(initial, setOf(sleep))
            stalled.stagesShared = true
            val failure = runCatching {
                stalled.sync(sleepStagesSupported = {
                    HealthUploader.readResumableHistoryCapabilities(settings, token) { unavailable }.sleepStages
                })
            }.exceptionOrNull()
            assertTrue(failure is RetryableHealthCapabilitiesFailure)
            assertTrue(unavailable.disconnected)
            assertEquals(encodeHealthQueueState(initial), encodeHealthQueueState(stalled.state))
            assertTrue(stalled.reads.isEmpty())
            assertTrue(stalled.uploads.isEmpty())
            assertTrue(stalled.writes.isEmpty())
        }

        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(initial)), setOf(sleep))
        resumed.stagesShared = true
        val available = FixtureConnection(200, """{"sleepStages":true}""")
        var capabilities: HealthCapabilities? = null
        resumed.reader = { chunk ->
            assertTrue(chunk.includeSleepStages)
            if (chunk.nextDay == first) mapOf(first to stagedSleep) else emptyMap()
        }
        val result = resumed.sync(sleepStagesSupported = {
            val saved = capabilities ?: HealthUploader.readResumableHistoryCapabilities(settings, token) { available }
                .also { capabilities = it }
            saved.sleepStages
        })
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1), result)
        assertEquals(listOf(first, first.plusDays(90)), resumed.reads.map { it.nextDay })
        assertEquals(1, resumed.uploads.single().coverage(zone).sleepStageDays)
        assertEquals(listOf(first), resumed.uploads.single().bodyDates())
        assertEquals(HealthQueueState(nextSequence = 2), resumed.state)
    }

    @Test
    fun failedSecondStagePageKeepsHistoryStateAndResumeRereadsTheSameDates() = runBlocking {
        val initial = plan(size = 91, grants = setOf(sleep), olderAccess = true, includeStages = true)
        val granted = setOf(sleep, history)
        val permissions = FakePermissionController(grantAll = false).apply { grantPermissions(granted) }
        val client = FakeHealthConnectClient(permissionController = permissions)
        val day = checkNotNull(first.reportingDay(zone))
        val start = day.sleepStart.plusSeconds(60)
        val end = start.plusSeconds(3_600)
        val session = SleepSessionRecord(start, null, end, null, metadata = Metadata.manualEntry(),
            stages = listOf(SleepSessionRecord.Stage(start, end, SleepSessionRecord.STAGE_TYPE_LIGHT)))
        var secondPageFails = true
        val tokens = mutableListOf<String?>()
        client.overrides.readRecords = Stub { request ->
            if (checkNotNull(request.timeRangeFilter.startTime) >= day.sleepEnd) ReadRecordsResponse(emptyList(), null)
            else {
                tokens += request.pageToken
                when (request.pageToken) {
                    null -> ReadRecordsResponse(listOf(session), "next")
                    "next" -> {
                        if (secondPageFails) throw IOException("fixture lost the second page")
                        ReadRecordsResponse(emptyList(), null)
                    }
                    else -> error("Unrecognized page token")
                }
            }
        }
        val duration = SleepSessionRecord.SLEEP_DURATION_TOTAL
        val dayRequest = AggregateRequest(setOf(duration), TimeRangeFilter.between(day.sleepStart, day.sleepEnd))
        client.overrides.aggregate = Stub { request ->
            AggregationResult(metrics = if (request == dayRequest) mapOf(duration to Duration.ofMinutes(395)) else emptyMap())
        }
        val read: suspend (HistoryImportProgress) -> Map<LocalDate, DailyTotals> = { chunk ->
            val range = ReportingDateRange.parse(chunk.nextDay.toString(), chunk.chunkEnd.toString(), first.plusYears(1))
            HealthConnectReader.readHistory(client, zone, range, includeSleepStages = chunk.includeSleepStages,
                allowedMeasurements = chunk.allowedMeasurements, failOnSleepStageReadError = true)
        }

        val stalled = Fixture(initial, granted).apply { stagesShared = true; reader = read }
        assertTrue(runCatching { stalled.sync() }.exceptionOrNull() is SleepStageReadFailure)
        assertEquals(listOf(first), stalled.reads.map { it.nextDay })
        assertEquals(encodeHealthQueueState(initial), encodeHealthQueueState(stalled.state))
        assertTrue(stalled.writes.isEmpty())
        assertTrue(stalled.uploads.isEmpty())

        secondPageFails = false
        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(stalled.state)), granted)
            .apply { stagesShared = true; reader = read }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1), resumed.sync())
        assertEquals(listOf(first, first.plusDays(90)), resumed.reads.map { it.nextDay })
        assertEquals(listOf(null, "next", null, "next"), tokens)
        val batch = resumed.uploads.single()
        assertEquals(HealthUploader.encodeBatch(zone, 1,
            mapOf(first to DailyTotals(sleepMinutes = 395, sleepStages = DailySleepStages(60, 0, 0, 0)))), batch.body)
        assertEquals(HealthQueueState(nextSequence = 2), resumed.state)
    }

    @Test
    fun conflictStopsAtItsCursorAndExplicitFirstBatchReconciliationCanResume() = runBlocking {
        val run = Fixture(plan(size = 100))
        run.response = { HealthBatchResult.Conflict(5) }
        assertEquals(HistoryImportReport(HistoryImportStatus.CONFLICT, first, 0, 0), run.sync())
        val conflicted = run.state
        assertEquals(5L, conflicted.conflictExpected)
        assertEquals(HistoryImportStatus.CONFLICT, run.sync().status)
        assertEquals(HistoryImportStatus.CONFLICT, run.sync(retryConflictedBatch = true).status)
        assertEquals(conflicted, run.state)
        assertEquals(1, run.uploads.size)
        val corrected = conflicted.resumeFirstBatch()
        assertEquals(conflicted.historyImport, corrected.historyImport)
        val retry = Fixture(corrected)
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 2, 2), retry.sync())
        assertEquals(listOf(5L, 6L), retry.uploads.map { it.sequence })
        assertEquals(listOf(first.plusDays(90)), retry.reads.map { it.nextDay })
    }

    @Test
    fun deliberateResumeReplaysExactNonInitialConflictAgainstTheRestoredServer() = runBlocking {
        val run = Fixture(plan().copy(nextSequence = 8L))
        run.response = { HealthBatchResult.Conflict(4) }
        assertEquals(HistoryImportStatus.CONFLICT, run.sync().status)
        val conflicted = run.state
        val stalled = checkNotNull(conflicted.pending)
        assertNull(conflicted.initialResumeSequence)

        val resumed = Fixture(decodeHealthQueueState(encodeHealthQueueState(conflicted)))
        assertEquals(HistoryImportStatus.CONFLICT, resumed.sync().status)
        assertTrue(resumed.uploads.isEmpty())
        assertTrue(resumed.writes.isEmpty())
        resumed.response = { batch ->
            assertEquals(conflicted, resumed.state)
            assertEquals(stalled, batch)
            HealthBatchResult.Accepted(batch.sequence, 1)
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1),
            resumed.sync(retryConflictedBatch = true))
        assertEquals(listOf(stalled), resumed.uploads)
        assertTrue(resumed.reads.isEmpty())
        assertEquals(HealthQueueState(nextSequence = 9), resumed.state)
    }

    @Test
    fun pauseBeforeSendingKeepsPendingAndPauseDuringAcceptedSendStopsAtNextCursor() = runBlocking {
        val run = Fixture(plan(size = 100))
        run.afterSave = { if (it.pending != null) run.active = false }
        assertEquals(HistoryImportReport(HistoryImportStatus.PAUSED, first, 0, 0), run.sync())
        val stalled = checkNotNull(run.state.pending)
        assertTrue(run.uploads.isEmpty())
        val retry = Fixture(run.state)
        retry.response = {
            retry.active = false
            HealthBatchResult.Accepted(it.sequence, 1)
        }
        assertEquals(HistoryImportReport(HistoryImportStatus.PAUSED, first.plusDays(90), 1, 1), retry.sync())
        assertEquals(listOf(stalled), retry.uploads)
        assertTrue(retry.reads.isEmpty())
        assertNull(retry.state.pending)
        assertEquals(1, retry.state.historyImport?.updatedDays)
        val lastChunk = Fixture(retry.state)
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 2, 1), lastChunk.sync())
        assertEquals(listOf(first.plusDays(90)), lastChunk.reads.map { it.nextDay })
    }

    @Test
    fun unrelatedOrOversizeReceiptsKeepThePendingBatchAndCursor() = runBlocking {
        for (receipt in listOf(HealthBatchResult.Accepted(2, 1), HealthBatchResult.Accepted(1, 2))) {
            val run = Fixture(plan())
            run.response = { receipt }
            assertTrue(runCatching { run.sync() }.exceptionOrNull() is IllegalStateException)
            assertEquals(first, run.state.historyImport?.nextDay)
            assertEquals(run.uploads.single(), run.state.pending)
        }
    }

    @Test
    fun approvalRejectsPendingWorkOrInvalidDatesAndSnapshotsMeasurements() {
        val mutableGrants = mutableSetOf(steps)
        val snapshot = plan(grants = mutableGrants)
        mutableGrants += sleep
        assertEquals(setOf(steps), snapshot.historyImport?.allowedMeasurements)
        assertThrows(IllegalStateException::class.java) {
            snapshot.beginHistoryImport(first, first, zone, setOf(steps), false, false)
        }
        val pending = HealthQueueState().queueReport(zone, mapOf(first to DailyTotals(steps = 1)))
        assertThrows(IllegalStateException::class.java) {
            pending.beginHistoryImport(first, first, zone, setOf(steps), false, false)
        }
        assertThrows(IllegalArgumentException::class.java) {
            HealthQueueState().beginHistoryImport(first, first, zone, setOf(steps), false, false, today = first)
        }
        assertThrows(IllegalArgumentException::class.java) { plan(includeStages = true) }
    }

    @Test
    fun newlyGrantedMeasurementOrUnexpectedDateCannotLeakPastApprovedScope() = runBlocking {
        val initial = plan()
        for (day in listOf(first to DailyTotals(sleepMinutes = 411), first.plusDays(1) to DailyTotals(steps = 567))) {
            val run = Fixture(initial, setOf(steps, sleep))
            run.reader = { chunk ->
                assertEquals(setOf(steps), chunk.allowedMeasurements)
                mapOf(day)
            }
            assertTrue(runCatching { run.sync() }.exceptionOrNull() is IllegalStateException)
            assertEquals(initial, run.state)
            assertTrue(run.writes.isEmpty())
            assertTrue(run.uploads.isEmpty())
        }
    }

    @Test
    fun aPendingHistoryRetryRejectsMeasurementsWithoutCoverage() = runBlocking {
        val pendingState = plan().queueReport(zone, mapOf(first to DailyTotals(steps = 42)))
        val batch = checkNotNull(pendingState.pending)
        val body = JSONObject(batch.body)
        body.getJSONObject("days").getJSONObject(first.toString())
            .put("health", JSONObject().put("restingEnergyKcal", 420.0))
        val initial = pendingState.copy(pending = batch.copy(body = body.toString()))
        val run = Fixture(initial)

        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IllegalArgumentException)
        assertEquals(initial, run.state)
        assertTrue(run.reads.isEmpty())
        assertTrue(run.writes.isEmpty())
        assertTrue(run.uploads.isEmpty())
    }

    private class Fixture(var state: HealthQueueState, var granted: Set<String> = setOf(steps)) {
        var active = true
        var stagesShared = false
        var hrvCapability: suspend () -> Boolean = { false }
        var totalEnergyCapability: suspend () -> Boolean = { false }
        var serverZone: suspend () -> ZoneId? = { null }
        var reader: suspend (HistoryImportProgress) -> Map<LocalDate, DailyTotals> = {
            mapOf(it.nextDay to DailyTotals(steps = 123))
        }
        var response: suspend (PendingHealthBatch) -> HealthBatchResult = { HealthBatchResult.Accepted(it.sequence, 1) }
        var afterSave: (HealthQueueState) -> Unit = {}
        val reads = mutableListOf<HistoryImportProgress>()
        val writes = mutableListOf<HealthQueueState>()
        val uploads = mutableListOf<PendingHealthBatch>()
        val progress = mutableListOf<HistoryImportReport>()

        suspend fun sync(retryConflictedBatch: Boolean = false,
                         sleepStagesSupported: suspend () -> Boolean = { true }): HistoryImportReport = runHistoryImport(
            initial = state,
            permissions = { granted },
            read = { chunk ->
                reads += chunk
                reader(chunk)
            },
            save = { previous, next ->
                assertEquals(state, previous)
                state = decodeHealthQueueState(encodeHealthQueueState(next))
                writes += state
                afterSave(state)
            },
            upload = { batch, readPermissions ->
                readPermissions()
                assertEquals(state.pending, batch)
                uploads += batch
                response(batch)
            },
            shouldContinue = { active },
            onProgress = { progress += it },
            sharesSleepStages = { stagesShared },
            sleepStagesSupported = sleepStagesSupported,
            hrvRmssdAllowed = { hrvCapability() },
            totalEnergyAllowed = { totalEnergyCapability() },
            retryConflictedBatch = retryConflictedBatch,
            serverReportingTimezone = serverZone,
        )
    }

    private companion object {
        val zone: ZoneId = ZoneId.of("Europe/Rome")
        val first: LocalDate = LocalDate.parse("2024-01-01")
        val steps = ReviewedMetric.STEPS.readPermission
        val sleep = ReviewedMetric.SLEEP.readPermission
        val history = PERMISSION_READ_HEALTH_DATA_HISTORY
        val stagedSleep = DailyTotals(sleepMinutes = 395, sleepStages = DailySleepStages(241, 53, 65, 36))

        fun plan(size: Long = 1, grants: Set<String> = setOf(steps), olderAccess: Boolean = false,
                 includeStages: Boolean = false): HealthQueueState =
            HealthQueueState().beginHistoryImport(first, first.plusDays(size - 1), zone, grants, olderAccess, includeStages)

        fun PendingHealthBatch.bodyDates(): List<LocalDate> =
            JSONObject(body).getJSONObject("days").keys().asSequence().map(LocalDate::parse).sorted().toList()
    }
}
