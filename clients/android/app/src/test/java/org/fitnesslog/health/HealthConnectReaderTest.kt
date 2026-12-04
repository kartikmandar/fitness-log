package org.fitnesslog.health

import android.annotation.SuppressLint
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.aggregate.AggregationResult as ProviderAggregationResult
import androidx.health.connect.client.aggregate.AggregationResultGroupedByDuration
import androidx.health.connect.client.records.ActiveCaloriesBurnedRecord
import androidx.health.connect.client.records.BloodGlucoseRecord
import androidx.health.connect.client.records.BloodPressureRecord
import androidx.health.connect.client.records.BodyFatRecord
import androidx.health.connect.client.records.BodyTemperatureRecord
import androidx.health.connect.client.records.DistanceRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.FloorsClimbedRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HeartRateVariabilityRmssdRecord
import androidx.health.connect.client.records.HydrationRecord
import androidx.health.connect.client.records.LeanBodyMassRecord
import androidx.health.connect.client.records.NutritionRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RespiratoryRateRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.Vo2MaxRecord
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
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
import androidx.health.connect.client.units.BloodGlucose
import androidx.health.connect.client.units.Energy
import androidx.health.connect.client.units.Length
import androidx.health.connect.client.units.Mass
import androidx.health.connect.client.units.Percentage
import androidx.health.connect.client.units.Pressure
import androidx.health.connect.client.units.Temperature
import androidx.health.connect.client.units.Volume
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

class HealthConnectReaderTest {
    private val zone = ZoneId.of("Europe/Rome")
    private val clock = Clock.fixed(Instant.parse("2026-03-30T00:30:00Z"), zone)
    private val completedDays = completedReportingDays(zone, clock)
    private val day = completedDays.last()
    private val nutritionMetrics = setOf(NutritionRecord.ENERGY_TOTAL, NutritionRecord.TOTAL_CARBOHYDRATE_TOTAL,
        NutritionRecord.PROTEIN_TOTAL, NutritionRecord.TOTAL_FAT_TOTAL, NutritionRecord.DIETARY_FIBER_TOTAL,
        NutritionRecord.SUGAR_TOTAL, NutritionRecord.SODIUM_TOTAL, NutritionRecord.CAFFEINE_TOTAL)
    private val micronutrientMetrics = setOf(NutritionRecord.VITAMIN_D_TOTAL, NutritionRecord.VITAMIN_B12_TOTAL,
        NutritionRecord.IRON_TOTAL, NutritionRecord.CALCIUM_TOTAL)
    private val expandedMicronutrientMetrics = setOf(NutritionRecord.POTASSIUM_TOTAL, NutritionRecord.MAGNESIUM_TOTAL,
        NutritionRecord.ZINC_TOTAL, NutritionRecord.VITAMIN_C_TOTAL)

    @Test
    fun weightUsesTheLatestReadingWithinEachCompletedLocalDay() = runBlocking {
        val client = clientWith(ReviewedMetric.WEIGHT)
        client.overrides.aggregate = stub { error("Activity access was withheld") }
        val requests = completedDays.map {
            ReadRecordsRequest(WeightRecord::class, TimeRangeFilter.between(it.dayStart, it.dayEnd),
                ascendingOrder = false, pageSize = 50)
        }.toMutableList()
        client.overrides.readRecords = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            null // Use the fake's stored records after checking the provider request.
        }
        val sourceIds = client.insertRecords(listOf(
            weight(day.dayEnd.minusSeconds(1), 75.5),
            weight(day.dayStart, 76.5),
            weight(day.dayStart.minusSeconds(1), 77.0),
            weight(day.dayEnd, 74.0),
        )).recordIdsList

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(weightKg = 77.0, weightSourceId = sourceIds[2]),
            day.date to DailyTotals(weightKg = 75.5, weightSourceId = sourceIds[0]),
        ), HealthConnectReader.read(client, zone, clock))
    }

    @Test
    fun equalTimestampWeightsChooseTheSameRevisionAcrossPagesAndProviderOrder() = runBlocking {
        val client = clientWith(ReviewedMetric.WEIGHT)
        val window = TimeRangeFilter.between(day.dayStart, day.dayEnd)
        val measured = day.dayStart.plusSeconds(3_600)
        val revised = measured.plusSeconds(900)
        fun record(id: String, origin: String, time: Instant, modifiedAt: Instant, kg: Double) =
            WeightRecord(time, null, Mass.kilograms(kg),
                Metadata.manualEntry().populatedWithTestValues(id, DataOrigin(origin), modifiedAt))
        val stale = record("z-stale", "org.fixture.mirror", measured, measured, 75.0)
        val other = record("a-edited", "org.fixture.other", measured, revised, 73.0)
        val winner = record("z-edited", "org.fixture.scale", measured, revised, 72.0)
        val earlier = record("earlier", "org.fixture.scale", measured.minusMillis(1), revised.plusSeconds(30), 80.0)
        for (tied in listOf(listOf(stale, other, winner), listOf(winner, other, stale))) {
            val tokens = mutableListOf<String?>()
            client.overrides.readRecords = Stub { request ->
                if (request.timeRangeFilter != window) ReadRecordsResponse(emptyList(), null)
                else {
                    assertEquals(WeightRecord::class, request.recordType)
                    assertFalse(request.ascendingOrder)
                    tokens += request.pageToken
                    when (request.pageToken) {
                        null -> ReadRecordsResponse(listOf(tied.first()), "tie")
                        "tie" -> ReadRecordsResponse(tied.drop(1) + earlier, "strictly-older")
                        else -> error("The search should stop after the newest measurement time.")
                    }
                }
            }
            assertEquals(mapOf(day.date to DailyTotals(weightKg = 72.0, weightSourceId = "z-edited")),
                HealthConnectReader.read(client, zone, clock))
            assertEquals(listOf(null, "tie"), tokens)
        }
    }

    @Test
    fun inconsistentWeightPagesDoNotReturnAPartialCandidate() = runBlocking {
        val client = clientWith(ReviewedMetric.WEIGHT)
        val time = day.dayStart.plusSeconds(60)
        for (inconsistent in listOf(weight(time, 72.0), weight(time.plusMillis(1), 75.0))) {
            client.overrides.readRecords = Stub { request ->
                if (request.pageToken == null) ReadRecordsResponse(listOf(weight(time, 75.0)), "next")
                else ReadRecordsResponse(listOf(inconsistent), null)
            }
            assertTrue(runCatching { HealthConnectReader.latestWeight(client, day) }.exceptionOrNull() is IllegalStateException)
        }
    }

    @Test
    fun hrvReadsOnlySupportedAndApprovedRmssdWithinCompletedReportingDays() = runBlocking {
        val client = clientWith(ReviewedMetric.HRV_RMSSD)
        val request = ReadRecordsRequest(HeartRateVariabilityRmssdRecord::class,
            TimeRangeFilter.between(completedDays.first().dayStart, day.dayEnd), pageSize = 500)
        val earlier = HeartRateVariabilityRmssdRecord(day.dayStart, null, 47.25, Metadata.manualEntry())
        val latest = HeartRateVariabilityRmssdRecord(day.dayEnd.minusSeconds(1), null, 53.75, Metadata.manualEntry())
        client.insertRecords(listOf(earlier, latest,
            HeartRateVariabilityRmssdRecord(day.dayStart.minusSeconds(1), null, 1.0, Metadata.manualEntry()),
            HeartRateVariabilityRmssdRecord(day.dayEnd, null, 200.0, Metadata.manualEntry())))
        client.overrides.aggregate = stub { error("Health Connect does not aggregate RMSSD") }
        client.overrides.readRecords = stub { error("RMSSD requires both a supporting server and granted scope") }
        assertEquals(emptyMap<Any, DailyTotals>(), HealthConnectReader.read(client, zone, clock))
        assertEquals(emptyMap<Any, DailyTotals>(), HealthConnectReader.read(client, zone, clock,
            includeHrvRmssd = true, allowedMeasurements = emptySet()))
        client.overrides.readRecords = Stub { actual ->
            assertEquals(request, actual)
            null
        }
        assertEquals(mapOf(day.date.minusDays(1) to DailyTotals(hrvRmssdMs = 1.0),
            day.date to DailyTotals(hrvRmssdMs = 53.75)),
            HealthConnectReader.read(client, zone, clock, includeHrvRmssd = true))
    }

    @Test
    fun rmssdOnlyReviewsCanReadRecentAndSelectedDatesOnAFullyCapableServer() = runBlocking {
        val client = clientWith(ReviewedMetric.HRV_RMSSD)
        val scope = client.permissionController.getGrantedPermissions()
        val server = HealthCapabilities(sleepStages = true, micronutrients = true, hrvRmssd = true, recordedTotalEnergy = true)
        val capabilities = healthCapabilitiesForScope(scope, shareSleepStages = false) { server }
        assertEquals(HealthCapabilities(hrvRmssd = true), capabilities)
        client.overrides.aggregate = stub { error("This review granted only raw RMSSD readings.") }
        client.insertRecords(listOf(HeartRateVariabilityRmssdRecord(day.dayStart, null, 61.125, Metadata.manualEntry())))

        val expected = mapOf(day.date to DailyTotals(hrvRmssdMs = 61.125))
        assertEquals(expected, HealthConnectReader.read(client, zone, clock,
            allowedMeasurements = scope, includeSleepStages = capabilities.sleepStages,
            includeMicronutrients = capabilities.micronutrients, includeHrvRmssd = capabilities.hrvRmssd,
            includeTotalEnergy = capabilities.recordedTotalEnergy))
        val selected = ReportingDateRange.parse(day.date.toString(), day.date.toString(), day.date.plusDays(1))
        assertEquals(expected, HealthConnectReader.readHistory(client, zone, selected,
            allowedMeasurements = scope, includeSleepStages = capabilities.sleepStages,
            includeMicronutrients = capabilities.micronutrients, includeHrvRmssd = capabilities.hrvRmssd,
            includeTotalEnergy = capabilities.recordedTotalEnergy))
    }

    @Test
    fun activeEnergyReadsOnlyGrantedDailyAggregateAndPreservesMeasuredZero() = runBlocking {
        val client = clientWith(ReviewedMetric.ACTIVE_ENERGY)
        val metric = ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL
        val requests = completedDays.map {
            AggregateRequest(setOf(metric), TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.readRecords = stub { error("Weight access was withheld") }
        client.overrides.aggregate = Stub { request ->
            assertEquals(requests.removeAt(0), request)
            AggregationResult(metrics = when (requests.size) {
                0 -> mapOf(metric to Energy.kilocalories(0.0))
                1 -> mapOf(metric to Energy.calories(125_000.0))
                2 -> mapOf(metric to Energy.kilocalories(100_001.0))
                else -> emptyMap()
            })
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(activeEnergyKcal = 125.0),
            day.date to DailyTotals(activeEnergyKcal = 0.0),
        ), HealthConnectReader.read(client, zone, clock))
    }

    @Test
    fun historyReadsSelectedOlderDatesAndOmitsProviderGaps() = runBlocking {
        val range = ReportingDateRange.parse("2019-10-25", "2019-10-28", day.date)
        val dates = range.days(zone)
        val chosenDay = dates[2]
        val metric = ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL
        val types = setOf(ReviewedMetric.ACTIVE_ENERGY, ReviewedMetric.WEIGHT)
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(types.mapTo(mutableSetOf()) { it.readPermission })
        val client = FakeHealthConnectClient(permissionController = permissions)
        client.overrides.readRecords = stub { error("Weight was granted after approval and is outside this import") }
        val requests = dates.map {
            AggregateRequest(setOf(metric), TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        val chosenRequest = requests[2]
        client.overrides.aggregate = Stub { request ->
            assertEquals(requests.removeAt(0), request)
            if (request == chosenRequest) AggregationResult(metrics = mapOf(metric to Energy.kilocalories(91.5)))
            else AggregationResult()
        }

        assertEquals(mapOf(chosenDay.date to DailyTotals(activeEnergyKcal = 91.5)),
            HealthConnectReader.readHistory(client, zone, range,
                allowedMeasurements = setOf(ReviewedMetric.ACTIVE_ENERGY.readPermission)))
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun historyByItselfDoesNotReadAnyMeasurement() = runBlocking {
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermission(PERMISSION_READ_HEALTH_DATA_HISTORY)
        val client = FakeHealthConnectClient(permissionController = permissions)
        client.overrides.aggregate = stub { error("No measurements were granted") }
        client.overrides.readRecords = stub { error("No measurements were granted") }
        assertFalse(HealthConnectReader.historyAvailable(client))
        val range = ReportingDateRange.parse("2019-10-25", "2019-10-28", day.date)
        assertEquals(emptyMap<Any, DailyTotals>(), HealthConnectReader.readHistory(client, zone, range))
    }

    @Test
    fun recentExerciseWithPastDataUsesExactReportingBucketsAndKeepsMissingDaysAbsent() = runBlocking {
        val autumnClock = Clock.fixed(Instant.parse("2026-10-27T00:30:00Z"), zone)
        val days = completedReportingDays(zone, autumnClock)
        val autumnDay = LocalDate.of(2026, 10, 25)
        val zeroDay = days.first().date
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(setOf(ReviewedMetric.EXERCISE.readPermission, PERMISSION_READ_HEALTH_DATA_HISTORY))
        val client = FakeHealthConnectClient(permissionController = permissions)
        val requestedDays = days.iterator()
        client.overrides.aggregate = stub { error("An empty grouped day must not fall through to a second query") }
        client.overrides.readRecords = stub { error("Exercise imports do not read workout session details") }
        client.overrides.aggregateGroupByDuration = Stub { actual ->
            val reportingDay = requestedDays.next()
            val length = Duration.between(reportingDay.dayStart, reportingDay.dayEnd)
            if (reportingDay.date == autumnDay) assertEquals(Duration.ofHours(25), length)
            val lookbackStart = reportingDay.dayStart.minus(length)
            assertEquals(AggregateGroupByDurationRequest(setOf(exercise),
                TimeRangeFilter.between(lookbackStart, reportingDay.dayEnd), length), actual)
            val recorded = when (reportingDay.date) {
                zeroDay -> Duration.ZERO
                autumnDay.plusDays(1) -> Duration.ofSeconds(1_215)
                else -> null
            }
            buildList {
                add(AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to Duration.ofHours(2))),
                    lookbackStart, reportingDay.dayStart, ZoneOffset.UTC))
                if (recorded != null) {
                    add(AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to recorded)),
                        reportingDay.dayStart, reportingDay.dayEnd, ZoneOffset.UTC))
                }
            }
        }

        assertEquals(mapOf(zeroDay to DailyTotals(exerciseMinutes = 0.0),
            autumnDay.plusDays(1) to DailyTotals(exerciseMinutes = 20.25)),
            HealthConnectReader.read(client, zone, autumnClock))
        assertFalse(requestedDays.hasNext())
        assertEquals(emptyMap<LocalDate, DailyTotals>(),
            HealthConnectReader.read(client, zone, autumnClock, allowedMeasurements = emptySet()))
    }

    @Test
    fun recentExerciseWithoutPastDataKeepsTheOrdinaryAggregate() = runBlocking {
        val client = clientWith(ReviewedMetric.EXERCISE)
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val requestedDays = completedDays.iterator()
        client.overrides.aggregateGroupByDuration = stub { error("Grouping must not require a new grant") }
        client.overrides.aggregate = Stub { actual ->
            val reportingDay = requestedDays.next()
            assertEquals(AggregateRequest(setOf(exercise),
                TimeRangeFilter.between(reportingDay.dayStart, reportingDay.dayEnd)), actual)
            if (reportingDay == day) AggregationResult(metrics = mapOf(exercise to Duration.ofSeconds(1_215)))
            else AggregationResult()
        }

        assertEquals(mapOf(day.date to DailyTotals(exerciseMinutes = 20.25)), HealthConnectReader.read(client, zone, clock))
        assertFalse(requestedDays.hasNext())
    }

    @Test
    fun exerciseHistoryWithoutPastDataGrantUsesTheFullFallBackDayAndKeepsFractionalMinutes() = runBlocking {
        val day = LocalDate.of(2026, 10, 25)
        val range = ReportingDateRange.parse(day.toString(), day.plusDays(1).toString(), day.plusDays(2))
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val fields = setOf(exercise)
        val allowed = setOf(ReviewedMetric.EXERCISE.readPermission)
        val client = clientWith(ReviewedMetric.EXERCISE, ReviewedMetric.STEPS)
        val firstMidnight = Instant.parse("2026-10-24T22:00:00Z")
        val nextMidnight = Instant.parse("2026-10-25T23:00:00Z")
        val afterNextMidnight = Instant.parse("2026-10-26T23:00:00Z")
        val requests = mutableListOf(
            AggregateRequest(fields, TimeRangeFilter.between(firstMidnight, nextMidnight)),
            AggregateRequest(fields, TimeRangeFilter.between(nextMidnight, afterNextMidnight)),
        )
        client.overrides.aggregate = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            if (requests.isNotEmpty()) {
                AggregationResult(metrics = mapOf(exercise to Duration.ofSeconds(3_030)))
            } else {
                AggregationResult()
            }
        }
        client.overrides.readRecords = stub { error("Exercise imports use daily aggregates without reading session records") }
        client.overrides.aggregateGroupByDuration = stub { error("A bounded historical read requires the past-data grant") }

        assertEquals(mapOf(day to DailyTotals(exerciseMinutes = 50.5)),
            HealthConnectReader.readHistory(client, zone, range, allowedMeasurements = allowed))
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun exerciseHistoryWithPastAccessKeepsOnlyTheExactReportingDay() = runBlocking {
        checkGroupedExerciseDay("2026-03-29", "2026-03-28T23:00:00Z", 23, Duration.ofSeconds(2_235), 37.25)
        checkGroupedExerciseDay("2026-10-14", "2026-10-13T22:00:00Z", 24, Duration.ZERO, 0.0)
        checkGroupedExerciseDay("2026-10-25", "2026-10-24T22:00:00Z", 25, null, null)
    }

    @Test
    fun exerciseHistoryFallsBackToDayAggregateWhenGroupingIsUnavailable() = runBlocking {
        val date = LocalDate.of(2026, 10, 25)
        val range = ReportingDateRange.parse(date.toString(), date.toString(), date.plusDays(1))
        val start = Instant.parse("2026-10-24T22:00:00Z")
        val end = Instant.parse("2026-10-25T23:00:00Z")
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(setOf(ReviewedMetric.EXERCISE.readPermission, PERMISSION_READ_HEALTH_DATA_HISTORY))
        val client = FakeHealthConnectClient(permissionController = permissions)
        client.overrides.aggregateGroupByDuration = stub { throw UnsupportedOperationException("Grouping unavailable") }
        client.overrides.aggregate = Stub { actual ->
            assertEquals(AggregateRequest(setOf(exercise), TimeRangeFilter.between(start, end)), actual)
            AggregationResult(metrics = mapOf(exercise to Duration.ofSeconds(1_815)))
        }

        assertEquals(mapOf(date to DailyTotals(exerciseMinutes = 30.25)),
            HealthConnectReader.readHistory(client, zone, range))
    }

    @Test
    fun distanceFloorsAndHeartUseNativeDailyAggregatesAndOmitInvalidOrMissingFields() = runBlocking {
        val types = setOf(ReviewedMetric.DISTANCE, ReviewedMetric.FLIGHTS,
            ReviewedMetric.HEART_RATE, ReviewedMetric.RESTING_HEART_RATE)
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(types.mapTo(mutableSetOf()) { it.readPermission })
        val client = FakeHealthConnectClient(permissionController = permissions)
        val metrics = setOf(DistanceRecord.DISTANCE_TOTAL, FloorsClimbedRecord.FLOORS_CLIMBED_TOTAL,
            HeartRateRecord.BPM_AVG, RestingHeartRateRecord.BPM_AVG)
        val requests = completedDays.map {
            AggregateRequest(metrics, TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.aggregate = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            AggregationResult(metrics = when (requests.size) {
                0 -> mapOf(DistanceRecord.DISTANCE_TOTAL to Length.meters(1_250.0),
                    FloorsClimbedRecord.FLOORS_CLIMBED_TOTAL to 2.5,
                    HeartRateRecord.BPM_AVG to 76L, RestingHeartRateRecord.BPM_AVG to 57L)
                1 -> mapOf(DistanceRecord.DISTANCE_TOTAL to Length.meters(0.0),
                    FloorsClimbedRecord.FLOORS_CLIMBED_TOTAL to 0.0, HeartRateRecord.BPM_AVG to 0L)
                else -> emptyMap()
            })
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(distanceKm = 0.0, flightsClimbed = 0.0),
            day.date to DailyTotals(distanceKm = 1.25, flightsClimbed = 2.5, heartRateBpm = 76.0, restingHeartRateBpm = 57.0),
        ), HealthConnectReader.read(client, zone, clock))
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun automaticReaderCanExcludeNewlyGrantedMeasurements() = runBlocking {
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(setOf(ReviewedMetric.STEPS.readPermission, ReviewedMetric.HEART_RATE.readPermission))
        val client = FakeHealthConnectClient(permissionController = permissions)
        val requests = completedDays.map {
            AggregateRequest(setOf(StepsRecord.COUNT_TOTAL), TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.aggregate = Stub { request ->
            assertEquals(requests.removeAt(0), request)
            AggregationResult(metrics = mapOf(StepsRecord.COUNT_TOTAL to 820L))
        }
        val readings = HealthConnectReader.read(client, zone, clock, allowedMeasurements = originalAutomaticMeasurements)
        assertEquals(completedDays.associate { it.date to DailyTotals(steps = 820) }, readings)
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun bodyFatPagesKeepLatestLocalReadingAndPreserveProviderZero() = runBlocking {
        val client = clientWith(ReviewedMetric.BODY_FAT)
        client.overrides.aggregate = stub { error("Body fat uses only raw measurements") }
        val window = TimeRangeFilter.between(completedDays.first().dayStart, day.dayEnd)
        val requests = listOf(
            ReadRecordsRequest(BodyFatRecord::class, window, pageSize = 500),
            ReadRecordsRequest(BodyFatRecord::class, window, pageSize = 500, pageToken = "second-page"),
        ).toMutableList()
        client.overrides.readRecords = Stub { request ->
            assertEquals(requests.removeAt(0), request)
            if (requests.isNotEmpty()) ReadRecordsResponse(listOf(
                BodyFatRecord(day.dayStart, null, Percentage(21.0), Metadata.manualEntry()),
                BodyFatRecord(day.dayStart.minusSeconds(1), null, Percentage(0.0), Metadata.manualEntry()),
            ), "second-page") else ReadRecordsResponse(listOf(
                BodyFatRecord(day.dayEnd.minusSeconds(1), null, Percentage(19.25), Metadata.manualEntry()),
                BodyFatRecord(day.dayEnd, null, Percentage(43.0), Metadata.manualEntry()),
            ), null)
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(bodyFatPct = 0.0),
            day.date to DailyTotals(bodyFatPct = 19.25),
        ), HealthConnectReader.read(client, zone, clock))
        assertEquals(emptyList<ReadRecordsRequest<BodyFatRecord>>(), requests)
    }

    @Test
    fun leanMassTemperatureAndVo2UseNativeUnitsAndAutomaticMeasurementScope() = runBlocking {
        val types = setOf(ReviewedMetric.LEAN_MASS, ReviewedMetric.BODY_TEMPERATURE, ReviewedMetric.VO2_MAX)
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(types.mapTo(mutableSetOf()) { it.readPermission })
        val client = FakeHealthConnectClient(permissionController = permissions)
        val time = day.dayStart.plusSeconds(60)
        client.insertRecords(listOf<Record>(
            LeanBodyMassRecord(time, null, Mass.grams(57_200.0), Metadata.manualEntry()),
            BodyTemperatureRecord(time, null, Metadata.manualEntry(), Temperature.fahrenheit(95.0)),
            Vo2MaxRecord(time, null, Metadata.manualEntry(), 48.5),
            Vo2MaxRecord(day.dayEnd, null, Metadata.manualEntry(), 53.0),
        ))

        val daily = checkNotNull(HealthConnectReader.read(client, zone, clock)[day.date])
        assertEquals(DailyTotals(leanMassKg = 57.2, bodyTempC = 35.0, cardioFitness = 48.5), daily)
        val leanOnly = setOf(ReviewedMetric.LEAN_MASS.readPermission)
        assertEquals(mapOf(day.date to DailyTotals(leanMassKg = 57.2)),
            HealthConnectReader.read(client, zone, clock, allowedMeasurements = leanOnly))
        assertEquals(emptyMap<Any, DailyTotals>(),
            HealthConnectReader.read(client, zone, clock, allowedMeasurements = originalAutomaticMeasurements))
    }

    @Test
    fun oxygenAndRespiratoryUseOneLatestPointPerCompletedDay() = runBlocking {
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(setOf(ReviewedMetric.BLOOD_OXYGEN.readPermission, ReviewedMetric.RESPIRATORY_RATE.readPermission))
        val client = FakeHealthConnectClient(permissionController = permissions)
        val requests = completedDays.flatMap { date ->
            val range = TimeRangeFilter.between(date.dayStart, date.dayEnd)
            listOf<ReadRecordsRequest<*>>(
                ReadRecordsRequest(OxygenSaturationRecord::class, range, ascendingOrder = false, pageSize = 50),
                ReadRecordsRequest(RespiratoryRateRecord::class, range, ascendingOrder = false, pageSize = 50),
            )
        }.toMutableList()
        client.overrides.aggregate = stub { error("Vitals are point measurements") }
        client.overrides.readRecords = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            val measurement = when (requests.size) {
                0 -> RespiratoryRateRecord(day.dayEnd.minusSeconds(1), null, 15.625, Metadata.manualEntry())
                1 -> OxygenSaturationRecord(day.dayStart, null, Percentage(96.75), Metadata.manualEntry())
                3 -> OxygenSaturationRecord(day.dayStart.minusSeconds(1), null, Percentage(0.0), Metadata.manualEntry())
                else -> null
            }
            ReadRecordsResponse<Record>(listOfNotNull(measurement), null)
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(bloodOxygenPct = 0.0),
            day.date to DailyTotals(bloodOxygenPct = 96.75, respiratoryRate = 15.625),
        ), HealthConnectReader.read(client, zone, clock))
        assertEquals(emptyList<ReadRecordsRequest<*>>(), requests)
        assertEquals(emptyMap<Any, DailyTotals>(),
            HealthConnectReader.read(client, zone, clock, allowedMeasurements = originalAutomaticMeasurements))
    }

    @Test
    fun oxygenAndRespiratoryResolveEqualTimesAcrossPagesInEitherProviderOrder() = runBlocking {
        val client = clientWith(ReviewedMetric.BLOOD_OXYGEN, ReviewedMetric.RESPIRATORY_RATE)
        client.overrides.aggregate = stub { error("Vitals are point measurements") }
        val window = TimeRangeFilter.between(day.dayStart, day.dayEnd)
        val measured = day.dayStart.plusSeconds(60)
        val revised = measured.plusSeconds(900)
        fun metadata(id: String, modified: Instant) =
            Metadata.manualEntry().populatedWithTestValues(id, DataOrigin("org.fixture.vitals"), modified)
        val staleOxygen = OxygenSaturationRecord(measured, null, Percentage(96.0), metadata("stale-o2", measured))
        val revisedOxygen = OxygenSaturationRecord(measured, null, Percentage(98.0), metadata("revised-o2", revised))
        val earlierOxygen = OxygenSaturationRecord(measured.minusSeconds(1), null, Percentage(99.0),
            metadata("earlier-o2", revised.plusSeconds(1)))
        val staleRate = RespiratoryRateRecord(measured, null, 14.0, metadata("stale-rate", measured))
        val revisedRate = RespiratoryRateRecord(measured, null, 17.0, metadata("revised-rate", revised))
        val earlierRate = RespiratoryRateRecord(measured.minusSeconds(1), null, 22.0,
            metadata("earlier-rate", revised.plusSeconds(1)))

        for (reversed in listOf(false, true)) {
            val pages = mutableListOf<String?>()
            client.overrides.readRecords = Stub { actual ->
                if (actual.timeRangeFilter != window) {
                    assertNull(actual.pageToken)
                    ReadRecordsResponse<Record>(emptyList(), null)
                } else {
                    pages += actual.pageToken
                    when (actual.recordType) {
                        OxygenSaturationRecord::class -> when (actual.pageToken) {
                            null -> ReadRecordsResponse(listOf(if (reversed) revisedOxygen else staleOxygen), "oxygen-tie")
                            "oxygen-tie" -> ReadRecordsResponse(listOf(if (reversed) staleOxygen else revisedOxygen,
                                earlierOxygen), "oxygen-older")
                            else -> error("An older oxygen page must not be read.")
                        }
                        RespiratoryRateRecord::class -> when (actual.pageToken) {
                            null -> ReadRecordsResponse(listOf(if (reversed) staleRate else revisedRate), "respiratory-tie")
                            "respiratory-tie" -> ReadRecordsResponse(listOf(if (reversed) revisedRate else staleRate,
                                earlierRate), "respiratory-older")
                            else -> error("An older respiratory page must not be read.")
                        }
                        else -> error("Only the approved vitals should be read.")
                    }
                }
            }
            assertEquals(mapOf(day.date to DailyTotals(bloodOxygenPct = 98.0, respiratoryRate = 17.0)),
                HealthConnectReader.read(client, zone, clock))
            assertEquals(listOf(null, "oxygen-tie", null, "respiratory-tie"), pages)
        }
    }

    @Test
    fun bloodPressureUsesBothNumbersFromTheLatestSampleAndKeepsMidnightBoundary() = runBlocking {
        val client = clientWith(ReviewedMetric.BLOOD_PRESSURE)
        client.overrides.aggregate = stub { error("Blood pressure uses a single measurement") }
        client.insertRecords(listOf(
            bloodPressure(day.dayStart, 145.75, 65.25),
            bloodPressure(day.dayEnd.minusSeconds(1), 118.5, 84.375),
            bloodPressure(day.dayEnd, 121.25, 81.5),
        ))

        assertEquals(mapOf(day.date to DailyTotals(bloodPressure = DailyBloodPressure(118.5, 84.375))),
            HealthConnectReader.read(client, zone, clock))
    }

    @Test
    fun hydrationAndNutritionRequestDailyTotalsWithoutRawReadsWhenNutrientsAreNonzero() = runBlocking {
        val client = clientWith(ReviewedMetric.HYDRATION, ReviewedMetric.NUTRITION)
        val metrics = nutritionMetrics + HydrationRecord.VOLUME_TOTAL
        val requests = completedDays.map {
            AggregateRequest(metrics, TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.readRecords = stub { error("Only ambiguous nutrient zeroes need raw nutrition records") }
        client.overrides.aggregate = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            dietaryAggregation(when (requests.size) {
                0 -> mapOf(
                    HydrationRecord.VOLUME_TOTAL to 1.25,
                    NutritionRecord.ENERGY_TOTAL to 625.5,
                    NutritionRecord.TOTAL_CARBOHYDRATE_TOTAL to 84.5,
                    NutritionRecord.PROTEIN_TOTAL to 30.25,
                    NutritionRecord.TOTAL_FAT_TOTAL to 12.75,
                    NutritionRecord.DIETARY_FIBER_TOTAL to 6.5,
                    NutritionRecord.SUGAR_TOTAL to 5.25,
                    NutritionRecord.SODIUM_TOTAL to 0.75,
                    NutritionRecord.CAFFEINE_TOTAL to 0.0625,
                )
                1 -> mapOf(
                    HydrationRecord.VOLUME_TOTAL to 0.0,
                    NutritionRecord.SUGAR_TOTAL to 100_000.0,
                    NutritionRecord.TOTAL_FAT_TOTAL to 0.00005,
                )
                2 -> mapOf(
                    HydrationRecord.VOLUME_TOTAL to 1_000.001,
                    NutritionRecord.ENERGY_TOTAL to 100_001.0,
                    NutritionRecord.PROTEIN_TOTAL to 100_001.0,
                    NutritionRecord.TOTAL_FAT_TOTAL to Double.POSITIVE_INFINITY,
                    NutritionRecord.DIETARY_FIBER_TOTAL to Double.NaN,
                    NutritionRecord.SODIUM_TOTAL to 1_000.001,
                    NutritionRecord.CAFFEINE_TOTAL to -0.001,
                )
                else -> emptyMap()
            })
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(waterMl = 0.0, fatG = 0.00005, sugarG = 100_000.0),
            day.date to DailyTotals(waterMl = 1_250.0, dietaryEnergyKcal = 625.5, carbohydrateG = 84.5,
                proteinG = 30.25, fatG = 12.75, fiberG = 6.5, sugarG = 5.25, sodiumMg = 750.0, caffeineMg = 62.5),
        ), HealthConnectReader.read(client, zone, clock))
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun micronutrientTotalsKeepNativeUnitsRealZeroAndAbsentFieldsSeparate() = runBlocking {
        val date = day.date.toString()
        val range = ReportingDateRange.parse(date, date, day.date.plusDays(1))
        val client = clientWith(ReviewedMetric.NUTRITION)
        client.overrides.aggregate = Stub { actual ->
            assertEquals(AggregateRequest(nutritionMetrics + micronutrientMetrics,
                TimeRangeFilter.between(day.dayStart, day.dayEnd)), actual)
            dietaryAggregation(mapOf(
                NutritionRecord.VITAMIN_D_TOTAL to 0.000025,
                NutritionRecord.VITAMIN_B12_TOTAL to Double.MIN_VALUE,
                NutritionRecord.IRON_TOTAL to 0.0,
                NutritionRecord.CALCIUM_TOTAL to 0.375,
            ))
        }
        client.overrides.readRecords = Stub { actual ->
            assertEquals(ReadRecordsRequest(NutritionRecord::class, TimeRangeFilter.before(day.dayEnd),
                ascendingOrder = false, pageSize = 500), actual)
            ReadRecordsResponse(listOf(nutrition(day.dayStart, day.dayStart.plusSeconds(60), iron = 0.0)), "")
        }
        val dayTotals = HealthConnectReader.readHistory(client, zone, range, includeMicronutrients = true).getValue(day.date)
        assertEquals(25.0, checkNotNull(dayTotals.vitaminDUg), 0.000001)
        assertNull(dayTotals.vitaminB12Ug)
        assertEquals(0.0, checkNotNull(dayTotals.ironMg), 0.0)
        assertEquals(375.0, checkNotNull(dayTotals.calciumMg), 0.000001)
    }

    @Test
    fun expandedMicronutrientsRequireSupportAndNutritionAccessAndKeepSparseMilligramValues() = runBlocking {
        val date = day.date.toString()
        val range = ReportingDateRange.parse(date, date, day.date.plusDays(1))
        val window = TimeRangeFilter.between(day.dayStart, day.dayEnd)
        val client = clientWith(ReviewedMetric.NUTRITION)
        client.overrides.aggregate = Stub { actual ->
            assertEquals(AggregateRequest(nutritionMetrics + micronutrientMetrics, window), actual)
            dietaryAggregation(mapOf(
                NutritionRecord.IRON_TOTAL to 0.00825,
                NutritionRecord.POTASSIUM_TOTAL to 0.6251255,
            ))
        }
        client.overrides.readRecords = stub { error("Disabled nutrients should not be read") }
        assertEquals(mapOf(day.date to DailyTotals(ironMg = 8.25)),
            HealthConnectReader.readHistory(client, zone, range, includeMicronutrients = true))
        assertEquals(emptyMap<LocalDate, DailyTotals>(), HealthConnectReader.readHistory(client, zone, range,
            allowedMeasurements = emptySet(), includeExpandedMicronutrients = true))

        client.overrides.aggregate = Stub { actual ->
            assertEquals(AggregateRequest(nutritionMetrics + expandedMicronutrientMetrics, window), actual)
            dietaryAggregation(mapOf(
                NutritionRecord.POTASSIUM_TOTAL to 0.6251255,
                NutritionRecord.MAGNESIUM_TOTAL to 0.0,
                NutritionRecord.ZINC_TOTAL to Double.MIN_VALUE,
                NutritionRecord.VITAMIN_C_TOTAL to 0.0755,
            ))
        }
        client.overrides.readRecords = Stub { actual ->
            assertEquals(ReadRecordsRequest(NutritionRecord::class, TimeRangeFilter.before(day.dayEnd),
                ascendingOrder = false, pageSize = 500), actual)
            val overlaps = nutrition(day.dayStart.minusSeconds(30), day.dayStart.plusSeconds(60), magnesium = 0.0)
            val excluded = nutrition(day.dayStart.minusSeconds(30), day.dayStart, zinc = 0.0)
            ReadRecordsResponse(listOf(overlaps, excluded), "")
        }
        val totals = HealthConnectReader.readHistory(client, zone, range, includeExpandedMicronutrients = true)
            .getValue(day.date)
        assertEquals(625.1255, checkNotNull(totals.potassiumMg), 0.000001)
        assertEquals(0.0, checkNotNull(totals.magnesiumMg), 0.0)
        assertNull(totals.zincMg)
        assertEquals(75.5, checkNotNull(totals.vitaminCMg), 0.000001)
        assertNull(totals.ironMg)
    }

    @Test
    fun providerRejectionOfExpandedMicronutrientsKeepsOriginalMicronutrients() = runBlocking {
        val first = completedDays.first()
        val last = completedDays.last()
        val range = ReportingDateRange.parse(first.date.toString(), last.date.toString(), last.date.plusDays(1))
        val client = clientWith(ReviewedMetric.NUTRITION)
        val original = nutritionMetrics + micronutrientMetrics
        val expanded = AggregateRequest(original + expandedMicronutrientMetrics,
            TimeRangeFilter.between(first.dayStart, first.dayEnd))
        val requests = buildList {
            add(expanded)
            for (day in completedDays) add(AggregateRequest(original,
                TimeRangeFilter.between(day.dayStart, day.dayEnd)))
        }.toMutableList()
        client.overrides.aggregate = Stub { request ->
            assertEquals(requests.removeAt(0), request)
            if (request == expanded) throw UnsupportedOperationException()
            dietaryAggregation(mapOf(NutritionRecord.ENERGY_TOTAL to 42.0, NutritionRecord.CALCIUM_TOTAL to 0.375))
        }
        assertEquals(completedDays.associate { it.date to DailyTotals(dietaryEnergyKcal = 42.0, calciumMg = 375.0) },
            HealthConnectReader.readHistory(client, zone, range, includeMicronutrients = true,
                includeExpandedMicronutrients = true))
        assertEquals(emptyList<AggregateRequest>(), requests)
    }

    @Test
    fun providerRejectionOfOriginalMicronutrientsRetriesBaselineForRemainingDays() = runBlocking {
        val first = completedDays.first()
        val last = completedDays.last()
        val range = ReportingDateRange.parse(first.date.toString(), last.date.toString(), last.date.plusDays(1))
        for (unsupported in listOf(IllegalArgumentException(), UnsupportedOperationException())) {
            val client = clientWith(ReviewedMetric.NUTRITION)
            val expanded = AggregateRequest(nutritionMetrics + micronutrientMetrics,
                TimeRangeFilter.between(first.dayStart, first.dayEnd))
            val requests = buildList {
                add(expanded)
                for (reportingDay in completedDays) add(AggregateRequest(nutritionMetrics,
                    TimeRangeFilter.between(reportingDay.dayStart, reportingDay.dayEnd)))
            }.toMutableList()
            client.overrides.aggregate = Stub { request ->
                assertEquals(requests.removeAt(0), request)
                if (request == expanded) throw unsupported
                dietaryAggregation(mapOf(NutritionRecord.ENERGY_TOTAL to 42.0))
            }
            assertEquals(completedDays.associate { it.date to DailyTotals(dietaryEnergyKcal = 42.0) },
                HealthConnectReader.readHistory(client, zone, range, includeMicronutrients = true))
            assertEquals(emptyList<AggregateRequest>(), requests)
        }
    }

    @Test
    fun expandedNutritionReadsPropagateAuthCancellationAndBaselineErrors() = runBlocking {
        val date = day.date.toString()
        val range = ReportingDateRange.parse(date, date, day.date.plusDays(1))
        for ((failure, calls) in listOf(SecurityException() to 1, CancellationException() to 1,
            IllegalArgumentException() to 2)) {
            val client = clientWith(ReviewedMetric.NUTRITION)
            var requests = 0
            client.overrides.aggregate = stub {
                requests++
                throw failure
            }
            val result = runCatching { HealthConnectReader.readHistory(client, zone, range, includeMicronutrients = true) }
            assertSame(failure, result.exceptionOrNull())
            assertEquals(calls, requests)
        }
    }

    @Test
    fun nutrientZeroesRequireMatchingFieldEvidenceOnTheReportingDate() = runBlocking {
        val range = ReportingDateRange.parse(day.date.minusDays(1).toString(), day.date.toString(), day.date.plusDays(1))
        val previous = range.days(zone).first()
        val client = clientWith(ReviewedMetric.NUTRITION)
        val tinyCaffeineGrams = 1e-9
        val aggregateRequests = range.days(zone).map {
            AggregateRequest(nutritionMetrics, TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.aggregate = Stub { actual ->
            assertEquals(aggregateRequests.removeAt(0), actual)
            val isPrevious = aggregateRequests.isNotEmpty()
            dietaryAggregation(mapOf(
                NutritionRecord.ENERGY_TOTAL to if (isPrevious) 175.5 else 505.0,
                NutritionRecord.PROTEIN_TOTAL to if (isPrevious) 8.5 else 12.0,
                // Native sum leaks the omission sentinel even on a day with a genuine zero.
                NutritionRecord.DIETARY_FIBER_TOTAL to Double.MIN_VALUE,
                NutritionRecord.SUGAR_TOTAL to 0.0,
                NutritionRecord.TOTAL_FAT_TOTAL to if (isPrevious) 0.0 else 2 * Double.MIN_VALUE,
                NutritionRecord.SODIUM_TOTAL to 3 * Double.MIN_VALUE,
                NutritionRecord.CAFFEINE_TOTAL to if (isPrevious) Double.MIN_VALUE else tinyCaffeineGrams,
            ))
        }
        val window = TimeRangeFilter.before(day.dayEnd)
        val requests = listOf(
            ReadRecordsRequest(NutritionRecord::class, window, ascendingOrder = false, pageSize = 500),
            ReadRecordsRequest(NutritionRecord::class, window, ascendingOrder = false, pageSize = 500, pageToken = "older"),
        ).toMutableList()
        client.overrides.readRecords = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            if (requests.isNotEmpty()) ReadRecordsResponse(listOf(
                nutrition(day.dayStart.plusSeconds(60), day.dayStart.plusSeconds(120), fiber = 0.0, caffeine = tinyCaffeineGrams),
                nutrition(day.dayStart.minusSeconds(30), day.dayStart, fat = 0.0),
                nutrition(previous.dayStart, previous.dayStart.plusSeconds(60), protein = 8.5),
            ), "older") else ReadRecordsResponse(listOf(
                // This duration exceeds a one-day lookback and overlaps both reporting days.
                nutrition(previous.dayStart.minusSeconds(36 * 3_600), day.dayStart.plusSeconds(30), sugar = 0.0),
                nutrition(previous.dayStart.minusSeconds(37 * 3_600), previous.dayStart, caffeine = 0.0),
            ), "")
        }

        assertEquals(mapOf(
            previous.date to DailyTotals(dietaryEnergyKcal = 175.5, proteinG = 8.5, fatG = 0.0, sugarG = 0.0),
            day.date to DailyTotals(dietaryEnergyKcal = 505.0, proteinG = 12.0, fiberG = Double.MIN_VALUE, sugarG = 0.0,
                caffeineMg = Mass.grams(tinyCaffeineGrams).inMilligrams),
        ), HealthConnectReader.readHistory(client, zone, range))
        assertEquals(emptyList<AggregateRequest>(), aggregateRequests)
        assertEquals(emptyList<ReadRecordsRequest<NutritionRecord>>(), requests)
    }

    @Test
    fun nutrientZeroesUseTheReportingWindowWhenTheProviderWithholdsEarlierRecords() = runBlocking {
        val date = day.date.toString()
        val range = ReportingDateRange.parse(date, date, day.date.plusDays(1))
        val client = clientWith(ReviewedMetric.NUTRITION)
        client.overrides.aggregate = stub {
            dietaryAggregation(mapOf(NutritionRecord.DIETARY_FIBER_TOTAL to 0.0, NutritionRecord.PROTEIN_TOTAL to 8.5))
        }
        val requests = listOf(
            ReadRecordsRequest(NutritionRecord::class, TimeRangeFilter.before(day.dayEnd),
                ascendingOrder = false, pageSize = 500),
            ReadRecordsRequest(NutritionRecord::class, TimeRangeFilter.between(day.dayStart, day.dayEnd),
                ascendingOrder = false, pageSize = 500),
        ).toMutableList()
        client.overrides.readRecords = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            if (requests.isNotEmpty()) throw SecurityException("Provider history was withheld")
            ReadRecordsResponse(listOf(nutrition(day.dayStart, day.dayStart.plusSeconds(60), fiber = 0.0)), "unneeded")
        }

        assertEquals(mapOf(day.date to DailyTotals(proteinG = 8.5, fiberG = 0.0)),
            HealthConnectReader.readHistory(client, zone, range))
        assertEquals(emptyList<ReadRecordsRequest<NutritionRecord>>(), requests)
    }

    @Test
    fun nutritionAndGlucoseStayUnreadWhenOutsideTheAutomaticScope() = runBlocking {
        val client = clientWith(ReviewedMetric.HYDRATION, ReviewedMetric.NUTRITION, ReviewedMetric.BLOOD_GLUCOSE)
        val requests = completedDays.map {
            AggregateRequest(setOf(HydrationRecord.VOLUME_TOTAL), TimeRangeFilter.between(it.dayStart, it.dayEnd))
        }.toMutableList()
        client.overrides.readRecords = stub { error("Glucose was outside the automatic scope") }
        client.overrides.aggregate = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            AggregationResult(metrics = mapOf(HydrationRecord.VOLUME_TOTAL to Volume.milliliters(0.0),
                NutritionRecord.ENERGY_TOTAL to Energy.kilocalories(40.0)))
        }

        val hydrationOnly = setOf(ReviewedMetric.HYDRATION.readPermission)
        assertEquals(completedDays.associate { it.date to DailyTotals(waterMl = 0.0) },
            HealthConnectReader.read(client, zone, clock, allowedMeasurements = hydrationOnly, includeMicronutrients = true))
        assertEquals(emptyList<AggregateRequest>(), requests)
        assertEquals(emptyMap<Any, DailyTotals>(),
            HealthConnectReader.read(client, zone, clock, allowedMeasurements = originalAutomaticMeasurements))
    }

    @Test
    fun bloodGlucoseUsesAllSamplePagesAndMeansPerSelectedLocalDate() = runBlocking {
        val lastDay = day.date.toString()
        val range = ReportingDateRange.parse(day.date.minusDays(2).toString(), lastDay, day.date.plusDays(1))
        val start = range.days(zone).first().dayStart
        val window = TimeRangeFilter.between(start, day.dayEnd)
        val requests = listOf(
            ReadRecordsRequest(BloodGlucoseRecord::class, window, pageSize = 500),
            ReadRecordsRequest(BloodGlucoseRecord::class, window, pageSize = 500, pageToken = "second-page"),
        ).toMutableList()
        val client = clientWith(ReviewedMetric.BLOOD_GLUCOSE)
        client.overrides.aggregate = stub { error("Glucose uses only raw measurements") }
        val alternateUnit = BloodGlucose.millimolesPerLiter(5.5)
        client.overrides.readRecords = Stub { actual ->
            assertEquals(requests.removeAt(0), actual)
            if (requests.isNotEmpty()) ReadRecordsResponse(listOf(
                glucose(start.minusSeconds(1), BloodGlucose.milligramsPerDeciliter(180.0)),
                glucose(day.dayStart.minusSeconds(1), BloodGlucose.milligramsPerDeciliter(0.0)),
                glucose(day.dayStart, BloodGlucose.milligramsPerDeciliter(100.0)),
            ), "second-page") else ReadRecordsResponse(listOf(
                glucose(day.dayEnd.minusSeconds(1), alternateUnit),
                glucose(day.dayEnd, BloodGlucose.milligramsPerDeciliter(190.0)),
            ), "")
        }

        assertEquals(mapOf(
            day.date.minusDays(1) to DailyTotals(bloodGlucoseMgDl = 0.0),
            day.date to DailyTotals(bloodGlucoseMgDl = (100.0 + alternateUnit.inMilligramsPerDeciliter) / 2.0),
        ), HealthConnectReader.readHistory(client, zone, range))
        assertEquals(emptyList<ReadRecordsRequest<BloodGlucoseRecord>>(), requests)
    }

    // The test factory for nutrient masses needs Android's SdkExtensions. Supply the
    // provider's raw liters, kilocalories and grams to the real SDK metric converters instead.
    @SuppressLint("RestrictedApi")
    private fun dietaryAggregation(values: Map<AggregateMetric<*>, Double>): ProviderAggregationResult =
        ProviderAggregationResult(emptyMap(), values.mapKeys { (metric, _) -> metric.metricKey }, emptySet())

    private fun nutrition(
        start: Instant, end: Instant,
        protein: Double? = null, fat: Double? = null, fiber: Double? = null, sugar: Double? = null, caffeine: Double? = null,
        iron: Double? = null, magnesium: Double? = null, zinc: Double? = null,
    ) = NutritionRecord(
        startTime = start,
        startZoneOffset = null,
        endTime = end,
        endZoneOffset = null,
        protein = protein?.let(Mass.Companion::grams),
        totalFat = fat?.let(Mass.Companion::grams),
        dietaryFiber = fiber?.let(Mass.Companion::grams),
        sugar = sugar?.let(Mass.Companion::grams),
        caffeine = caffeine?.let(Mass.Companion::grams),
        iron = iron?.let(Mass.Companion::grams),
        magnesium = magnesium?.let(Mass.Companion::grams),
        zinc = zinc?.let(Mass.Companion::grams),
        metadata = Metadata.manualEntry(),
    )

    private fun clientWith(vararg metrics: ReviewedMetric): FakeHealthConnectClient {
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(metrics.mapTo(mutableSetOf()) { it.readPermission })
        return FakeHealthConnectClient(permissionController = permissions)
    }

    private suspend fun checkGroupedExerciseDay(
        day: String,
        midnight: String,
        hours: Long,
        duration: Duration?,
        minutes: Double?,
    ) {
        val date = LocalDate.parse(day)
        val range = ReportingDateRange.parse(day, day, date.plusDays(1))
        val start = Instant.parse(midnight)
        val length = Duration.ofHours(hours)
        val end = start.plus(length)
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        val permissions = FakePermissionController(grantAll = false)
        permissions.grantPermissions(setOf(ReviewedMetric.EXERCISE.readPermission, ReviewedMetric.STEPS.readPermission,
            PERMISSION_READ_HEALTH_DATA_HISTORY))
        val client = FakeHealthConnectClient(permissionController = permissions)
        client.overrides.aggregate = stub { error("An empty grouped day must not fall through to a second query") }
        client.overrides.readRecords = stub { error("Exercise imports do not read workout session details") }
        client.overrides.aggregateGroupByDuration = Stub { actual ->
            assertEquals(AggregateGroupByDurationRequest(setOf(exercise),
                TimeRangeFilter.between(start.minus(length), end), length), actual)
            buildList {
                add(AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to Duration.ofHours(2))),
                    start.minus(length), start, ZoneOffset.UTC))
                if (duration != null) {
                    add(AggregationResultGroupedByDuration(AggregationResult(metrics = mapOf(exercise to duration)),
                        start, end, ZoneOffset.UTC))
                }
            }
        }

        val expected = if (minutes == null) emptyMap() else mapOf(date to DailyTotals(exerciseMinutes = minutes))
        assertEquals(expected, HealthConnectReader.readHistory(client, zone, range,
            allowedMeasurements = setOf(ReviewedMetric.EXERCISE.readPermission)))
    }

    private fun glucose(time: Instant, level: BloodGlucose) = BloodGlucoseRecord(
        time = time,
        zoneOffset = null,
        metadata = Metadata.manualEntry(),
        level = level,
    )

    private fun weight(time: Instant, kilograms: Double) = WeightRecord(
        time = time,
        zoneOffset = null,
        weight = Mass.kilograms(kilograms),
        metadata = Metadata.manualEntry(),
    )

    private fun bloodPressure(time: Instant, systolic: Double, diastolic: Double) = BloodPressureRecord(
        time = time,
        zoneOffset = null,
        metadata = Metadata.manualEntry(),
        systolic = Pressure.millimetersOfMercury(systolic),
        diastolic = Pressure.millimetersOfMercury(diastolic),
    )
}
