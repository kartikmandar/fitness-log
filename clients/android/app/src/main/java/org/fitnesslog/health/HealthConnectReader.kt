package org.fitnesslog.health

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.aggregate.AggregationResult
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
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
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.Vo2MaxRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.AggregateGroupByDurationRequest
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.units.Energy
import androidx.health.connect.client.units.Mass
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeParseException
import java.time.temporal.ChronoUnit
import kotlin.math.roundToInt
import kotlin.reflect.KClass

internal val validHrvRmssdMillis = 1.0..200.0

data class DailyTotals(
    val steps: Int? = null,
    val sleepMinutes: Int? = null,
    val exerciseMinutes: Double? = null,
    val activeEnergyKcal: Double? = null,
    val weightKg: Double? = null,
    val weightSourceId: String? = null,
    val clearWeight: Boolean = false,
    val distanceKm: Double? = null,
    val flightsClimbed: Double? = null,
    val heartRateBpm: Double? = null,
    val restingHeartRateBpm: Double? = null,
    val bodyFatPct: Double? = null,
    val leanMassKg: Double? = null,
    val bodyTempC: Double? = null,
    val cardioFitness: Double? = null,
    val bloodOxygenPct: Double? = null,
    val respiratoryRate: Double? = null,
    val bloodPressure: DailyBloodPressure? = null,
    val sleepStages: DailySleepStages? = null,
    val waterMl: Double? = null,
    val dietaryEnergyKcal: Double? = null,
    val carbohydrateG: Double? = null,
    val proteinG: Double? = null,
    val fatG: Double? = null,
    val fiberG: Double? = null,
    val sugarG: Double? = null,
    val sodiumMg: Double? = null,
    val caffeineMg: Double? = null,
    val bloodGlucoseMgDl: Double? = null,
    val vitaminDUg: Double? = null,
    val vitaminB12Ug: Double? = null,
    val ironMg: Double? = null,
    val calciumMg: Double? = null,
    val hrvRmssdMs: Double? = null,
    val recordedTotalEnergy: RecordedTotalEnergy? = null,
    val potassiumMg: Double? = null,
    val magnesiumMg: Double? = null,
    val zincMg: Double? = null,
    val vitaminCMg: Double? = null,
) {
    init {
        require(hrvRmssdMs == null || hrvRmssdMs in validHrvRmssdMillis) { "Invalid Health Connect HRV (RMSSD) reading." }
    }

    internal val hasMicronutrients: Boolean
        get() = vitaminDUg != null || vitaminB12Ug != null || ironMg != null || calciumMg != null ||
            potassiumMg != null || magnesiumMg != null || zincMg != null || vitaminCMg != null

    internal val hasNutrition: Boolean
        get() = dietaryEnergyKcal != null || carbohydrateG != null || proteinG != null ||
            fatG != null || fiberG != null || sugarG != null || sodiumMg != null || caffeineMg != null || hasMicronutrients

    val hasData: Boolean
        get() = steps != null || sleepMinutes != null || exerciseMinutes != null ||
            activeEnergyKcal != null || weightKg != null || clearWeight || distanceKm != null ||
            flightsClimbed != null || heartRateBpm != null || restingHeartRateBpm != null ||
            bodyFatPct != null || leanMassKg != null || bodyTempC != null || cardioFitness != null ||
            bloodOxygenPct != null || respiratoryRate != null || bloodPressure != null || sleepStages != null ||
            waterMl != null || hasNutrition || bloodGlucoseMgDl != null || hrvRmssdMs != null || recordedTotalEnergy != null
}

data class DailyBloodPressure(val systolicMmHg: Double, val diastolicMmHg: Double) {
    init {
        require(valid(systolicMmHg, diastolicMmHg)) { "Invalid Health Connect blood pressure reading." }
    }

    internal companion object {
        fun reported(systolic: Double, diastolic: Double): DailyBloodPressure? =
            if (valid(systolic, diastolic)) DailyBloodPressure(systolic, diastolic) else null

        private fun valid(systolic: Double, diastolic: Double): Boolean =
            // Health Connect SDK extension 17 raised both upper bounds to 300 mmHg.
            systolic in 20.0..300.0 && diastolic in 10.0..300.0
    }
}

internal data class ReportingDay(
    val date: LocalDate,
    val dayStart: Instant,
    val dayEnd: Instant,
    val sleepStart: Instant,
    val sleepEnd: Instant,
)

internal const val MAX_HEALTH_BATCH_DAYS = 90
internal val firstHealthDate = LocalDate.of(1901, 1, 1)
internal val lastHealthDate = LocalDate.of(9999, 12, 31)

internal class HistoryDateRange private constructor(val first: LocalDate, val last: LocalDate) {
    val dayCount: Long get() = ChronoUnit.DAYS.between(first, last) + 1

    companion object {
        fun parse(first: String, last: String, today: LocalDate): HistoryDateRange {
            val start = parseDate(first)
            val end = parseDate(last)
            require(start >= firstHealthDate) { "Fitness Log accepts dates from $firstHealthDate." }
            require(start <= end) { "Choose an end date on or after the start date." }
            require(end <= lastHealthDate) { "Choose a date on or before $lastHealthDate." }
            require(end < today) { "Choose completed dates before $today in the reporting timezone." }
            return HistoryDateRange(start, end)
        }

        private fun parseDate(value: String): LocalDate = try {
            LocalDate.parse(value.trim())
        } catch (_: DateTimeParseException) {
            throw IllegalArgumentException("Enter both dates as YYYY-MM-DD.")
        }
    }
}

internal class ReportingDateRange private constructor(val first: LocalDate, val last: LocalDate) {
    fun days(zone: ZoneId): List<ReportingDay> =
        generateSequence(first) { date -> if (date < last) date.plusDays(1) else null }
            .mapNotNull { it.reportingDay(zone) }.toList()

    companion object {
        fun parse(first: String, last: String, today: LocalDate): ReportingDateRange {
            val range = HistoryDateRange.parse(first, last, today)
            require(range.dayCount <= MAX_HEALTH_BATCH_DAYS) {
                "Choose up to $MAX_HEALTH_BATCH_DAYS calendar days per report."
            }
            return ReportingDateRange(range.first, range.last)
        }
    }
}

internal fun completedReportingDays(zone: ZoneId, clock: Clock): List<ReportingDay> =
    generateSequence(LocalDate.now(clock.withZone(zone)).minusDays(1)) { it.minusDays(1) }
        .mapNotNull { it.reportingDay(zone) }.take(7).toList().asReversed()

internal fun LocalDate.reportingDay(zone: ZoneId): ReportingDay? {
    val dayStart = atStartOfDay(zone).toInstant()
    val dayEnd = plusDays(1).atStartOfDay(zone).toInstant()
    if (dayStart >= dayEnd) return null // A time-zone change skipped this date.
    val priorDate = dayStart.minusNanos(1).atZone(zone).toLocalDate()
    return ReportingDay(
        date = this,
        dayStart = dayStart,
        dayEnd = dayEnd,
        // Assign sleep to the reporting date by the prior-noon to noon rule.
        sleepStart = priorDate.atTime(LocalTime.NOON).atZone(zone).toInstant(),
        sleepEnd = atTime(LocalTime.NOON).atZone(zone).toInstant(),
    )
}

private fun Duration.boundedMinutes(maxMinutes: Long): Double? {
    if (isNegative || this > Duration.ofMinutes(maxMinutes)) return null
    return seconds / 60.0 + nano / 60_000_000_000.0
}

private fun Double.boundedHealthValue(maximum: Double): Double? = takeIf { it in 0.0..maximum }

// Match the four-decimal health normalization in app/shared_server.py. Native nutrition
// aggregates can contain a sum of tiny unset sentinels that would become a stored zero.
private fun Double.roundsToHealthReportZero(): Boolean = this * 10_000.0 + 0.5 < 1.0

private class Nutrient<T : Any>(
    val metric: AggregateMetric<T>,
    val amount: (NutritionRecord) -> T?,
    private val toReportUnits: (T) -> Double,
    private val maximum: Double = 100_000.0,
) {
    fun total(aggregate: AggregationResult): Double? =
        aggregate[metric]?.let(toReportUnits)?.boundedHealthValue(maximum)
}

private object Nutrition {
    val energy = Nutrient(NutritionRecord.ENERGY_TOTAL, NutritionRecord::energy, Energy::inKilocalories)
    val carbs = Nutrient(NutritionRecord.TOTAL_CARBOHYDRATE_TOTAL, NutritionRecord::totalCarbohydrate, Mass::inGrams)
    val protein = Nutrient(NutritionRecord.PROTEIN_TOTAL, NutritionRecord::protein, Mass::inGrams)
    val fat = Nutrient(NutritionRecord.TOTAL_FAT_TOTAL, NutritionRecord::totalFat, Mass::inGrams)
    val fiber = Nutrient(NutritionRecord.DIETARY_FIBER_TOTAL, NutritionRecord::dietaryFiber, Mass::inGrams)
    val sugar = Nutrient(NutritionRecord.SUGAR_TOTAL, NutritionRecord::sugar, Mass::inGrams)
    val sodium = Nutrient(NutritionRecord.SODIUM_TOTAL, NutritionRecord::sodium, Mass::inMilligrams, 1_000_000.0)
    val caffeine = Nutrient(NutritionRecord.CAFFEINE_TOTAL, NutritionRecord::caffeine, Mass::inMilligrams)
    val vitaminD = Nutrient(NutritionRecord.VITAMIN_D_TOTAL, NutritionRecord::vitaminD, Mass::inMicrograms, MAX_MICRONUTRIENT_UG)
    val vitaminB12 = Nutrient(NutritionRecord.VITAMIN_B12_TOTAL, NutritionRecord::vitaminB12, Mass::inMicrograms, MAX_MICRONUTRIENT_UG)
    val iron = Nutrient(NutritionRecord.IRON_TOTAL, NutritionRecord::iron, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val calcium = Nutrient(NutritionRecord.CALCIUM_TOTAL, NutritionRecord::calcium, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val potassium = Nutrient(NutritionRecord.POTASSIUM_TOTAL, NutritionRecord::potassium, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val magnesium = Nutrient(NutritionRecord.MAGNESIUM_TOTAL, NutritionRecord::magnesium, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val zinc = Nutrient(NutritionRecord.ZINC_TOTAL, NutritionRecord::zinc, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val vitaminC = Nutrient(NutritionRecord.VITAMIN_C_TOTAL, NutritionRecord::vitaminC, Mass::inMilligrams, MAX_MICRONUTRIENT_MG)
    val fields: List<Nutrient<*>> = listOf(energy, carbs, protein, fat, fiber, sugar, sodium, caffeine)
    val micronutrients: List<Nutrient<*>> = listOf(vitaminD, vitaminB12, iron, calcium)
    val expandedMicronutrients: List<Nutrient<*>> = listOf(potassium, magnesium, zinc, vitaminC)
}

object HealthConnectReader {
    private const val LATEST_POINT_PAGE_SIZE = 50
    private const val LATEST_POINT_MAX_PAGES = 20

    val permissions: Set<String> = ReviewedMetric.entries.mapTo(mutableSetOf()) { it.readPermission }

    fun historyAvailable(client: HealthConnectClient): Boolean =
        client.features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_HISTORY) ==
            HealthConnectFeatures.FEATURE_STATUS_AVAILABLE

    fun backgroundAvailable(client: HealthConnectClient): Boolean =
        client.features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND) ==
            HealthConnectFeatures.FEATURE_STATUS_AVAILABLE

    suspend fun read(
        client: HealthConnectClient,
        zone: ZoneId,
        clock: Clock = Clock.systemUTC(),
        allowedMeasurements: Set<String> = permissions,
        includeSleepStages: Boolean = false,
        includeMicronutrients: Boolean = false,
        includeHrvRmssd: Boolean = false,
        includeTotalEnergy: Boolean = false,
        includeExpandedMicronutrients: Boolean = false,
    ): Map<LocalDate, DailyTotals> = readDays(client, zone, completedReportingDays(zone, clock),
        allowedMeasurements, includeSleepStages, includeMicronutrients, includeHrvRmssd, includeTotalEnergy,
        includeExpandedMicronutrients)

    internal suspend fun readHistory(
        client: HealthConnectClient,
        zone: ZoneId,
        dates: ReportingDateRange,
        includeSleepStages: Boolean = false,
        allowedMeasurements: Set<String> = permissions,
        includeMicronutrients: Boolean = false,
        includeHrvRmssd: Boolean = false,
        includeTotalEnergy: Boolean = false,
        failOnSleepStageReadError: Boolean = false,
        includeExpandedMicronutrients: Boolean = false,
    ): Map<LocalDate, DailyTotals> = readDays(client, zone, dates.days(zone), allowedMeasurements,
        includeSleepStages, includeMicronutrients, includeHrvRmssd, includeTotalEnergy, includeExpandedMicronutrients,
        failOnSleepStageReadError)

    private suspend fun readDays(
        client: HealthConnectClient,
        zone: ZoneId,
        days: List<ReportingDay>,
        allowedMeasurements: Set<String>,
        includeSleepStages: Boolean,
        includeMicronutrients: Boolean,
        includeHrvRmssd: Boolean,
        includeTotalEnergy: Boolean,
        includeExpandedMicronutrients: Boolean,
        failOnSleepStageReadError: Boolean = false,
    ): Map<LocalDate, DailyTotals> {
        if (days.isEmpty()) return emptyMap()
        val providerPermissions = client.permissionController.getGrantedPermissions()
        val granted = providerPermissions.intersect(allowedMeasurements)
        val readExercise = ReviewedMetric.EXERCISE.readPermission in granted
        val readOvernightExercise = readExercise &&
            PERMISSION_READ_HEALTH_DATA_HISTORY in providerPermissions
        val readHydration = ReviewedMetric.HYDRATION.readPermission in granted
        val totalEnergyPermission = ReviewedMetric.TOTAL_ENERGY.readPermission
        val recordedTotalEnergy = if (includeTotalEnergy && totalEnergyPermission in allowedMeasurements) {
            if (totalEnergyPermission !in providerPermissions) {
                throw SecurityException("Health Connect total energy access was removed.")
            }
            readRecordedTotalEnergy(client, zone, days)
        } else emptyMap()
        val nutritionFields = if (ReviewedMetric.NUTRITION.readPermission in granted) Nutrition.fields else emptyList()
        val micronutrients = if (includeMicronutrients && nutritionFields.isNotEmpty()) Nutrition.micronutrients
            else emptyList()
        val expandedMicronutrients = if (includeExpandedMicronutrients && nutritionFields.isNotEmpty()) Nutrition.expandedMicronutrients
            else emptyList()
        val dayMetrics = buildSet<AggregateMetric<*>> {
            if (ReviewedMetric.STEPS.readPermission in granted) add(StepsRecord.COUNT_TOTAL)
            if (readExercise && !readOvernightExercise) add(ExerciseSessionRecord.EXERCISE_DURATION_TOTAL)
            if (ReviewedMetric.ACTIVE_ENERGY.readPermission in granted) add(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL)
            if (ReviewedMetric.DISTANCE.readPermission in granted) add(DistanceRecord.DISTANCE_TOTAL)
            if (ReviewedMetric.FLIGHTS.readPermission in granted) add(FloorsClimbedRecord.FLOORS_CLIMBED_TOTAL)
            if (ReviewedMetric.HEART_RATE.readPermission in granted) add(HeartRateRecord.BPM_AVG)
            if (ReviewedMetric.RESTING_HEART_RATE.readPermission in granted) add(RestingHeartRateRecord.BPM_AVG)
            if (readHydration) add(HydrationRecord.VOLUME_TOTAL)
            nutritionFields.mapTo(this) { it.metric }
        }
        val nutritionOptions = listOf(
            nutritionFields + micronutrients + expandedMicronutrients,
            nutritionFields + micronutrients,
            nutritionFields,
        ).distinct()
        val aggregateOptions = nutritionOptions.map { fields -> dayMetrics + fields.map { it.metric } }
        var aggregateOption = 0
        suspend fun dailyAggregate(day: ReportingDay): AggregationResult {
            val range = TimeRangeFilter.between(day.dayStart, day.dayEnd)
            // Downgrade for the rest of the report if an older provider rejects optional metrics.
            while (aggregateOption < aggregateOptions.lastIndex) {
                try {
                    return client.aggregate(AggregateRequest(metrics = aggregateOptions[aggregateOption], timeRangeFilter = range))
                } catch (_: IllegalArgumentException) {
                    aggregateOption++
                } catch (_: UnsupportedOperationException) {
                    aggregateOption++
                }
            }
            return client.aggregate(AggregateRequest(metrics = dayMetrics, timeRangeFilter = range))
        }
        val readSleep = ReviewedMetric.SLEEP.readPermission in granted
        val sleepStages = if (readSleep && includeSleepStages) {
            readSleepStages(client, days, failOnReadError = failOnSleepStageReadError)
        } else emptyMap()
        val readWeight = ReviewedMetric.WEIGHT.readPermission in granted
        val readBloodOxygen = ReviewedMetric.BLOOD_OXYGEN.readPermission in granted
        val readRespiratoryRate = ReviewedMetric.RESPIRATORY_RATE.readPermission in granted
        val hrvRmssd = if (includeHrvRmssd && ReviewedMetric.HRV_RMSSD.readPermission in granted) {
            latestOnReportingDates(client, HeartRateVariabilityRmssdRecord::class, zone, days,
                HeartRateVariabilityRmssdRecord::time)
        } else emptyMap()
        val bodyFat = if (ReviewedMetric.BODY_FAT.readPermission in granted) {
            latestOnReportingDates(client, BodyFatRecord::class, zone, days, BodyFatRecord::time)
        } else emptyMap()
        val leanMass = if (ReviewedMetric.LEAN_MASS.readPermission in granted) {
            latestOnReportingDates(client, LeanBodyMassRecord::class, zone, days, LeanBodyMassRecord::time)
        } else emptyMap()
        val bodyTemp = if (ReviewedMetric.BODY_TEMPERATURE.readPermission in granted) {
            latestOnReportingDates(client, BodyTemperatureRecord::class, zone, days, BodyTemperatureRecord::time)
        } else emptyMap()
        val vo2Max = if (ReviewedMetric.VO2_MAX.readPermission in granted) {
            latestOnReportingDates(client, Vo2MaxRecord::class, zone, days, Vo2MaxRecord::time)
        } else emptyMap()
        val bloodPressure = if (ReviewedMetric.BLOOD_PRESSURE.readPermission in granted) {
            latestOnReportingDates(client, BloodPressureRecord::class, zone, days, BloodPressureRecord::time)
        } else emptyMap()
        val bloodGlucose = if (ReviewedMetric.BLOOD_GLUCOSE.readPermission in granted) {
            glucoseOnReportingDates(client, zone, days)
        } else emptyMap()
        if (dayMetrics.isEmpty() && !readOvernightExercise && recordedTotalEnergy.isEmpty() && !readSleep && !readWeight && !readBloodOxygen &&
            !readRespiratoryRate && hrvRmssd.isEmpty() && bodyFat.isEmpty() && leanMass.isEmpty() && bodyTemp.isEmpty() && vo2Max.isEmpty() &&
            bloodPressure.isEmpty() && bloodGlucose.isEmpty()) return emptyMap()

        val totals = mutableMapOf<LocalDate, DailyTotals>()
        val nutritionTotals = mutableMapOf<ReportingDay, Map<Nutrient<*>, Double>>()
        for (day in days) {
            val daily = if (dayMetrics.isNotEmpty()) dailyAggregate(day) else null
            if (nutritionFields.isNotEmpty() && daily != null) {
                val nutrients = nutritionOptions[aggregateOption].mapNotNull { field ->
                    field.total(daily)?.let { field to it }
                }.toMap()
                if (nutrients.isNotEmpty()) nutritionTotals[day] = nutrients
            }
            val sleep = if (readSleep && day.sleepStart < day.sleepEnd) {
                client.aggregate(
                    AggregateRequest(
                        metrics = setOf(SleepSessionRecord.SLEEP_DURATION_TOTAL),
                        timeRangeFilter = TimeRangeFilter.between(day.sleepStart, day.sleepEnd),
                    ),
                )
            } else null
            val weight = if (readWeight) latestWeight(client, day) else null
            // These sensors can write frequently. Ask Health Connect for one point per completed day.
            val oxygen = if (readBloodOxygen) {
                latestOnDay(client, OxygenSaturationRecord::class, day, OxygenSaturationRecord::time)
            } else null
            val respiration = if (readRespiratoryRate) {
                latestOnDay(client, RespiratoryRateRecord::class, day, RespiratoryRateRecord::time)
            } else null
            val hydration = daily.takeIf { readHydration }
            val exercise = if (readOvernightExercise) overnightExerciseDuration(client, day)
                else daily?.get(ExerciseSessionRecord.EXERCISE_DURATION_TOTAL)
            totals[day.date] = DailyTotals(
                steps = daily?.get(StepsRecord.COUNT_TOTAL)?.takeIf { it in 0L..200_000L }?.toInt(),
                sleepMinutes = sleep?.get(SleepSessionRecord.SLEEP_DURATION_TOTAL)
                    ?.boundedMinutes(1_440)?.roundToInt(),
                exerciseMinutes = exercise?.boundedMinutes(3_000),
                activeEnergyKcal = daily?.get(ActiveCaloriesBurnedRecord.ACTIVE_CALORIES_TOTAL)
                    ?.inKilocalories?.takeIf { it in 0.0..100_000.0 },
                weightKg = weight?.weight?.inKilograms?.takeIf { it in 0.0..1_000.0 },
                weightSourceId = weight?.metadata?.id?.takeIf { it.isNotBlank() },
                distanceKm = daily?.get(DistanceRecord.DISTANCE_TOTAL)?.inKilometers?.takeIf { it in 0.0..20_000.0 },
                flightsClimbed = daily?.get(FloorsClimbedRecord.FLOORS_CLIMBED_TOTAL)?.takeIf { it in 0.0..100_000.0 },
                heartRateBpm = daily?.get(HeartRateRecord.BPM_AVG)?.takeIf { it in 1L..300L }?.toDouble(),
                restingHeartRateBpm = daily?.get(RestingHeartRateRecord.BPM_AVG)?.takeIf { it in 1L..300L }?.toDouble(),
                bodyFatPct = bodyFat[day.date]?.percentage?.value?.takeIf { it in 0.0..100.0 },
                leanMassKg = leanMass[day.date]?.mass?.inKilograms?.takeIf { it in 0.0..1_000.0 },
                bodyTempC = bodyTemp[day.date]?.temperature?.inCelsius?.takeIf { it in 0.0..100.0 },
                cardioFitness = vo2Max[day.date]?.vo2MillilitersPerMinuteKilogram?.takeIf { it in 0.0..100.0 },
                bloodOxygenPct = oxygen?.percentage?.value?.takeIf { it in 0.0..100.0 },
                respiratoryRate = respiration?.rate?.takeIf { it in 0.0..1_000.0 },
                bloodPressure = bloodPressure[day.date]?.let { reading ->
                    DailyBloodPressure.reported(reading.systolic.inMillimetersOfMercury, reading.diastolic.inMillimetersOfMercury)
                },
                sleepStages = sleepStages[day.date],
                waterMl = hydration?.get(HydrationRecord.VOLUME_TOTAL)?.inMilliliters?.boundedHealthValue(1_000_000.0),
                bloodGlucoseMgDl = bloodGlucose[day.date],
                hrvRmssdMs = hrvRmssd[day.date]?.heartRateVariabilityMillis?.takeIf { it in validHrvRmssdMillis },
                recordedTotalEnergy = recordedTotalEnergy[day.date],
            )
        }
        val unverified = unverifiedNutritionZeroes(client, nutritionTotals)
        for ((day, values) in nutritionTotals) {
            val trusted = values - unverified[day].orEmpty()
            totals[day.date] = totals.getValue(day.date).copy(
                dietaryEnergyKcal = trusted[Nutrition.energy],
                carbohydrateG = trusted[Nutrition.carbs],
                proteinG = trusted[Nutrition.protein],
                fatG = trusted[Nutrition.fat],
                fiberG = trusted[Nutrition.fiber],
                sugarG = trusted[Nutrition.sugar],
                sodiumMg = trusted[Nutrition.sodium],
                caffeineMg = trusted[Nutrition.caffeine],
                vitaminDUg = trusted[Nutrition.vitaminD],
                vitaminB12Ug = trusted[Nutrition.vitaminB12],
                ironMg = trusted[Nutrition.iron],
                calciumMg = trusted[Nutrition.calcium],
                potassiumMg = trusted[Nutrition.potassium],
                magnesiumMg = trusted[Nutrition.magnesium],
                zincMg = trusted[Nutrition.zinc],
                vitaminCMg = trusted[Nutrition.vitaminC],
            )
        }
        return totals.filterValues(DailyTotals::hasData)
    }

    private suspend fun readRecordedTotalEnergy(
        client: HealthConnectClient,
        zone: ZoneId,
        days: List<ReportingDay>,
    ): Map<LocalDate, RecordedTotalEnergy> = buildMap {
        // Use small batches for backfills. Enforce the same one-date lookback for every day,
        // so the result does not depend on the date range or where it is divided into batches.
        fun contextualStart(day: ReportingDay) =
            day.dayStart.minusNanos(1).atZone(zone).toLocalDate().atStartOfDay(zone).toInstant()

        for (batch in days.chunked(3)) {
            val first = batch.first()
            val end = batch.last().dayEnd
            suspend fun load(start: Instant): List<TotalCaloriesBurnedRecord> {
                val records = mutableListOf<TotalCaloriesBurnedRecord>()
                readRecordPages(client, TotalCaloriesBurnedRecord::class, TimeRangeFilter.between(start, end),
                    maxPages = 400) { record ->
                    if (record.startTime >= start && record.startTime < end) records.add(record)
                    true
                }
                return records
            }
            // Older raw starts can cross midnight but may lie outside the granted history.
            // If widening is rejected, discard any partially read pages and try the requested range.
            val records = try {
                load(contextualStart(first))
            } catch (_: SecurityException) {
                load(first.dayStart)
            }
            for (day in batch) {
                recordedTotalEnergyForDay(records, day, contextualStart(day))?.let { put(day.date, it) }
            }
        }
    }

    private suspend fun overnightExerciseDuration(client: HealthConnectClient, day: ReportingDay): Duration? {
        val length = Duration.between(day.dayStart, day.dayEnd)
        if (length.isZero) return null
        val exercise = ExerciseSessionRecord.EXERCISE_DURATION_TOTAL
        // With past-data access, Android can omit another app's sessions that began before the query.
        // Give the provider one preceding bucket to reconcile those sessions, then discard that bucket.
        val buckets = try {
            client.aggregateGroupByDuration(AggregateGroupByDurationRequest(
                metrics = setOf(exercise),
                timeRangeFilter = TimeRangeFilter.between(day.dayStart.minus(length), day.dayEnd),
                timeRangeSlicer = length,
            ))
        } catch (_: IllegalArgumentException) {
            null
        } catch (_: UnsupportedOperationException) {
            null
        }
        if (buckets != null) {
            return buckets.singleOrNull { it.startTime == day.dayStart && it.endTime == day.dayEnd }
                ?.result?.get(exercise)
        }
        return client.aggregate(AggregateRequest(setOf(exercise),
            TimeRangeFilter.between(day.dayStart, day.dayEnd)))[exercise]
    }

    private suspend fun unverifiedNutritionZeroes(
        client: HealthConnectClient,
        totals: Map<ReportingDay, Map<Nutrient<*>, Double>>,
    ): Map<ReportingDay, Set<Nutrient<*>>> {
        val unverified = mutableMapOf<ReportingDay, MutableSet<Nutrient<*>>>()
        for ((day, nutrients) in totals) {
            val zeroes = nutrients.filterValues { it.roundsToHealthReportZero() }.keys.toMutableSet()
            if (zeroes.isNotEmpty()) unverified[day] = zeroes
        }
        val end = unverified.keys.maxOfOrNull { it.dayEnd } ?: return emptyMap()
        suspend fun confirm(window: TimeRangeFilter) {
            readRecordPages(client, NutritionRecord::class, window, ascending = false) { record ->
                val candidates = unverified.iterator()
                for ((day, fields) in candidates) {
                    if (record.startTime < day.dayEnd && record.endTime > day.dayStart) {
                        fields.removeAll { it.amount(record) != null }
                        if (fields.isEmpty()) candidates.remove()
                    }
                }
                unverified.isNotEmpty()
            }
        }
        // Raw reads filter by start time. Scan newest first so a crossing record can confirm
        // a zero even if it started before the first reporting day. AndroidX exposes absent fields as null.
        try {
            confirm(TimeRangeFilter.before(end))
        } catch (_: SecurityException) {
            val start = unverified.keys.minOfOrNull { it.dayStart }
            if (start != null) {
                try {
                    confirm(TimeRangeFilter.between(start, end))
                } catch (_: SecurityException) {
                    // The provider withheld the evidence. Keep unconfirmed values missing.
                }
            }
        }
        return unverified
    }

    private suspend fun <T : Record> latestOnReportingDates(
        client: HealthConnectClient,
        type: KClass<T>,
        zone: ZoneId,
        days: List<ReportingDay>,
        timeOf: (T) -> Instant,
    ): Map<LocalDate, T> {
        val latest = mutableMapOf<LocalDate, T>()
        val byTime = measurementOrder(timeOf)
        readOnReportingDates(client, type, zone, days, timeOf) { date, record ->
            val previous = latest[date]
            if (previous == null || byTime.compare(record, previous) > 0) latest[date] = record
        }
        return latest
    }

    private fun <T : Record> measurementOrder(timeOf: (T) -> Instant): Comparator<T> =
        compareBy(timeOf, { it.metadata.lastModifiedTime }, { it.metadata.id })

    private suspend fun glucoseOnReportingDates(
        client: HealthConnectClient,
        zone: ZoneId,
        days: List<ReportingDay>,
    ): Map<LocalDate, Double> {
        data class Samples(var total: Double = 0.0, var count: Long = 0)
        val samples = mutableMapOf<LocalDate, Samples>()
        readOnReportingDates(client, BloodGlucoseRecord::class, zone, days, BloodGlucoseRecord::time) { date, record ->
            val level = record.level.inMilligramsPerDeciliter.boundedHealthValue(10_000.0)
            if (level != null) {
                val day = samples.getOrPut(date) { Samples() }
                day.total += level
                day.count += 1
            }
        }
        return samples.mapValues { (_, day) -> day.total / day.count }
    }

    private suspend fun <T : Record> readOnReportingDates(
        client: HealthConnectClient,
        type: KClass<T>,
        zone: ZoneId,
        days: List<ReportingDay>,
        timeOf: (T) -> Instant,
        consume: (LocalDate, T) -> Unit,
    ) {
        val dates = days.associateBy { it.date }
        val window = TimeRangeFilter.between(days.first().dayStart, days.last().dayEnd)
        readRecordPages(client, type, window) { record ->
            val time = timeOf(record)
            val day = dates[time.atZone(zone).toLocalDate()]
            if (day != null && time >= day.dayStart && time < day.dayEnd) consume(day.date, record)
            true
        }
    }

    private suspend fun <T : Record> latestOnDay(
        client: HealthConnectClient,
        type: KClass<T>,
        day: ReportingDay,
        timeOf: (T) -> Instant,
        checkSameRevision: (T, T) -> Unit = { _, _ -> },
    ): T? {
        var latest: T? = null
        val byTime = measurementOrder(timeOf)
        readRecordPages(client, type, TimeRangeFilter.between(day.dayStart, day.dayEnd),
            ascending = false, maxPages = LATEST_POINT_MAX_PAGES, pageSize = LATEST_POINT_PAGE_SIZE) { record ->
            val time = timeOf(record)
            check(time >= day.dayStart && time < day.dayEnd) {
                "Health Connect returned a record outside the reporting date."
            }
            val previous = latest
            if (previous == null) {
                latest = record
            } else {
                // Health Connect orders by measurement time, with no tie order across pages.
                val previousTime = timeOf(previous)
                if (time < previousTime) return@readRecordPages false
                check(time == previousTime) { "Health Connect returned records out of time order." }
                val order = byTime.compare(record, previous)
                if (order == 0) checkSameRevision(record, previous)
                if (order > 0) latest = record
            }
            true
        }
        return latest
    }

    internal suspend fun latestWeight(client: HealthConnectClient, day: ReportingDay): WeightRecord? =
        latestOnDay(client, WeightRecord::class, day, WeightRecord::time) { record, previous ->
            check(record.weight == previous.weight) {
                "Health Connect returned different weights for the same record revision."
            }
        }
}

internal suspend fun <T : Record> readRecordPages(
    client: HealthConnectClient,
    type: KClass<T>,
    window: TimeRangeFilter,
    ascending: Boolean = true,
    maxPages: Int = Int.MAX_VALUE,
    pageSize: Int = 500,
    shouldContinue: (T) -> Boolean,
) {
    val cursors = mutableSetOf<String>()
    var cursor: String? = null
    var pagesRead = 0
    do {
        check(++pagesRead <= maxPages) { "Health Connect returned too many records in the reporting window." }
        val page = client.readRecords(ReadRecordsRequest(type, window, ascendingOrder = ascending,
            pageSize = pageSize, pageToken = cursor))
        for (record in page.records) {
            if (!shouldContinue(record)) return
        }
        cursor = page.pageToken?.takeIf { it.isNotEmpty() }
        check(cursor == null || cursors.add(cursor)) { "Health Connect did not advance the record search." }
    } while (cursor != null)
}
