package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission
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
import org.json.JSONObject
import java.time.LocalDate
import java.time.ZoneId
import java.util.UUID
import kotlin.reflect.KClass

internal enum class ReviewedMetric(
    val label: String,
    private val recordType: KClass<out Record>,
    val hasReading: (DailyTotals) -> Boolean,
) {
    STEPS("Steps", StepsRecord::class, { it.steps != null }),
    SLEEP("Sleep", SleepSessionRecord::class, { it.sleepMinutes != null || it.sleepStages != null }),
    EXERCISE("Exercise", ExerciseSessionRecord::class, { it.exerciseMinutes != null }),
    ACTIVE_ENERGY("Active energy", ActiveCaloriesBurnedRecord::class, { it.activeEnergyKcal != null }),
    TOTAL_ENERGY("Recorded total energy", TotalCaloriesBurnedRecord::class, { it.recordedTotalEnergy != null }),
    DISTANCE("Distance", DistanceRecord::class, { it.distanceKm != null }),
    FLIGHTS("Floors climbed", FloorsClimbedRecord::class, { it.flightsClimbed != null }),
    HEART_RATE("Average heart rate", HeartRateRecord::class, { it.heartRateBpm != null }),
    RESTING_HEART_RATE("Resting heart rate", RestingHeartRateRecord::class, { it.restingHeartRateBpm != null }),
    HRV_RMSSD("Heart rate variability (RMSSD)", HeartRateVariabilityRmssdRecord::class, { it.hrvRmssdMs != null }),
    BODY_FAT("Body fat", BodyFatRecord::class, { it.bodyFatPct != null }),
    LEAN_MASS("Lean mass", LeanBodyMassRecord::class, { it.leanMassKg != null }),
    BODY_TEMPERATURE("Body temperature", BodyTemperatureRecord::class, { it.bodyTempC != null }),
    VO2_MAX("VO₂ max", Vo2MaxRecord::class, { it.cardioFitness != null }),
    BLOOD_OXYGEN("Blood oxygen", OxygenSaturationRecord::class, { it.bloodOxygenPct != null }),
    RESPIRATORY_RATE("Respiratory rate", RespiratoryRateRecord::class, { it.respiratoryRate != null }),
    BLOOD_PRESSURE("Blood pressure", BloodPressureRecord::class, { it.bloodPressure != null }),
    WEIGHT("Weight", WeightRecord::class, { it.weightKg != null || it.clearWeight }),
    HYDRATION("Hydration", HydrationRecord::class, { it.waterMl != null }),
    NUTRITION("Nutrition", NutritionRecord::class, DailyTotals::hasNutrition),
    BLOOD_GLUCOSE("Blood glucose", BloodGlucoseRecord::class, { it.bloodGlucoseMgDl != null });

    val readPermission: String
        get() = HealthPermission.getReadPermission(recordType)
}

internal data class ReportCoverage(
    val firstDay: LocalDate,
    val lastDay: LocalDate,
    val metricDays: Map<ReviewedMetric, Int>,
    val weightRemovals: List<LocalDate>,
    val sleepStageDays: Int,
) {
    fun requiredPermissions(requiresHistoryAccess: Boolean = false): Set<String> = buildSet {
        metricDays.filterValues { it > 0 }.keys.mapTo(this) { it.readPermission }
        if (requiresHistoryAccess) add(PERMISSION_READ_HEALTH_DATA_HISTORY)
    }
}

internal fun HealthQueueState.queueReport(
    zone: ZoneId,
    days: Map<LocalDate, DailyTotals>,
    requiresHistoryAccess: Boolean = false,
    automaticConsentId: String? = null,
    nextWeightToken: String? = null,
    nextWeightEvidence: Map<LocalDate, Set<WeightEvidence>>? = null,
    newKey: () -> String = { UUID.randomUUID().toString() },
): HealthQueueState {
    check(pending == null && conflictExpected == null) { "Finish the saved batch before reviewing another." }
    check(nextSequence in 1..MAX_HEALTH_SEQUENCE) { "This device has no sequences left." }
    val monitor = weightMonitor?.takeIf { it.zoneId == zone.id }
    check(nextWeightToken == null || (monitor != null && automaticConsentId == null)) {
        "Review weight corrections before uploading them manually."
    }
    check(nextWeightEvidence == null || nextWeightToken != null) { "Deferred weight evidence requires a reviewed correction." }
    val weightSources = if (monitor == null) emptyMap() else days.mapNotNull { (date, totals) ->
        val source = totals.weightSourceId
        if (totals.weightKg != null && !source.isNullOrBlank() && source.length <= 256) date to source else null
    }.toMap()
    return copy(weightMonitor = monitor, pending = PendingHealthBatch(
        nextSequence, newKey(), HealthUploader.encodeBatch(zone, nextSequence, days, allowWeightCorrection = nextWeightToken != null),
        requiresHistoryAccess, automaticConsentId, weightSources, nextWeightToken, nextWeightEvidence,
    ))
}

internal fun HealthQueueState.recordResult(result: HealthBatchResult): HealthQueueState = when (result) {
    is HealthBatchResult.Accepted -> confirmReceipt(result.sequence)
    is HealthBatchResult.Conflict -> copy(conflictExpected = result.expectedSequence)
}

internal fun HealthQueueState.confirmReceipt(sequence: Long): HealthQueueState {
    val accepted = checkNotNull(pending?.takeIf { it.sequence == sequence }) { "The server returned an unexpected batch sequence." }
    val updatedMonitor = weightMonitor?.let { monitor ->
        val days = JSONObject(accepted.body).getJSONObject("days")
        val recorded = monitor.sourceIds.toMutableMap()
        for (day in days.keys()) {
            if (days.getJSONObject(day).optJSONObject("health")?.has("weightKg") == true) recorded.remove(LocalDate.parse(day))
        }
        recorded.putAll(accepted.weightSources)
        val sources = recorded.entries.sortedByDescending { it.key }.take(MAX_HEALTH_BATCH_DAYS).associate { it.toPair() }
        val deferred = accepted.nextWeightEvidence ?: monitor.deferredWeightEvidence
        monitor.copy(token = accepted.nextWeightToken ?: monitor.token,
            sourceIds = sources, deferredWeightEvidence = deferred.filterKeys(sources::containsKey))
    }
    return copy(nextSequence = sequence + 1, pending = null, conflictExpected = null, weightMonitor = updatedMonitor)
}

internal val HealthQueueState.initialResumeSequence: Long?
    get() = conflictExpected?.takeIf {
        nextSequence == 1L && pending?.sequence == 1L && pending.nextWeightToken == null && it in 2..MAX_HEALTH_SEQUENCE
    }

internal fun HealthQueueState.resumeFirstBatch(
    newKey: () -> String = { UUID.randomUUID().toString() },
): HealthQueueState {
    val expected = checkNotNull(initialResumeSequence) { "Only a first-batch sequence can be resumed here." }
    val stalled = checkNotNull(pending)
    val key = newKey()
    check(key != stalled.key) { "The replacement batch must use a new key." }
    val body = JSONObject(stalled.body).put("sequence", expected).toString()
    // Resuming a conflict is an explicit manual action, including when the original batch was automatic.
    return copy(nextSequence = expected, pending = stalled.copy(sequence = expected, key = key, body = body, automaticConsentId = null),
        conflictExpected = null)
}

internal fun coverageOf(days: Map<LocalDate, DailyTotals>): ReportCoverage = ReportCoverage(
    days.keys.min(),
    days.keys.max(),
    ReviewedMetric.entries.associateWith { metric -> days.values.count(metric.hasReading) },
    days.filterValues { it.clearWeight }.keys.sorted(),
    days.values.count { it.sleepStages != null },
)

internal fun PendingHealthBatch.coverage(zone: ZoneId, requireCompleteCoverage: Boolean = false): ReportCoverage =
    JSONObject(body).reportCoverage(zone, requireCompleteCoverage)

internal fun JSONObject.reportCoverage(zone: ZoneId, requireCompleteCoverage: Boolean = false): ReportCoverage {
    check(getString("timezone") == zone.id) { "The saved batch uses a different reporting timezone." }
    val days = getJSONObject("days")
    val totals = days.keys().asSequence().associate { dayKey ->
        val date = LocalDate.parse(dayKey)
        val day = days.getJSONObject(dayKey)
        val health = day.optJSONObject("health")
        date to DailyTotals(
            steps = if (day.has("steps") && !day.isNull("steps")) day.getInt("steps") else null,
            sleepMinutes = if (day.has("sleepMinutes") && !day.isNull("sleepMinutes")) day.getInt("sleepMinutes") else null,
            exerciseMinutes = health?.optionalReading("exerciseMinutes"),
            activeEnergyKcal = health?.optionalReading("activeEnergyKcal"),
            weightKg = health?.optionalReading("weightKg"),
            clearWeight = health?.let { it.has("weightKg") && it.isNull("weightKg") } == true,
            distanceKm = health?.optionalReading("distanceKm"),
            flightsClimbed = health?.optionalReading("flightsClimbed"),
            heartRateBpm = health?.optionalReading("heartRateBpm"),
            restingHeartRateBpm = health?.optionalReading("restingHeartRateBpm"),
            bodyFatPct = health?.optionalReading("bodyFatPct"),
            leanMassKg = health?.optionalReading("leanMassKg"),
            bodyTempC = health?.optionalReading("bodyTempC"),
            cardioFitness = health?.optionalReading("cardioFitness"),
            bloodOxygenPct = health?.optionalReading("bloodOxygenPct"),
            respiratoryRate = health?.optionalReading("respiratoryRate"),
            bloodPressure = health?.bloodPressureReading(),
            sleepStages = health?.sleepStageReading(),
            waterMl = health?.optionalBoundedReading("waterMl"),
            dietaryEnergyKcal = health?.optionalBoundedReading("dietaryEnergyKcal"),
            carbohydrateG = health?.optionalBoundedReading("carbohydrateG"),
            proteinG = health?.optionalBoundedReading("proteinG"),
            fatG = health?.optionalBoundedReading("fatG"),
            fiberG = health?.optionalBoundedReading("fiberG"),
            sugarG = health?.optionalBoundedReading("sugarG"),
            sodiumMg = health?.optionalBoundedReading("sodiumMg"),
            caffeineMg = health?.optionalBoundedReading("caffeineMg"),
            bloodGlucoseMgDl = health?.optionalBoundedReading("bloodGlucoseMgDl"),
            vitaminDUg = health?.optionalBoundedReading("vitaminDUg"),
            vitaminB12Ug = health?.optionalBoundedReading("vitaminB12Ug"),
            ironMg = health?.optionalBoundedReading("ironMg"),
            calciumMg = health?.optionalBoundedReading("calciumMg"),
            potassiumMg = health?.optionalBoundedReading("potassiumMg"),
            magnesiumMg = health?.optionalBoundedReading("magnesiumMg"),
            zincMg = health?.optionalBoundedReading("zincMg"),
            vitaminCMg = health?.optionalBoundedReading("vitaminCMg"),
            hrvRmssdMs = health?.optionalReading("hrvRmssdMs"),
            recordedTotalEnergy = health?.recordedTotalEnergyReading()?.also { it.requireFits(date, zone) },
        )
    }
    if (requireCompleteCoverage) requireCoveredFields(days, HealthUploader.encodeDailyTotals(totals))
    return coverageOf(totals)
}

private fun requireCoveredFields(originalDays: JSONObject, coveredDays: JSONObject) {
    // The server also accepts measurements other clients produce and explicit null clears.
    // Every history payload field must be represented by the Android coverage calculation.
    for (date in originalDays.keys()) {
        val original = originalDays.getJSONObject(date)
        val covered = coveredDays.getJSONObject(date)
        require(original.fieldNames() == covered.fieldNames() &&
            original.optJSONObject("health").fieldNames() == covered.optJSONObject("health").fieldNames()) {
            "The saved history contains unsupported measurements or corrections."
        }
    }
}

private fun JSONObject?.fieldNames(): Set<String> = this?.keys()?.asSequence()?.toSet().orEmpty()

private fun JSONObject.optionalReading(field: String): Double? =
    if (has(field) && !isNull(field)) getDouble(field) else null

private fun JSONObject.optionalBoundedReading(field: String): Double? {
    if (!has(field)) return null
    val reading = opt(field) as? Number
        ?: throw IllegalArgumentException("A saved Health Connect report needs a number for $field.")
    return boundedHealthReading(field, reading.toDouble())
}

private fun JSONObject.recordedTotalEnergyReading(): RecordedTotalEnergy? {
    if (!has("totalEnergyKcal") && !has("totalEnergyCoverageSeconds")) return null
    val kilocalories = opt("totalEnergyKcal") as? Number
    val coverage = when (val value = opt("totalEnergyCoverageSeconds")) {
        is Int -> value.toLong()
        is Long -> value
        else -> null
    }
    require(kilocalories != null && coverage != null) {
        "A saved total energy reading needs both calories and whole seconds of coverage."
    }
    return RecordedTotalEnergy(kilocalories.toDouble(), coverage)
}

private fun JSONObject.bloodPressureReading(): DailyBloodPressure? {
    if (!has("systolicMmHg") && !has("diastolicMmHg")) return null
    val systolic = opt("systolicMmHg") as? Number
    val diastolic = opt("diastolicMmHg") as? Number
    require(systolic != null && diastolic != null) { "A Health Connect report needs both blood pressure values." }
    return DailyBloodPressure(systolic.toDouble(), diastolic.toDouble())
}

private fun JSONObject.sleepStageReading(): DailySleepStages? {
    val fields = listOf("sleepLightMinutes", "sleepDeepMinutes", "sleepRemMinutes", "sleepAwakeMinutes")
    if (fields.none { has(it) }) return null
    val minutes = fields.map { field ->
        opt(field) as? Int ?: throw IllegalArgumentException("A Health Connect report needs four whole-minute sleep stage values.")
    }
    return DailySleepStages(minutes[0], minutes[1], minutes[2], minutes[3])
}
