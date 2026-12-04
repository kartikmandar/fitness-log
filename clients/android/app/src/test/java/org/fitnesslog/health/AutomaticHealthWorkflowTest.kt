package org.fitnesslog.health

import androidx.health.connect.client.aggregate.AggregationResultGroupedByDuration
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
import androidx.health.connect.client.testing.AggregationResult
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.FakePermissionController
import androidx.health.connect.client.testing.stubs.Stub
import androidx.health.connect.client.testing.stubs.stub
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.time.Clock
import java.time.Duration
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

class AutomaticHealthWorkflowTest {
    @Test
    fun backgroundGrantsCannotExpandAnEarlierAutomaticEnrollment() {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val onlyNewMeasurements = setOf(background, ReviewedMetric.HEART_RATE.readPermission, ReviewedMetric.DISTANCE.readPermission)
        assertEquals(setOf(background), scopedAutomaticPermissions(onlyNewMeasurements, originalAutomaticMeasurements))
        assertEquals(setOf(background, ReviewedMetric.HEART_RATE.readPermission),
            scopedAutomaticPermissions(onlyNewMeasurements, setOf(ReviewedMetric.HEART_RATE.readPermission)))
    }

    @Test
    fun nutritionHydrationAndGlucoseNeedSeparateAutomaticConsentEvenWhenAlreadyGranted() {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val steps = ReviewedMetric.STEPS.readPermission
        val nutrition = ReviewedMetric.NUTRITION.readPermission
        val nowGranted = setOf(background, steps, nutrition, ReviewedMetric.HYDRATION.readPermission,
            ReviewedMetric.BLOOD_GLUCOSE.readPermission)
        assertEquals(setOf(background, steps), scopedAutomaticPermissions(nowGranted, originalAutomaticMeasurements))
        assertEquals(setOf(background, steps, nutrition), scopedAutomaticPermissions(nowGranted, setOf(steps, nutrition)))
    }

    @Test
    fun automaticRecentExerciseUploadsTheExactDayWithoutAddingGrantsOrContextDates() = runBlocking {
        val exerciseGrant = ReviewedMetric.EXERCISE.readPermission
        val providerGrants = setOf(exerciseGrant, ReviewedMetric.STEPS.readPermission,
            PERMISSION_READ_HEALTH_DATA_HISTORY, PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND)
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(providerGrants)
        val client = FakeHealthConnectClient(permissionController = permissions)
        val start = date.atStartOfDay(zone).toInstant()
        val end = date.plusDays(1).atStartOfDay(zone).toInstant()
        val clock = Clock.fixed(end, zone)
        val length = Duration.between(start, end)
        val lookbackStart = start.minus(length)
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val targetRequest = AggregateGroupByDurationRequest(setOf(exercise),
            TimeRangeFilter.between(lookbackStart, end), length)
        val expectedRequests = completedReportingDays(zone, clock).mapTo(mutableSetOf()) { day ->
            val window = Duration.between(day.dayStart, day.dayEnd)
            AggregateGroupByDurationRequest(setOf(exercise),
                TimeRangeFilter.between(day.dayStart.minus(window), day.dayEnd), window)
        }
        client.overrides.aggregate = stub { error("Steps were outside the automatic consent") }
        client.overrides.readRecords = stub { error("Exercise uploads do not need raw workout records") }
        client.overrides.aggregateGroupByDuration = Stub { request ->
            assertTrue(expectedRequests.remove(request))
            if (request == targetRequest) listOf(
                AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to Duration.ofHours(2))),
                    lookbackStart, start, ZoneOffset.UTC),
                AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to Duration.ofSeconds(1_215))),
                    start, end, ZoneOffset.UTC),
            ) else emptyList()
        }
        val run = Fixture(granted = scopedAutomaticPermissions(providerGrants, setOf(exerciseGrant)))
        run.report = { granted -> HealthConnectReader.read(client, zone, clock, allowedMeasurements = granted) }

        assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
        assertTrue(expectedRequests.isEmpty())
        val upload = run.uploads.single()
        assertEquals(HealthUploader.encodeBatch(zone, 1, mapOf(date to DailyTotals(exerciseMinutes = 20.25))), upload.body)
        assertEquals(setOf(exerciseGrant), upload.coverage(zone).requiredPermissions())
        assertNull(run.state.pending)
    }

    @Test
    fun absentBackgroundGrantPreventsReadingOrPreparing() = runBlocking {
        val run = Fixture(granted = setOf(ReviewedMetric.STEPS.readPermission))
        assertEquals(AutomaticSyncStatus.NEEDS_ACCESS, run.sync())
        assertEquals(0, run.reads)
        assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
        assertNull(run.state.pending)
    }

    @Test
    fun automaticSyncLeavesManualHistoricalAndEarlierConsentBatchesAlone() = runBlocking {
        val older = mapOf(LocalDate.of(2020, 1, 1) to DailyTotals(steps = 3))
        val pending = listOf(
            HealthQueueState().queueReport(zone, days),
            HealthQueueState().queueReport(zone, older, requiresHistoryAccess = true),
            HealthQueueState().queueReport(zone, days, automaticConsentId = "10000000-0000-4000-8000-000000000002"),
        )
        for (initial in pending) {
            val run = Fixture(state = initial)
            assertEquals(AutomaticSyncStatus.MANUAL_PENDING, run.sync())
            assertEquals(initial, run.state)
            assertEquals(0, run.reads)
            assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
        }
    }

    @Test
    fun anApprovedHistoryImportBlocksAutomaticSyncEvenBetweenBatches() = runBlocking {
        val initial = HealthQueueState().beginHistoryImport(LocalDate.parse("2024-01-01"), LocalDate.parse("2024-12-31"),
            zone, setOf(ReviewedMetric.STEPS.readPermission), requiresHistoryAccess = false, includeSleepStages = false)
        val run = Fixture(state = initial, granted = emptySet())
        assertNull(initial.pending)
        assertEquals(AutomaticSyncStatus.MANUAL_PENDING, run.sync())
        assertEquals(AutomaticSyncStatus.MANUAL_PENDING, automaticStatusForDisplay(AutomaticSyncStatus.MANUAL_PENDING, initial))
        assertEquals(initial, run.state)
        assertEquals(0, run.reads)
        assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
    }

    @Test
    fun acceptingAnEarlierConsentBatchClearsTheDisplayedPause() = runBlocking {
        val initial = HealthQueueState().queueReport(zone, days, automaticConsentId = "10000000-0000-4000-8000-000000000002")
        val run = Fixture(state = initial)
        val status = run.sync()
        assertEquals(AutomaticSyncStatus.MANUAL_PENDING, status)
        assertEquals(status, automaticStatusForDisplay(status, null))
        assertEquals(status, automaticStatusForDisplay(status, run.state))

        val recovered = run.state.recordResult(HealthBatchResult.Accepted(1L, 1))
        assertEquals(AutomaticSyncStatus.WAITING, automaticStatusForDisplay(status, recovered))
        assertEquals(AutomaticSyncStatus.NEEDS_ACCESS, automaticStatusForDisplay(AutomaticSyncStatus.NEEDS_ACCESS, recovered))
    }

    @Test
    fun revokingRmssdDuringReadRetriesStepsWithoutStagingTheMixedBatch() = runBlocking {
        val initial = HealthQueueState(nextSequence = 7)
        val steps = ReviewedMetric.STEPS.readPermission
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val run = Fixture(state = initial, granted = setOf(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND, steps, hrv))
        run.afterRead = { run.granted -= hrv }
        run.report = { granted -> mapOf(date to DailyTotals(steps = 17, hrvRmssdMs = 57.125.takeIf { hrv in granted })) }
        assertEquals(AutomaticSyncStatus.RETRYING, run.sync())
        assertEquals(initial, run.state)
        assertEquals(0, run.writes.size)
        assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
        assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
        assertEquals(HealthUploader.encodeBatch(zone, 7, days), run.uploads.single().body)
        assertEquals(2, run.reads)
        assertEquals(8L, run.state.nextSequence)
        assertNull(run.state.pending)
    }

    @Test
    fun aPermissionErrorDuringReadRetriesOnlyWhenAnotherApprovedMetricRemains() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val steps = ReviewedMetric.STEPS.readPermission
        for ((removed, expected) in listOf(hrv to AutomaticSyncStatus.RETRYING,
            background to AutomaticSyncStatus.NEEDS_ACCESS, null to AutomaticSyncStatus.NEEDS_ACCESS)) {
            val run = Fixture(granted = setOf(background, hrv, steps))
            run.afterRead = { if (removed != null) run.granted -= removed }
            run.report = { throw SecurityException("fixture read denied") }
            assertEquals(expected, run.sync())
            assertEquals(HealthQueueState(), run.state)
            assertTrue(run.writes.isEmpty())
            assertTrue(run.uploads.isEmpty())
        }
    }

    @Test
    fun reportCannotGrowToIncludeAGrantAddedDuringRead() = runBlocking {
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val run = Fixture()
        run.afterRead = { run.granted += hrv }
        run.report = { mapOf(date to DailyTotals(steps = 17, hrvRmssdMs = 61.0)) }
        val failure = runCatching { run.sync() }.exceptionOrNull()
        assertTrue(failure is IllegalStateException)
        assertEquals(HealthQueueState(), run.state)
        assertTrue(run.writes.isEmpty())
        assertTrue(run.uploads.isEmpty())
    }

    @Test
    fun revokingAnyNewMetricPermissionBlocksReplayWithoutDroppingTheSavedReport() = runBlocking {
        val sensitive = mapOf(LocalDate.of(2026, 11, 30) to DailyTotals(waterMl = 0.0, vitaminB12Ug = 0.0,
            calciumMg = 299.0, bloodGlucoseMgDl = 98.75))
        val queued = HealthQueueState().queueReport(zone, sensitive, automaticConsentId = consent)
        val stored = decodeHealthQueueState(encodeHealthQueueState(queued))
        val measurementPermissions = setOf(ReviewedMetric.HYDRATION, ReviewedMetric.NUTRITION, ReviewedMetric.BLOOD_GLUCOSE)
            .mapTo(mutableSetOf()) { it.readPermission }
        val granted = measurementPermissions + PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        for (revoked in measurementPermissions) {
            val run = Fixture(state = stored, granted = granted - revoked)
            assertEquals(AutomaticSyncStatus.NEEDS_ACCESS, run.sync())
            assertEquals(stored, run.state)
            assertEquals(0, run.reads)
            assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
        }
        val retry = Fixture(state = stored, granted = granted)
        retry.report = { sensitive }
        assertEquals(AutomaticSyncStatus.UPLOADED, retry.sync())
        assertEquals(listOf(stored.pending), retry.uploads)
        assertEquals(1, retry.reads)
        assertEquals(2L, retry.state.nextSequence)
    }

    @Test
    fun interruptedUploadReusesItsUuidAndBodyAndConflictWaitsForManualAction() = runBlocking {
        val run = Fixture()
        run.response = { throw IOException("fixture response lost") }
        val failure = runCatching { run.sync() }.exceptionOrNull()
        check(failure is IOException)
        val first = checkNotNull(run.state.pending)
        run.response = { HealthBatchResult.Conflict(9L) }
        assertEquals(AutomaticSyncStatus.CONFLICT, run.sync())
        assertEquals(listOf(first, first), run.uploads)
        assertEquals(1, run.reads)
        assertEquals(AutomaticSyncStatus.CONFLICT, run.sync())
        assertEquals(2, run.uploads.size)
        assertNull(run.state.resumeFirstBatch().pending?.automaticConsentId)
    }

    @Test
    fun acceptedReplayUploadsNewRecentTotalsOnceAndASecondLostReplyKeepsItsOwnBatch() = runBlocking {
        val savedState = HealthQueueState().queueReport(zone, days, automaticConsentId = consent)
        val saved = checkNotNull(savedState.pending)
        val current = days + (date.plusDays(1) to DailyTotals(steps = 42))
        val run = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(savedState)))
        run.report = {
            assertEquals(listOf(1L), run.acceptedSequences)
            assertEquals(HealthQueueState(nextSequence = 2L), run.state)
            current
        }
        run.response = { batch ->
            if (batch.sequence == 2L) throw IOException("fixture fresh response lost")
            HealthBatchResult.Accepted(batch.sequence, 1)
        }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        assertEquals(1, run.reads)
        assertEquals(saved, run.uploads.first())
        val fresh = run.uploads.last()
        assertEquals(2, run.uploads.size)
        assertEquals(2L, fresh.sequence)
        assertEquals(HealthUploader.encodeBatch(zone, 2, current), fresh.body)
        assertTrue(fresh.key != saved.key)
        assertEquals(fresh, run.state.pending)

        val reopened = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(run.state)))
        reopened.report = { current }
        assertEquals(AutomaticSyncStatus.UPLOADED, reopened.sync())
        assertEquals(listOf(fresh), reopened.uploads)
        assertEquals(listOf(2L), reopened.acceptedSequences)
        assertEquals(1, reopened.reads)
        assertEquals(HealthQueueState(nextSequence = 3L), reopened.state)
    }

    @Test
    fun acknowledgedOldZoneReplayPrecedesFreshZoneCheckAndNoReplacementIsStaged() = runBlocking {
        val savedState = HealthQueueState().queueReport(zone, days, automaticConsentId = consent)
        val saved = checkNotNull(savedState.pending)
        val run = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(savedState)))
        run.serverZone = {
            assertEquals(listOf(saved), run.uploads)
            assertEquals(listOf(1L), run.acceptedSequences)
            ZoneId.of("Europe/Rome")
        }

        assertEquals(AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED, run.sync())
        assertEquals(HealthQueueState(nextSequence = 2L), run.state)
        assertEquals(listOf(run.state), run.writes)
        assertEquals(0, run.reads)
    }

    @Test
    fun reportingTimezoneRejectsExactPendingAndPausesFreshStepsWithoutReading() = runBlocking {
        val savedState = HealthQueueState().queueReport(zone, days, automaticConsentId = consent)
        val saved = checkNotNull(savedState.pending)
        val changedZone = ZoneId.of("Europe/Rome")
        val replay = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(savedState)))
        replay.serverZone = { error("The exact pending replay must run first") }
        replay.response = { throw HealthReportingTimezoneChanged(changedZone, it.sequence) }
        assertEquals(AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED, replay.sync())
        assertEquals(listOf(saved), replay.uploads)
        assertEquals(savedState, replay.state)
        assertTrue(replay.writes.isEmpty())
        assertEquals(0, replay.reads)

        val fresh = Fixture().also { it.serverZone = { changedZone } }
        assertEquals(AutomaticSyncStatus.REPORTING_TIMEZONE_CHANGED, fresh.sync())
        assertEquals(HealthQueueState(), fresh.state)
        assertTrue(fresh.uploads.isEmpty())
        assertTrue(fresh.writes.isEmpty())
        assertEquals(0, fresh.reads)
    }

    @Test
    fun disablingOrLosingBackgroundAccessAfterTheReplayPreservesTheConfirmedReceipt() = runBlocking {
        val initial = HealthQueueState().queueReport(zone, days, automaticConsentId = consent)
        for (enabled in listOf(false, true)) {
            val run = Fixture(state = initial)
            run.response = {
                run.enabled = enabled
                run.granted -= PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
                HealthBatchResult.Accepted(it.sequence, 1)
            }
            val expected = if (enabled) AutomaticSyncStatus.NEEDS_ACCESS else AutomaticSyncStatus.STOPPED
            assertEquals(expected, run.sync())
            assertEquals(listOf(1L), run.acceptedSequences)
            assertEquals(listOf(initial.pending), run.uploads)
            assertEquals(0, run.reads)
            assertEquals(HealthQueueState(nextSequence = 2L), run.state)
        }
    }

    @Test
    fun losingAccessAfterStagingTheFollowUpRollsBackToTheConfirmedReplay() = runBlocking {
        val initial = HealthQueueState().queueReport(zone, days, automaticConsentId = consent)
        val run = Fixture(state = initial)
        run.report = { mapOf(date to DailyTotals(steps = 42)) }
        run.afterSave = {
            if (run.state.pending != null) run.granted -= PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        }
        assertEquals(AutomaticSyncStatus.NEEDS_ACCESS, run.sync())
        assertEquals(listOf(initial.pending), run.uploads)
        assertEquals(listOf(1L), run.acceptedSequences)
        assertEquals(1, run.reads)
        assertEquals(HealthQueueState(nextSequence = 2L), run.state)
    }

    @Test
    fun transientCapabilityFailureRetriesAndThenUploadsTheConsentedRmssdDayOnce() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val steps = ReviewedMetric.STEPS.readPermission
        for (scope in listOf(setOf(hrv), setOf(hrv, steps))) {
            val run = Fixture(granted = scope + background)
            var requests = 0
            var platformReads = 0
            val expected = mapOf(date to DailyTotals(hrvRmssdMs = 63.375, steps = 17.takeIf { steps in scope }))
            run.report = { granted ->
                val capabilities = healthCapabilitiesForScope(granted, shareSleepStages = false) {
                    readCapabilities(if (++requests == 1) FixtureConnection(503, "")
                        else FixtureConnection(200, """{"hrvRmssd":true}"""))
                }
                platformReads += 1
                val report = DailyTotals(hrvRmssdMs = 63.375.takeIf { capabilities.hrvRmssd },
                    steps = 17.takeIf { steps in granted })
                if (report.hasData) mapOf(date to report) else emptyMap()
            }
            assertEquals(AutomaticSyncStatus.RETRYING, run.sync())
            assertEquals(HealthQueueState(), run.state)
            assertEquals(0, platformReads)
            assertEquals(emptyList<PendingHealthBatch>(), run.uploads)
            assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
            assertEquals(2, requests)
            assertEquals(1, platformReads)
            assertEquals(HealthUploader.encodeBatch(zone, 1, expected), run.uploads.single().body)
            assertNull(run.state.pending)
            assertEquals(2L, run.state.nextSequence)
        }
    }

    @Test
    fun automaticExpandedMicronutrientsUseScopedNutritionAccessAndKeepPendingPayloadOnRetry() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val nutrition = ReviewedMetric.NUTRITION.readPermission
        val steps = ReviewedMetric.STEPS.readPermission
        assertEquals(HealthCapabilities(), healthCapabilitiesForScope(setOf(background, steps), shareSleepStages = false) {
            error("Automatic scope excludes Nutrition")
        })
        val run = Fixture(granted = setOf(background, nutrition))
        var capabilitiesChecks = 0
        run.report = { granted ->
            val capabilities = healthCapabilitiesForScope(granted, shareSleepStages = false) {
                capabilitiesChecks++
                readCapabilities(FixtureConnection(200, """{"micronutrients":true,"expandedMicronutrients":true}"""))
            }
            val totals = DailyTotals(potassiumMg = 401.25.takeIf { capabilities.expandedMicronutrients },
                magnesiumMg = 0.0.takeIf { capabilities.expandedMicronutrients })
            if (totals.hasData) mapOf(date to totals) else emptyMap()
        }
        run.response = { throw IOException("fixture response lost") }
        assertTrue(runCatching { run.sync() }.exceptionOrNull() is IOException)
        val saved = checkNotNull(run.state.pending)
        assertEquals(1, capabilitiesChecks)
        assertEquals(setOf(nutrition), saved.coverage(zone).requiredPermissions())
        assertEquals(HealthUploader.encodeBatch(zone, 1, mapOf(date to DailyTotals(potassiumMg = 401.25, magnesiumMg = 0.0))),
            saved.body)

        val reopened = Fixture(decodeHealthQueueState(encodeHealthQueueState(run.state)), granted = setOf(background, nutrition))
        reopened.report = {
            assertEquals(saved, reopened.uploads.single())
            emptyMap()
        }
        assertEquals(AutomaticSyncStatus.UPLOADED, reopened.sync())
        assertEquals(saved, reopened.uploads.single())
    }

    @Test
    fun rejectedCapabilitiesRequireTheKeyBeforeReadingAnOptionalMetric() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val total = ReviewedMetric.TOTAL_ENERGY.readPermission
        for (measurement in listOf(hrv, total)) {
            val initial = HealthQueueState(nextSequence = 5)
            val run = Fixture(state = initial, granted = setOf(background, measurement))
            var platformReads = 0
            var reply = FixtureConnection(401, NATIVE_DEVICE_CHALLENGE, challenge = "Bearer")
            run.report = { granted ->
                val capabilities = healthCapabilitiesForScope(granted, shareSleepStages = false) { readCapabilities(reply) }
                platformReads += 1
                val report = DailyTotals(hrvRmssdMs = 62.125.takeIf { capabilities.hrvRmssd },
                    recordedTotalEnergy = RecordedTotalEnergy(425.0, 7_200).takeIf { capabilities.recordedTotalEnergy })
                if (report.hasData) mapOf(date to report) else emptyMap()
            }
            assertEquals(AutomaticSyncStatus.KEY_REQUIRED, run.sync())
            assertEquals(0, platformReads)
            assertEquals(initial, run.state)
            assertTrue(run.writes.isEmpty())
            assertTrue(run.uploads.isEmpty())

            reply = FixtureConnection(200, """{"hrvRmssd":true,"recordedTotalEnergy":true}""")
            assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
            assertEquals(1, platformReads)
            assertEquals(setOf(measurement), run.uploads.single().coverage(zone).requiredPermissions())
            assertEquals(6L, run.state.nextSequence)
        }
    }

    @Test
    fun rejectedVersionedUploadKeepsTheExactPendingBatchForTheReplacementKey() = runBlocking {
        val run = Fixture(state = HealthQueueState(nextSequence = 7))
        val keyPrefix = "h1_${"D".repeat(22)}."
        val oldKey = keyPrefix + "o".repeat(43)
        val replacement = keyPrefix + "r".repeat(43)
        val settings = PairingSettings.parse("https://fixture.example", "UTC")
        val rejection = FixtureConnection(401, NATIVE_DEVICE_CHALLENGE, challenge = "Bearer")
        run.response = { batch -> HealthUploader.uploadVersioned(settings, oldKey, batch) { rejection } }
        assertEquals(AutomaticSyncStatus.KEY_REQUIRED, run.sync())
        val saved = checkNotNull(run.state.pending)
        assertEquals(consent, saved.automaticConsentId)
        assertEquals(7L, run.state.nextSequence)
        assertEquals(1, run.writes.size)
        assertEquals(1, run.reads)

        val reopened = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(run.state)))
        val receipt = FixtureConnection(200, """{"sequence":7,"lastSync":"2026-12-01T10:00:00Z","daysUpdated":1}""")
        reopened.report = {
            assertEquals(listOf(7L), reopened.acceptedSequences)
            days
        }
        reopened.response = { batch -> HealthUploader.uploadVersioned(settings, replacement, batch) { receipt } }
        assertEquals(AutomaticSyncStatus.UPLOADED, reopened.sync())
        assertEquals(listOf(saved), reopened.uploads)
        assertEquals(saved.body, receipt.body.toString("UTF-8"))
        assertEquals(saved.body, rejection.body.toString("UTF-8"))
        assertEquals(saved.key, receipt.getRequestProperty("Idempotency-Key"))
        assertEquals(saved.key, rejection.getRequestProperty("Idempotency-Key"))
        assertEquals("Bearer $replacement", receipt.getRequestProperty("Authorization"))
        assertEquals(1, reopened.reads)
        assertNull(reopened.state.pending)
        assertEquals(8L, reopened.state.nextSequence)
    }

    @Test
    fun totalEnergyRequiresANewAutomaticOptInAndAdvertisedServerSupport() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val total = ReviewedMetric.TOTAL_ENERGY.readPermission
        val steps = ReviewedMetric.STEPS.readPermission
        val providerGrants = setOf(background, steps, total)
        assertTrue(total !in originalAutomaticMeasurements)
        for ((scope, advertised) in listOf(setOf(steps) to true, setOf(steps, total) to false, setOf(steps, total) to true)) {
            val run = Fixture(granted = scopedAutomaticPermissions(providerGrants, scope))
            var requests = 0
            run.report = { granted ->
                val capabilities = healthCapabilitiesForScope(granted, shareSleepStages = false) {
                    requests += 1
                    readCapabilities(FixtureConnection(200, if (advertised) """{"recordedTotalEnergy":true}""" else """{"totalEnergy":true}"""))
                }
                mapOf(date to DailyTotals(steps = 17, recordedTotalEnergy = RecordedTotalEnergy(2104.125, 86_400).takeIf { capabilities.recordedTotalEnergy }))
            }
            assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
            val expected = mapOf(date to DailyTotals(steps = 17, recordedTotalEnergy = RecordedTotalEnergy(2104.125, 86_400).takeIf { total in scope && advertised }))
            assertEquals(HealthUploader.encodeBatch(zone, 1, expected), run.uploads.single().body)
            assertEquals(if (total in scope) 1 else 0, requests)
        }
    }

    @Test
    fun olderServerAndOutOfScopeRmssdLeaveBaselineAutomaticStepsAvailable() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val hrv = ReviewedMetric.HRV_RMSSD.readPermission
        val steps = ReviewedMetric.STEPS.readPermission
        val allowed = setOf(background, steps, hrv)
        val cases = listOf(
            scopedAutomaticPermissions(allowed, setOf(hrv, steps)) to 1,
            scopedAutomaticPermissions(allowed - hrv, setOf(hrv, steps)) to 0,
            scopedAutomaticPermissions(allowed, setOf(steps)) to 0,
        )
        for ((granted, expectedRequests) in cases) {
            val run = Fixture(granted = granted)
            var requests = 0
            run.report = { current ->
                val capabilities = healthCapabilitiesForScope(current, shareSleepStages = false) {
                    requests += 1
                    readCapabilities(FixtureConnection(404, ""))
                }
                assertEquals(HealthCapabilities(), capabilities)
                assertTrue(steps in current)
                days
            }
            assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
            assertEquals(expectedRequests, requests)
            assertEquals(HealthUploader.encodeBatch(zone, 1, days), run.uploads.single().body)
        }
    }

    @Test
    fun pendingRmssdReplayFinishesBeforeAnyNewCapabilityRequest() = runBlocking {
        val granted = setOf(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND, ReviewedMetric.HRV_RMSSD.readPermission)
        val pending = HealthQueueState().queueReport(zone, mapOf(date to DailyTotals(hrvRmssdMs = 54.25)),
            automaticConsentId = consent)
        val run = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(pending)), granted = granted)
        run.report = {
            assertEquals(listOf(1L), run.acceptedSequences)
            healthCapabilitiesForScope(it, shareSleepStages = false) { readCapabilities(FixtureConnection(503, "")) }
            error("A transient capability failure must end the fresh pass.")
        }
        assertEquals(AutomaticSyncStatus.RETRYING, run.sync())
        assertEquals(listOf(pending.pending), run.uploads)
        assertEquals(1, run.reads)
        assertNull(run.state.pending)
        assertEquals(2L, run.state.nextSequence)

        run.report = { emptyMap() }
        assertEquals(AutomaticSyncStatus.NO_DATA, run.sync())
        assertEquals(listOf(pending.pending), run.uploads)
    }

    @Test
    fun disablingDuringReadLeavesNoNewBatch() = runBlocking {
        val run = Fixture()
        run.afterRead = { run.enabled = false }
        assertEquals(AutomaticSyncStatus.STOPPED, run.sync())
        assertTrue(run.writes.isEmpty())
        assertTrue(run.uploads.isEmpty())
    }

    @Test
    fun disablingAfterStagingRollsBackOnlyTheKnownUnsentBatch() = runBlocking {
        val run = Fixture()
        run.afterSave = { run.enabled = false }
        assertEquals(AutomaticSyncStatus.STOPPED, run.sync())
        assertEquals(consent, run.writes.first().pending?.automaticConsentId)
        assertEquals(2, run.writes.size)
        assertEquals(HealthQueueState(), run.state)
        assertTrue(run.uploads.isEmpty())
    }

    @Test
    fun permissionLossAfterStagingRollsBackThenRetriesTheRemainingMeasurement() = runBlocking {
        val steps = ReviewedMetric.STEPS.readPermission
        val weight = ReviewedMetric.WEIGHT.readPermission
        val initial = HealthQueueState(nextSequence = 5)
        val run = Fixture(state = initial, granted = setOf(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND, steps, weight))
        run.report = { granted -> mapOf(date to DailyTotals(steps = 17, weightKg = 76.1.takeIf { weight in granted })) }
        run.afterSave = { run.granted -= weight }
        assertEquals(AutomaticSyncStatus.RETRYING, run.sync())
        val discarded = checkNotNull(run.writes.first().pending)
        assertEquals(initial, run.state)
        assertTrue(run.uploads.isEmpty())
        assertEquals(AutomaticSyncStatus.UPLOADED, run.sync())
        val delivered = run.uploads.single()
        assertEquals(HealthUploader.encodeBatch(zone, 5, days), delivered.body)
        assertTrue(delivered.key != discarded.key)
        assertEquals(6L, run.state.nextSequence)
    }

    @Test
    fun cancellationAfterStagingRestoresTheQueueBeforeTransport() = runBlocking {
        val initial = HealthQueueState(nextSequence = 3)
        val run = Fixture(state = initial)
        val attempt = launch(start = CoroutineStart.LAZY) { run.sync() }
        run.afterSave = { if (run.state.pending != null) attempt.cancel() }
        attempt.start()
        attempt.join()
        assertTrue(attempt.isCancelled)
        assertEquals(2, run.writes.size)
        assertEquals(initial, run.state)
        assertTrue(run.uploads.isEmpty())
    }

    @Test
    fun cancellationAfterTransportStartsPreservesTheExactPendingBatch() = runBlocking {
        val run = Fixture()
        val cancelled = CancellationException("fixture cancellation after transport begins")
        run.response = { throw cancelled }
        assertSame(cancelled, runCatching { run.sync() }.exceptionOrNull())
        val pending = checkNotNull(run.state.pending)
        val retry = Fixture(state = decodeHealthQueueState(encodeHealthQueueState(run.state)))
        retry.report = { emptyMap() }
        assertEquals(AutomaticSyncStatus.UPLOADED, retry.sync())
        assertEquals(listOf(pending), retry.uploads)
        assertEquals(1, retry.reads)
    }

    @Test
    fun rollbackCannotOverwriteACompetingQueueWriteOrSendTheDiscardedBatch() = runBlocking {
        val background = PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        val initial = HealthQueueState(nextSequence = 4)
        val other = initial.queueReport(zone, mapOf(date to DailyTotals(steps = 49)))
        val run = Fixture(state = initial)
        run.afterSave = { run.granted -= background }
        run.beforeSave = { _, next -> if (next == initial) run.state = other }
        val failure = runCatching { run.sync() }.exceptionOrNull()
        assertTrue(failure is IllegalStateException)
        assertEquals(other, run.state)
        assertEquals(1, run.writes.size)
        assertTrue(run.uploads.isEmpty())
        assertEquals(AutomaticSyncStatus.MANUAL_PENDING, run.sync())
        assertEquals(other, run.state)
    }

    private class Fixture(
        var state: HealthQueueState = HealthQueueState(),
        var granted: Set<String> = setOf(PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND, ReviewedMetric.STEPS.readPermission),
    ) {
        var enabled = true
        var reads = 0
        var afterRead: () -> Unit = {}
        var afterSave: () -> Unit = {}
        var beforeSave: (HealthQueueState, HealthQueueState) -> Unit = { _, _ -> }
        var report: suspend (Set<String>) -> Map<LocalDate, DailyTotals> = { days }
        var response: suspend (PendingHealthBatch) -> HealthBatchResult = { HealthBatchResult.Accepted(it.sequence, 1) }
        var serverZone: suspend () -> ZoneId? = { null }
        val uploads = mutableListOf<PendingHealthBatch>()
        val writes = mutableListOf<HealthQueueState>()
        val acceptedSequences = mutableListOf<Long>()

        suspend fun sync(): AutomaticSyncStatus = syncAutomaticRecentReport(
            zone = zone,
            consentId = consent,
            initial = state,
            isEnabled = { enabled },
            permissions = { granted },
            sharesSleepStages = { true },
            readRecent = { current ->
                reads += 1
                afterRead()
                report(current)
            },
            save = { previous, next ->
                beforeSave(previous, next)
                check(state == previous) { "The saved health queue changed." }
                state = next
                writes.add(next)
                afterSave()
            },
            upload = { batch, readPermissions ->
                readPermissions()
                uploads.add(batch)
                response(batch)
            },
            onAccepted = { acceptedSequences.add(state.nextSequence - 1) },
            serverReportingTimezone = serverZone,
        )
    }

    private companion object {
        val zone: ZoneId = ZoneId.of("UTC")
        val date: LocalDate = LocalDate.of(2026, 11, 30)
        const val consent = "10000000-0000-4000-8000-000000000001"
        val days = mapOf(date to DailyTotals(steps = 17))

        suspend fun readCapabilities(connection: FixtureConnection): HealthCapabilities {
            val settings = PairingSettings.parse("https://fixture.example", "UTC")
            val token = "h1_${"A".repeat(22)}.${"B".repeat(43)}"
            return HealthUploader.readCapabilities(settings, token, retryOnTransientError = true) { connection }
        }
    }
}
