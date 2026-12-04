package org.fitnesslog.health

import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.response.ReadRecordsResponse
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.FakePermissionController
import androidx.health.connect.client.testing.populatedWithTestValues
import androidx.health.connect.client.testing.stubs.Stub
import androidx.health.connect.client.testing.stubs.stub
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.units.Energy
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

class RecordedTotalEnergyTest {
    private val utc = ZoneOffset.UTC
    private val date = LocalDate.of(2026, 12, 1)
    private val day = requireNotNull(date.reportingDay(utc))
    private val permission = ReviewedMetric.TOTAL_ENERGY.readPermission

    @Test
    fun recentUsesRawPaginatedHoursAndKeepsMissingSeparateFromRecordedZero() = runBlocking {
        val client = client()
        val clock = Clock.fixed(day.dayEnd.plusSeconds(5), utc)
        val dates = completedReportingDays(utc, clock)
        val zero = record("zero", day.dayStart, day.dayEnd, 0.0)
        val partial = record("noon", day.dayStart.minusSeconds(12 * 3600), day.dayStart.minusSeconds(9 * 3600), 420.25)
        val windows = dates.chunked(3).map {
            TimeRangeFilter.between(it.first().dayStart.minusSeconds(86_400), it.last().dayEnd)
        }
        var queries = 0
        client.overrides.readRecords = Stub { actual ->
            val query = queries++
            val window = windows[if (query == 0) 0 else if (query <= 2) 1 else 2]
            assertEquals(ReadRecordsRequest(TotalCaloriesBurnedRecord::class, window, pageSize = 500,
                pageToken = if (query == 2) "next" else null), actual)
            when (query) {
                1 -> ReadRecordsResponse(listOf(partial), "next")
                // Some pre-Android 14 providers end pagination with an empty string.
                2 -> ReadRecordsResponse(emptyList(), "")
                3 -> ReadRecordsResponse(listOf(zero), null)
                else -> ReadRecordsResponse(emptyList(), null)
            }
        }

        val totals = HealthConnectReader.read(client, utc, clock, includeTotalEnergy = true)
        assertEquals(mapOf(
            date.minusDays(1) to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(420.25, 10_800)),
            date to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(0.0, 86_400)),
        ), totals)
        assertEquals(4, queries)
    }

    @Test
    fun midnightAndOverlapsUseOnlyTheSelectedOriginAndMostRecentEdits() {
        val previous = requireNotNull(date.minusDays(1).reportingDay(utc))
        val original = record("original", day.dayStart.minusSeconds(3600), day.dayStart.plusSeconds(5400), 250.0)
        val edit = record("edit", day.dayStart.plusSeconds(1800), day.dayStart.plusSeconds(3600), 0.0, revision = 2)
        val rival = record("rival", day.dayStart, day.dayStart.plusSeconds(5100), 900.0, origin = "org.fixture.other")
        val duplicateRival = record("duplicate", day.dayStart, day.dayStart.plusSeconds(5100), 700.0, origin = "org.fixture.other")
        val hours = listOf(original, edit, rival, duplicateRival)
        assertEnergy(100.0, 3600, recordedTotalEnergyForDay(hours, previous, previous.dayStart.minusSeconds(86_400)))
        assertEnergy(100.0, 5400, recordedTotalEnergyForDay(hours, day, previous.dayStart))
        assertEquals(recordedTotalEnergyForDay(hours, day, previous.dayStart),
            recordedTotalEnergyForDay(hours.reversed(), day, previous.dayStart))
    }

    @Test
    fun originsTieByRecentModificationThenStablePackageName() {
        val end = day.dayStart.plusSeconds(3600)
        val older = record("older", day.dayStart, end, 100.0, origin = "org.fixture.a", revision = 1)
        val newer = record("newer", day.dayStart, end, 200.0, origin = "org.fixture.b", revision = 2)
        val tied = record("tied", day.dayStart, end, 0.0, origin = "org.fixture.a", revision = 2)
        assertEnergy(200.0, 3600, recordedTotalEnergyForDay(listOf(older, newer), day, day.dayStart))
        assertEnergy(0.0, 3600, recordedTotalEnergyForDay(listOf(older, newer, tied), day, day.dayStart))
    }

    @Test
    fun elapsedDstDaysAndWholeSecondsDistinguishCompleteFromAlmostComplete() {
        val rome = ZoneId.of("Europe/Rome")
        for ((localDate, elapsedSeconds) in listOf(
            LocalDate.of(2026, 3, 29) to 82_800L,
            LocalDate.of(2026, 10, 25) to 90_000L,
        )) {
            val dst = requireNotNull(localDate.reportingDay(rome))
            assertEquals(elapsedSeconds, Duration.between(dst.dayStart, dst.dayEnd).seconds)
            val full = record("full", dst.dayStart, dst.dayEnd, 1984.125)
            val almost = record("almost", dst.dayStart, dst.dayEnd.minusMillis(1), 0.0)
            val fractional = record("fractional", dst.dayEnd.minusMillis(999), dst.dayEnd, 500.0)
            assertEnergy(1984.125, elapsedSeconds, recordedTotalEnergyForDay(listOf(full), dst, dst.dayStart))
            assertEnergy(0.0, elapsedSeconds - 1, recordedTotalEnergyForDay(listOf(almost), dst, dst.dayStart))
            assertNull(recordedTotalEnergyForDay(listOf(fractional), dst, dst.dayStart))
        }
    }

    @Test
    fun recordsStartingBeforeTheOneDateLookbackDoNotDependOnBatchBoundary() = runBlocking {
        val client = client()
        val first = date.minusDays(2)
        val older = record("too-early-for-last", day.dayStart.minusSeconds(86_401), day.dayStart.plusSeconds(1800), 1800.0)
        client.overrides.readRecords = Stub { request ->
            assertEquals(TotalCaloriesBurnedRecord::class, request.recordType)
            val coversOlderStart = request.timeRangeFilter.startTime!!.isBefore(older.startTime)
            ReadRecordsResponse(if (coversOlderStart) listOf(older) else emptyList(), null)
        }
        val wholeBatch = HealthConnectReader.readHistory(client, utc, range(first), includeTotalEnergy = true)
        val singleDay = HealthConnectReader.readHistory(client, utc, range(), includeTotalEnergy = true)
        assertEquals(setOf(first, date.minusDays(1)), wholeBatch.keys)
        assertEquals(emptyMap<LocalDate, DailyTotals>(), singleDay)
    }

    @Test
    fun deniedLookbackDiscardsPriorPageAndReadsOnlyAvailableRequestedRecords() = runBlocking {
        val client = client()
        val overwritten = record("old", day.dayStart.minusSeconds(10), day.dayStart.plusSeconds(70), 100.0, revision = 2)
        val current = record("available", day.dayStart.plusSeconds(10), day.dayStart.plusSeconds(3610), 90.0)
        val padded = TimeRangeFilter.between(day.dayStart.minusSeconds(86_400), day.dayEnd)
        val exact = TimeRangeFilter.between(day.dayStart, day.dayEnd)
        var requests = 0
        client.overrides.readRecords = Stub { actual ->
            val request = requests++
            assertEquals(ReadRecordsRequest(TotalCaloriesBurnedRecord::class, if (request < 2) padded else exact,
                pageSize = 500, pageToken = if (request == 1) "next" else null), actual)
            if (request == 1) throw SecurityException("Before provider history permission floor.")
            ReadRecordsResponse(listOf(if (request == 0) overwritten else current), if (request == 0) "next" else null)
        }
        val actual = HealthConnectReader.readHistory(client, utc, range(), includeTotalEnergy = true)
        assertEquals(mapOf(date to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(90.0, 3600))), actual)
        assertEquals(3, requests)
    }

    @Test
    fun missingScopeOrCapabilitySkipsProviderWhileRevokedApprovedAccessBlocks() = runBlocking {
        val client = client()
        client.overrides.readRecords = stub { error("No authorized raw read.") }
        assertEquals(emptyMap<LocalDate, DailyTotals>(), HealthConnectReader.readHistory(client, utc, range()))
        assertEquals(emptyMap<LocalDate, DailyTotals>(), HealthConnectReader.readHistory(client, utc, range(),
            includeTotalEnergy = true, allowedMeasurements = emptySet()))
        val revoked = client(grant = false)
        revoked.overrides.readRecords = stub { error("Health Connect access was revoked.") }
        assertThrows(SecurityException::class.java) {
            runBlocking { HealthConnectReader.readHistory(revoked, utc, range(), includeTotalEnergy = true) }
        }
        Unit
    }

    @Test
    fun incompletePagingFailsWithoutReturningPartialTotals() {
        val client = client()
        val hour = record("hour", day.dayStart, day.dayStart.plusSeconds(3600), 80.0)
        for ((error, responder) in listOf(
            IllegalStateException::class.java to Stub { _: ReadRecordsRequest<out androidx.health.connect.client.records.Record> ->
                ReadRecordsResponse(listOf(hour), "repeated")
            },
            SecurityException::class.java to stub { throw SecurityException("Provider denied both ranges") },
            CancellationException::class.java to stub { throw CancellationException("Import paused by owner") },
        )) {
            client.overrides.readRecords = responder
            assertThrows(error) {
                runBlocking { HealthConnectReader.readHistory(client, utc, range(), includeTotalEnergy = true) }
            }
        }
        var requests = 0
        client.overrides.readRecords = Stub { ReadRecordsResponse(listOf(hour), "page-${++requests}") }
        assertThrows(IllegalStateException::class.java) {
            runBlocking { HealthConnectReader.readHistory(client, utc, range(), includeTotalEnergy = true) }
        }
        assertEquals(400, requests)
    }

    private fun range(first: LocalDate = date) = ReportingDateRange.parse(first.toString(), date.toString(), date.plusDays(1))

    private fun client(grant: Boolean = true) = FakeHealthConnectClient(
        permissionController = FakePermissionController(grantAll = false).apply { if (grant) grantPermission(permission) },
    ).apply {
        overrides.aggregate = stub { error("The recorded total must never use Health Connect derived energy.") }
    }

    private fun record(
        id: String,
        start: Instant,
        end: Instant,
        kcal: Double,
        origin: String = "org.fixture.primary",
        revision: Long = 1,
    ) = TotalCaloriesBurnedRecord(
        startTime = start, startZoneOffset = null,
        endTime = end, endZoneOffset = null,
        energy = Energy.kilocalories(kcal),
        metadata = Metadata.autoRecorded(Device(Device.TYPE_WATCH, "Fixture", "Watch"))
            .populatedWithTestValues(id, DataOrigin(origin), Instant.EPOCH.plusSeconds(revision)),
    )

    private fun assertEnergy(kcal: Double, coverage: Long, actual: RecordedTotalEnergy?) {
        val reading = requireNotNull(actual)
        assertEquals(kcal, reading.kilocalories, 0.000000001)
        assertEquals(coverage, reading.coverageSeconds)
    }
}
