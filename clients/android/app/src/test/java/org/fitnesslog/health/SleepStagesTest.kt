package org.fitnesslog.health

import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_AWAKE
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_AWAKE_IN_BED
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_DEEP
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_LIGHT
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_OUT_OF_BED
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_REM
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_SLEEPING
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_UNKNOWN
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.response.ReadRecordsResponse
import androidx.health.connect.client.testing.AggregationResult
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.FakePermissionController
import androidx.health.connect.client.testing.populatedWithTestValues
import androidx.health.connect.client.testing.stubs.Stub
import androidx.health.connect.client.testing.stubs.stub
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

class SleepStagesTest {
    private val zone = ZoneId.of("Europe/Rome")
    private val date = LocalDate.of(2026, 10, 25)
    private val day = requireNotNull(date.reportingDay(zone))
    private val history = ReportingDateRange.parse(date.toString(), date.toString(), date.plusDays(1))
    private val watch = Device(Device.TYPE_WATCH, "Fixture", "Watch")
    private val ring = Device(Device.TYPE_RING, "Fixture", "Ring")

    @Test
    fun historyClipsTheFirstAndLastNoonAcrossTheClockChangeWithoutChangingTheAggregate() = runBlocking {
        assertEquals(Duration.ofHours(25), Duration.between(day.sleepStart, day.sleepEnd))
        val client = clientWithSleep()
        val window = TimeRangeFilter.between(day.sleepStart.minus(Duration.ofDays(2)), day.sleepEnd)
        val early = session("early", stage(-30, 30, STAGE_TYPE_LIGHT))
        val fold = session("fold", SleepSessionRecord.Stage(
            Instant.parse("2026-10-25T00:45:00Z"), Instant.parse("2026-10-25T01:15:00Z"), STAGE_TYPE_DEEP,
        ))
        val late = session("late", SleepSessionRecord.Stage(
            day.sleepEnd.minusSeconds(45 * 60L), day.sleepEnd.plusSeconds(40 * 60L), STAGE_TYPE_REM,
        ))
        var requests = 0
        client.overrides.readRecords = Stub { actual ->
            val page = requests++
            assertEquals(ReadRecordsRequest(SleepSessionRecord::class, window, pageSize = 500,
                pageToken = if (page == 0) null else "next"), actual)
            if (page == 0) ReadRecordsResponse(listOf(early, fold), "next")
            else ReadRecordsResponse(listOf(late), null)
        }
        stubDuration(client)

        val expected = DailyTotals(sleepMinutes = 399, sleepStages = DailySleepStages(30, 30, 45, 0))
        assertEquals(mapOf(date to expected), HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
        assertEquals(2, requests)
    }

    @Test
    fun anEmptyTerminalTokenKeepsStagesFromTheOnlyPage() = runBlocking {
        val client = clientWithSleep()
        val tokens = mutableListOf<String?>()
        client.overrides.readRecords = Stub { request ->
            tokens += request.pageToken
            if (request.pageToken != null) throw IOException("The provider rejected the empty cursor.")
            ReadRecordsResponse(listOf(session("only", stage(6, 40, STAGE_TYPE_REM))), "")
        }
        stubDuration(client)

        val expected = DailyTotals(sleepMinutes = 399, sleepStages = DailySleepStages(0, 0, 34, 0))
        assertEquals(mapOf(date to expected), HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
        assertEquals(listOf<String?>(null), tokens)
    }

    @Test
    fun anEmptyTerminalTokenKeepsAllStagesAcrossMultiplePages() = runBlocking {
        val client = clientWithSleep()
        val tokens = mutableListOf<String?>()
        client.overrides.readRecords = Stub { request ->
            tokens += request.pageToken
            when (request.pageToken) {
                null -> ReadRecordsResponse(listOf(session("start", stage(5, 65, STAGE_TYPE_LIGHT))), "next")
                "next" -> ReadRecordsResponse(listOf(session("later", stage(65, 110, STAGE_TYPE_DEEP))), "")
                else -> throw IOException("The provider rejected the empty cursor.")
            }
        }
        stubDuration(client)

        val expected = DailyTotals(sleepMinutes = 399, sleepStages = DailySleepStages(60, 45, 0, 0))
        assertEquals(mapOf(date to expected), HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
        assertEquals(listOf(null, "next"), tokens)
    }

    @Test
    fun aRepeatedNonemptyTokenDoesNotReturnIncompleteStages() = runBlocking {
        val client = clientWithSleep()
        val tokens = mutableListOf<String?>()
        client.overrides.readRecords = Stub { request ->
            tokens += request.pageToken
            ReadRecordsResponse(listOf(session("incomplete", stage(6, 40, STAGE_TYPE_REM))), "repeated")
        }
        stubDuration(client)

        assertEquals(mapOf(date to DailyTotals(sleepMinutes = 399)),
            HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
        assertEquals(listOf(null, "repeated"), tokens)
    }

    @Test
    fun theNightUsesOneRecordingAppAndDeviceEvenIfAnotherSourceRecordedMoreAwakeTime() {
        val primary = session("primary", stage(200, 280, STAGE_TYPE_LIGHT), stage(280, 290, STAGE_TYPE_AWAKE),
            source = "org.example.sleep", device = watch)
        val nap = session("nap", stage(740, 800, STAGE_TYPE_DEEP), source = "org.example.sleep", device = watch)
        val secondDevice = session("second-device", stage(200, 250, STAGE_TYPE_REM), stage(250, 450, STAGE_TYPE_AWAKE),
            source = "org.example.sleep", device = ring)
        val secondApp = session("second-app", stage(200, 310, STAGE_TYPE_REM), source = "org.example.other", device = watch)

        val sessions = listOf(primary, secondDevice, secondApp, nap)
        assertEquals(DailySleepStages(80, 60, 0, 10), summarizeSleepStages(day, sessions))
        assertEquals(summarizeSleepStages(day, sessions), summarizeSleepStages(day, sessions.reversed()))
    }

    @Test
    fun overlappingSessionsFromOneSourceGiveEachElapsedMinuteToTheLatestReportedStage() {
        val older = session("old", stage(0, 300, STAGE_TYPE_LIGHT), modifiedAt = Instant.EPOCH)
        val newer = session("new", stage(100, 190, STAGE_TYPE_DEEP), stage(190, 210, STAGE_TYPE_AWAKE_IN_BED),
            modifiedAt = Instant.EPOCH.plusSeconds(5))

        val expected = DailySleepStages(190, 90, 0, 20)
        assertEquals(expected, summarizeSleepStages(day, listOf(older, newer, newer)))
        assertEquals(expected, summarizeSleepStages(day, listOf(newer, older)))
    }

    @Test
    fun unknownIntervalsGapsAndAssumedAwakeTimeDoNotBecomeStages() {
        val unclassified = session("ordinary", stage(0, 10, STAGE_TYPE_AWAKE), stage(10, 30, STAGE_TYPE_UNKNOWN),
            stage(60, 90, STAGE_TYPE_SLEEPING), stage(120, 130, STAGE_TYPE_OUT_OF_BED))
        assertNull(summarizeSleepStages(day, listOf(unclassified)))

        val classified = session("staged", stage(170, 179, STAGE_TYPE_REM), stage(180, 190, STAGE_TYPE_AWAKE_IN_BED))
        assertEquals(DailySleepStages(0, 0, 9, 20), summarizeSleepStages(day, listOf(unclassified, classified)))
        val short = session("short", SleepSessionRecord.Stage(day.sleepStart, day.sleepStart.plusSeconds(29), STAGE_TYPE_LIGHT))
        assertEquals(DailySleepStages(0, 0, 0, 0), summarizeSleepStages(day, listOf(short)))
    }

    @Test
    fun roundingPreservesTheElapsedClassifiedMinutesAcrossStages() {
        val start = day.sleepStart
        val short = session("short",
            SleepSessionRecord.Stage(start, start.plusSeconds(31), STAGE_TYPE_LIGHT),
            SleepSessionRecord.Stage(start.plusSeconds(31), start.plusSeconds(63), STAGE_TYPE_DEEP),
        )
        assertEquals(DailySleepStages(0, 1, 0, 0), summarizeSleepStages(day, listOf(short)))
    }

    @Test
    fun disabledStageReadsKeepTheOrdinaryAggregate() = runBlocking {
        val client = clientWithSleep()
        stubDuration(client)
        client.overrides.readRecords = stub { error("No stage query was opted in") }
        assertEquals(mapOf(date to DailyTotals(sleepMinutes = 399)), HealthConnectReader.readHistory(client, zone, history))
    }

    @Test
    fun optingInToStageReadsDoesNotBypassTheSleepPermission() = runBlocking {
        val client = FakeHealthConnectClient(permissionController = FakePermissionController(grantAll = false))
        client.overrides.aggregate = stub { error("No sleep permission") }
        client.overrides.readRecords = stub { error("No sleep permission") }
        assertEquals(emptyMap<LocalDate, DailyTotals>(), HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
    }

    @Test
    fun historyRetriesWithoutLookbackWhenTheProviderDeniesOlderRecords() = runBlocking {
        val client = clientWithSleep()
        var queries = 0
        client.overrides.readRecords = Stub { actual ->
            val padded = queries++ == 0
            val start = if (padded) day.sleepStart.minus(Duration.ofDays(2)) else day.sleepStart
            assertEquals(ReadRecordsRequest(SleepSessionRecord::class, TimeRangeFilter.between(start, day.sleepEnd), pageSize = 500), actual)
            if (padded) throw SecurityException("Lookback crosses the allowed history range.")
            ReadRecordsResponse(listOf(session("inside", stage(6, 40, STAGE_TYPE_REM))), null)
        }
        stubDuration(client)
        val expected = DailyTotals(sleepMinutes = 399, sleepStages = DailySleepStages(0, 0, 34, 0))
        assertEquals(mapOf(date to expected), HealthConnectReader.readHistory(client, zone, history,
            includeSleepStages = true, failOnSleepStageReadError = true))
        assertEquals(2, queries)
    }

    @Test
    fun inaccessibleRawStagesDoNotCancelTheOrdinarySleepReport() = runBlocking {
        val client = clientWithSleep()
        var queries = 0
        client.overrides.readRecords = Stub {
            queries++
            throw SecurityException("Raw stage records are unavailable.")
        }
        stubDuration(client)
        assertEquals(mapOf(date to DailyTotals(sleepMinutes = 399)),
            HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true))
        assertEquals(2, queries)
    }

    @Test
    fun rawStageReadPropagatesCancellation() {
        val client = clientWithSleep()
        client.overrides.readRecords = stub { throw CancellationException("Cancelled stage read.") }
        client.overrides.aggregate = stub { error("No reads after cancellation.") }
        assertThrows(CancellationException::class.java) {
            runBlocking { HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true) }
        }
    }

    @Test
    fun anUnexpectedRawProviderFailureStillPropagates() {
        val client = clientWithSleep()
        client.overrides.readRecords = stub { throw IllegalArgumentException("The provider rejected the query.") }
        client.overrides.aggregate = stub { error("Unexpected provider failures must stop the report.") }
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { HealthConnectReader.readHistory(client, zone, history, includeSleepStages = true) }
        }
    }

    private fun clientWithSleep() = FakeHealthConnectClient(permissionController = FakePermissionController(grantAll = false).apply {
        grantPermission(ReviewedMetric.SLEEP.readPermission)
    })

    private fun stubDuration(client: FakeHealthConnectClient) {
        val metric = SleepSessionRecord.SLEEP_DURATION_TOTAL
        client.overrides.aggregate = Stub { request ->
            assertEquals(AggregateRequest(setOf(metric), TimeRangeFilter.between(day.sleepStart, day.sleepEnd)), request)
            AggregationResult(metrics = mapOf(metric to Duration.ofMinutes(399)))
        }
    }

    private fun stage(start: Long, end: Long, kind: Int) =
        SleepSessionRecord.Stage(day.sleepStart.plusSeconds(start * 60), day.sleepStart.plusSeconds(end * 60), kind)

    private fun session(
        id: String,
        vararg stages: SleepSessionRecord.Stage,
        source: String = "org.example.sleep",
        device: Device = watch,
        modifiedAt: Instant = Instant.EPOCH,
    ) = SleepSessionRecord(
        startTime = stages.minOf { it.startTime }, startZoneOffset = null,
        endTime = stages.maxOf { it.endTime }, endZoneOffset = null,
        metadata = Metadata.autoRecorded(device).populatedWithTestValues(id, DataOrigin(source), modifiedAt),
        stages = stages.toList(),
    )
}
