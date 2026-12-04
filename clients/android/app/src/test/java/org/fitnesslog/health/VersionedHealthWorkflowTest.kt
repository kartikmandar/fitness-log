package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class VersionedHealthWorkflowTest {
    private val date = LocalDate.of(2026, 11, 30)
    private val utc = ZoneId.of("UTC")
    private val days = mapOf(date to DailyTotals(steps = 0, exerciseMinutes = 13.5, activeEnergyKcal = 0.0, weightKg = 75.5))
    private val key = "10000000-0000-4000-8000-000000000001"

    @Test
    fun queuedBodyMatchesTheVersionedContract() {
        val queued = HealthQueueState().queueReport(utc, days) { key }
        val pending = checkNotNull(queued.pending)
        val body = JSONObject(pending.body)
        assertEquals(1L, queued.nextSequence)
        assertEquals(1L, pending.sequence)
        assertEquals(key, pending.key)
        assertEquals(setOf("sequence", "timezone", "days"), body.keys().asSequence().toSet())
        assertEquals(1L, body.getLong("sequence"))
        assertEquals("UTC", body.getString("timezone"))
        val report = body.getJSONObject("days").getJSONObject(date.toString())
        assertEquals(0, report.getInt("steps"))
        assertFalse(report.has("sleepMinutes"))
        val health = report.getJSONObject("health")
        assertEquals(13.5, health.getDouble("exerciseMinutes"), 0.0001)
        assertEquals(0.0, health.getDouble("activeEnergyKcal"), 0.0)
        assertEquals(75.5, health.getDouble("weightKg"), 0.0001)
        val present = setOf(ReviewedMetric.STEPS, ReviewedMetric.EXERCISE, ReviewedMetric.ACTIVE_ENERGY, ReviewedMetric.WEIGHT)
        assertEquals(ReviewedMetric.entries.associateWith { if (it in present) 1 else 0 }, pending.coverage(utc).metricDays)
        assertThrows(IllegalStateException::class.java) { pending.coverage(ZoneId.of("Europe/Rome")) }
    }

    @Test
    fun expandedMetricsKeepTheirWireSemanticsAndPermissionsAfterRetry() {
        val readings = mapOf(date to DailyTotals(distanceKm = 0.0, flightsClimbed = 1.5,
            heartRateBpm = 78.0, restingHeartRateBpm = 59.0))
        val queued = HealthQueueState().queueReport(utc, readings) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(queued)).pending)
        assertEquals(queued.pending, pending)
        val metrics = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(setOf("distanceKm", "flightsClimbed", "heartRateBpm", "restingHeartRateBpm"), metrics.keys().asSequence().toSet())
        assertEquals(0.0, metrics.getDouble("distanceKm"), 0.0)
        assertEquals(1.5, metrics.getDouble("flightsClimbed"), 0.0)
        assertEquals(78.0, metrics.getDouble("heartRateBpm"), 0.0)
        assertEquals(59.0, metrics.getDouble("restingHeartRateBpm"), 0.0)
        assertEquals(setOf("android.permission.health.READ_DISTANCE", "android.permission.health.READ_FLOORS_CLIMBED",
            "android.permission.health.READ_HEART_RATE", "android.permission.health.READ_RESTING_HEART_RATE"),
            pending.coverage(utc).requiredPermissions())
    }

    @Test
    fun rmssdKeepsItsOwnFieldAndReadPermissionAcrossQueuedReplay() {
        val readings = mapOf(date to DailyTotals(hrvRmssdMs = 52.125))
        val saved = HealthQueueState().queueReport(utc, readings) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(saved)).pending)
        assertEquals(saved.pending, pending)
        val health = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(setOf("hrvRmssdMs"), health.keys().asSequence().toSet())
        assertEquals(52.125, health.getDouble("hrvRmssdMs"), 0.0)
        assertEquals(setOf("android.permission.health.READ_HEART_RATE_VARIABILITY"),
            pending.coverage(utc, requireCompleteCoverage = true).requiredPermissions())
        assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(readings) }
        for (invalid in listOf(0.99, 200.01, Double.NaN, Double.POSITIVE_INFINITY)) {
            assertThrows(IllegalArgumentException::class.java) { DailyTotals(hrvRmssdMs = invalid) }
        }
    }

    @Test
    fun totalEnergyKeepsItsOwnZeroAndGrantAcrossVersionedQueuePersistence() {
        val readings = mapOf(date to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(0.0, 86_400)))
        val queued = HealthQueueState().queueReport(utc, readings) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(queued)).pending)
        assertEquals(queued.pending, pending)
        val health = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(setOf("totalEnergyKcal", "totalEnergyCoverageSeconds"), health.keys().asSequence().toSet())
        assertEquals(0.0, health.getDouble("totalEnergyKcal"), 0.0)
        assertEquals(86_400L, health.getLong("totalEnergyCoverageSeconds"))
        assertEquals(setOf("android.permission.health.READ_TOTAL_CALORIES_BURNED"),
            pending.coverage(utc, requireCompleteCoverage = true).requiredPermissions())
        assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(readings) }
        for (invalid in listOf(-0.1, 100_000.1, Double.NaN, Double.POSITIVE_INFINITY)) {
            assertThrows(IllegalArgumentException::class.java) { RecordedTotalEnergy(invalid, 3600) }
        }
    }

    @Test
    fun malformedCoveragePairsAndOverlongDstCoverageAreRejectedBeforeReplay() {
        val zone = ZoneId.of("Europe/Rome")
        val shortDay = LocalDate.of(2026, 3, 29)
        val valid = mapOf(shortDay to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(0.00001, 82_800)))
        val batch = HealthQueueState().queueReport(zone, valid) { key }.pending!!
        fun health(json: JSONObject) = json.getJSONObject("days").getJSONObject(shortDay.toString()).getJSONObject("health")
        assertEquals(0.00001, health(JSONObject(batch.body)).getDouble("totalEnergyKcal"), 0.0)
        assertEquals(setOf(ReviewedMetric.TOTAL_ENERGY.readPermission), batch.coverage(zone).requiredPermissions())
        assertThrows(IllegalArgumentException::class.java) {
            HealthQueueState().queueReport(zone,
                mapOf(shortDay to DailyTotals(recordedTotalEnergy = RecordedTotalEnergy(1.0, 86_400)))) { key }
        }
        val invalidPairs: List<(JSONObject) -> Unit> = listOf(
            { it.remove("totalEnergyCoverageSeconds") },
            { it.remove("totalEnergyKcal") },
            { it.put("totalEnergyKcal", "0") },
            { it.put("totalEnergyKcal", JSONObject.NULL) },
            { it.put("totalEnergyCoverageSeconds", 0) },
            { it.put("totalEnergyCoverageSeconds", 1.5) },
            { it.put("totalEnergyCoverageSeconds", "5") },
            { it.put("totalEnergyCoverageSeconds", 82_801) },
        )
        for (makeInvalid in invalidPairs) {
            val body = JSONObject(batch.body)
            makeInvalid(health(body))
            assertThrows(IllegalArgumentException::class.java) { body.reportCoverage(zone) }
        }
    }

    @Test
    fun pointMeasurementsReplayTheirValuesAndOnlyThePermissionsTheyUse() {
        val readings = mapOf(date to DailyTotals(bodyFatPct = 0.0, leanMassKg = 57.2, bodyTempC = 36.9, cardioFitness = 48.5))
        val queued = HealthQueueState().queueReport(utc, readings) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(queued)).pending)
        assertEquals(queued.pending, pending)
        val fields = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        val expected = mapOf("bodyFatPct" to 0.0, "leanMassKg" to 57.2, "bodyTempC" to 36.9, "cardioFitness" to 48.5)
        assertEquals(expected.keys, fields.keys().asSequence().toSet())
        for ((metric, value) in expected) assertEquals(value, fields.getDouble(metric), 0.0)
        assertEquals(setOf("android.permission.health.READ_BODY_FAT", "android.permission.health.READ_LEAN_BODY_MASS",
            "android.permission.health.READ_BODY_TEMPERATURE", "android.permission.health.READ_VO2_MAX"),
            pending.coverage(utc).requiredPermissions())
    }

    @Test
    fun vitalsReplayExactValuesAndRequireBloodPressureAsAPair() {
        val readings = mapOf(date to DailyTotals(bloodOxygenPct = 97.625, respiratoryRate = 15.375,
            bloodPressure = DailyBloodPressure(220.5, 184.125)))
        val queued = HealthQueueState().queueReport(utc, readings) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(queued)).pending)
        assertEquals(queued.pending, pending)
        val body = JSONObject(pending.body)
        val fields = body.getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        val expected = mapOf("bloodOxygenPct" to 97.625, "respiratoryRate" to 15.375,
            "systolicMmHg" to 220.5, "diastolicMmHg" to 184.125)
        assertEquals(expected.keys, fields.keys().asSequence().toSet())
        for ((metric, value) in expected) assertEquals(value, fields.getDouble(metric), 0.0)
        val coverage = pending.coverage(utc)
        assertEquals(setOf("android.permission.health.READ_OXYGEN_SATURATION", "android.permission.health.READ_RESPIRATORY_RATE",
            "android.permission.health.READ_BLOOD_PRESSURE"), coverage.requiredPermissions())
        assertEquals(1, coverage.metricDays.getValue(ReviewedMetric.BLOOD_PRESSURE))

        fields.remove("diastolicMmHg")
        assertThrows(IllegalArgumentException::class.java) { pending.copy(body = body.toString()).coverage(utc) }
        assertThrows(IllegalArgumentException::class.java) { DailyBloodPressure(301.0, 184.125) }
    }

    @Test
    fun replayRequiresOnlyPermissionsForPresentMetricsIncludingZero() {
        val stored = HealthQueueState().queueReport(utc, mapOf(date to DailyTotals(activeEnergyKcal = 0.0))) { key }
        val restored = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(stored)).pending)
        assertEquals(setOf("android.permission.health.READ_ACTIVE_CALORIES_BURNED"), restored.coverage(utc).requiredPermissions())

        val weightOnly = coverageOf(mapOf(date to DailyTotals(weightKg = 75.5)))
        assertEquals(setOf("android.permission.health.READ_WEIGHT"), weightOnly.requiredPermissions())

        val old = checkNotNull(HealthQueueState().queueReport(utc, mapOf(date to DailyTotals(steps = 0))) { key }.pending)
        assertEquals(setOf("android.permission.health.READ_STEPS"), old.coverage(utc).requiredPermissions())
    }

    @Test
    fun nutritionHydrationAndGlucoseReplayWithOnlyThePermissionsTheyUse() {
        val hydration = "android.permission.health.READ_HYDRATION"
        val nutrition = "android.permission.health.READ_NUTRITION"
        val glucose = "android.permission.health.READ_BLOOD_GLUCOSE"
        val samples = listOf(
            Triple(DailyTotals(waterMl = 0.0), "waterMl", hydration),
            Triple(DailyTotals(dietaryEnergyKcal = 420.25), "dietaryEnergyKcal", nutrition),
            Triple(DailyTotals(carbohydrateG = 41.5), "carbohydrateG", nutrition),
            Triple(DailyTotals(proteinG = 33.25), "proteinG", nutrition),
            Triple(DailyTotals(fatG = 12.5), "fatG", nutrition),
            Triple(DailyTotals(fiberG = 8.25), "fiberG", nutrition),
            Triple(DailyTotals(sugarG = 5.25), "sugarG", nutrition),
            Triple(DailyTotals(sodiumMg = 299.0), "sodiumMg", nutrition),
            Triple(DailyTotals(caffeineMg = 0.0), "caffeineMg", nutrition),
            Triple(DailyTotals(vitaminDUg = 25.0), "vitaminDUg", nutrition),
            Triple(DailyTotals(vitaminB12Ug = 0.0), "vitaminB12Ug", nutrition),
            Triple(DailyTotals(ironMg = 8.25), "ironMg", nutrition),
            Triple(DailyTotals(calciumMg = 299.0), "calciumMg", nutrition),
            Triple(DailyTotals(potassiumMg = 401.25), "potassiumMg", nutrition),
            Triple(DailyTotals(magnesiumMg = 0.0), "magnesiumMg", nutrition),
            Triple(DailyTotals(zincMg = 8.25), "zincMg", nutrition),
            Triple(DailyTotals(vitaminCMg = 62.1255), "vitaminCMg", nutrition),
            Triple(DailyTotals(bloodGlucoseMgDl = 95.75), "bloodGlucoseMgDl", glucose),
        )
        for ((reading, field, permission) in samples) {
            val days = mapOf(date to reading)
            val queued = HealthQueueState().queueReport(utc, days) { key }
            val restored = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(queued)).pending)
            assertEquals(queued.pending, restored)
            val health = JSONObject(restored.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
            assertEquals(setOf(field), health.keys().asSequence().toSet())
            val coverage = restored.coverage(utc)
            assertEquals(coverageOf(days), coverage)
            assertEquals(setOf(permission), coverage.requiredPermissions())
            assertEquals(setOf(permission, PERMISSION_READ_HEALTH_DATA_HISTORY), coverage.requiredPermissions(requiresHistoryAccess = true))
            assertEquals(listOf(1), coverage.metricDays.values.filter { it > 0 })
        }
    }

    @Test
    fun queuedNutritionPreviewRejectsInvalidOrOutOfRangeValues() {
        val pending = checkNotNull(HealthQueueState().queueReport(utc, mapOf(date to DailyTotals(proteinG = 23.0))) { key }.pending)
        val body = JSONObject(pending.body)
        val health = body.getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        for (invalid in listOf(JSONObject.NULL, "23", false, -0.01, 100_000.01)) {
            health.put("proteinG", invalid)
            assertThrows(IllegalArgumentException::class.java) { pending.copy(body = body.toString()).coverage(utc) }
        }
    }

    @Test
    fun sleepStageGroupsKeepExplicitZerosAndSleepPermissionInTheSavedBatch() {
        val values = mapOf(date to DailyTotals(sleepStages = DailySleepStages(241, 53, 65, 0)))
        val state = HealthQueueState().queueReport(utc, values) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(state)).pending)
        assertEquals(state.pending, pending)
        val body = JSONObject(pending.body)
        val report = body.getJSONObject("days").getJSONObject(date.toString())
        assertFalse(report.has("sleepMinutes"))
        val health = report.getJSONObject("health")
        val expected = mapOf("sleepLightMinutes" to 241, "sleepDeepMinutes" to 53, "sleepRemMinutes" to 65, "sleepAwakeMinutes" to 0)
        assertEquals(expected, health.keys().asSequence().associateWith { health.getInt(it) })
        val coverage = pending.coverage(utc)
        assertEquals(1, coverage.sleepStageDays)
        assertEquals(setOf("android.permission.health.READ_SLEEP"), coverage.requiredPermissions())
        health.remove("sleepDeepMinutes")
        assertThrows(IllegalArgumentException::class.java) { pending.copy(body = body.toString()).coverage(utc) }
        assertThrows(IllegalArgumentException::class.java) { DailySleepStages(1_500, 1, 0, 0) }
        assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(values) }
    }

    @Test
    fun historyAccessSurvivesEncryptionPayloadSerializationAndSequenceRecovery() {
        val olderDate = LocalDate.of(2020, 1, 1)
        val coverage = mapOf(olderDate to DailyTotals(steps = 0))
        val state = HealthQueueState().queueReport(utc, coverage, requiresHistoryAccess = true) { key }
        val pending = checkNotNull(decodeHealthQueueState(encodeHealthQueueState(state)).pending)
        assertEquals(state.pending, pending)
        assertEquals(setOf("sequence", "timezone", "days"), JSONObject(pending.body).keys().asSequence().toSet())
        val metricAccess = setOf("android.permission.health.READ_STEPS")
        val requiredAccess = pending.coverage(utc).requiredPermissions(pending.requiresHistoryAccess)
        assertEquals(metricAccess + "android.permission.health.READ_HEALTH_DATA_HISTORY", requiredAccess)
        assertFalse(metricAccess.containsAll(requiredAccess))

        val resumed = state.copy(conflictExpected = 7L).resumeFirstBatch { "10000000-0000-4000-8000-000000000002" }
        assertEquals(true, resumed.pending?.requiresHistoryAccess)
        val preHistory = HealthQueueState().queueReport(utc, coverage) { key }
        assertEquals(false, decodeHealthQueueState(encodeHealthQueueState(preHistory)).pending?.requiresHistoryAccess)
    }

    @Test
    fun receiptAdvancesOnlyTheMatchingPendingSequence() {
        val queued = HealthQueueState().queueReport(utc, days) { key }
        assertThrows(IllegalStateException::class.java) { queued.confirmReceipt(2) }
        assertThrows(IllegalStateException::class.java) { queued.queueReport(utc, days) }
        assertEquals(key, checkNotNull(queued.pending).key)
        assertEquals(HealthQueueState(nextSequence = 2L), queued.confirmReceipt(1))

        val last = HealthQueueState(nextSequence = MAX_HEALTH_SEQUENCE).queueReport(utc, days) { key }
        val exhausted = last.confirmReceipt(MAX_HEALTH_SEQUENCE)
        assertEquals(MAX_HEALTH_SEQUENCE + 1, exhausted.nextSequence)
        assertThrows(IllegalStateException::class.java) { exhausted.queueReport(utc, days) }
    }

    @Test
    fun persistedQueueRestoresTheExactBodyAndIdempotencyKey() {
        val queued = HealthQueueState().queueReport(utc, days) { key }.copy(conflictExpected = 7L)
        val restored = decodeHealthQueueState(encodeHealthQueueState(queued))
        assertEquals(queued, restored)
        assertEquals(queued.pending?.body, restored.pending?.body)
        assertEquals(key, restored.pending?.key)
        assertThrows(IllegalStateException::class.java) {
            decodeHealthQueueState("""{"nextSequence":1,"pending":{"sequence":9,"key":"$key","body":"{}"}}""")
        }
    }

    @Test
    fun intentionalFirstBatchResumeUsesNewKeyAndExactSameDays() {
        val queued = HealthQueueState().queueReport(utc, days) { key }
        val held = queued.copy(conflictExpected = 7L)
        assertEquals(7L, held.initialResumeSequence)
        assertThrows(IllegalStateException::class.java) { held.resumeFirstBatch { key } }
        val resumed = held.resumeFirstBatch { "10000000-0000-4000-8000-000000000002" }
        assertEquals(7L, resumed.nextSequence)
        assertNull(resumed.conflictExpected)
        val first = checkNotNull(held.pending)
        val replacement = checkNotNull(resumed.pending)
        assertNotEquals(first.key, replacement.key)
        assertEquals(7L, JSONObject(replacement.body).getLong("sequence"))
        assertEquals(first.coverage(utc), replacement.coverage(utc))
        assertEquals(
            JSONObject(first.body).getJSONObject("days").toString(),
            JSONObject(replacement.body).getJSONObject("days").toString(),
        )
        assertNull(queued.copy(conflictExpected = 1L).initialResumeSequence)
        assertNull(queued.copy(conflictExpected = MAX_HEALTH_SEQUENCE + 1).initialResumeSequence)
        assertNull(resumed.copy(conflictExpected = 9L).initialResumeSequence)
    }

    @Test
    fun tokenPrefixCannotFallBackToLegacy() {
        val device = "A".repeat(22)
        assertEquals(device, healthDeviceId("h1_$device.${"B".repeat(43)}"))
        assertNull(healthDeviceId("L".repeat(32)))
        assertThrows(IllegalArgumentException::class.java) { healthDeviceId("h1_wrong.${"B".repeat(43)}") }
    }
}
