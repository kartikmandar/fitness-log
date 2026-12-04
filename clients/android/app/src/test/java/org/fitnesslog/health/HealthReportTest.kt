package org.fitnesslog.health

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset

class HealthReportTest {
    @Test
    fun reportingWindowsUseCompletedLocalDatesAndSurviveDst() {
        val zone = ZoneId.of("Europe/Rome")
        val spring = completedReportingDays(
            zone, Clock.fixed(Instant.parse("2026-03-30T00:30:00Z"), ZoneOffset.UTC),
        )
        val fall = completedReportingDays(
            zone, Clock.fixed(Instant.parse("2026-10-26T00:30:00Z"), ZoneOffset.UTC),
        )
        assertEquals(7, spring.size)
        assertEquals(LocalDate.parse("2026-03-29"), spring.last().date)
        assertEquals(23, Duration.between(spring.last().dayStart, spring.last().dayEnd).toHours())
        assertEquals(23, Duration.between(spring.last().sleepStart, spring.last().sleepEnd).toHours())
        assertEquals(25, Duration.between(fall.last().dayStart, fall.last().dayEnd).toHours())
        assertEquals(25, Duration.between(fall.last().sleepStart, fall.last().sleepEnd).toHours())
        assertTrue(spring.zipWithNext().all { (first, next) -> first.sleepEnd == next.sleepStart })
    }

    @Test
    fun historicalRangesReachOlderYearsKeepTheBatchLimitAndSkipMissingLocalDates() {
        val today = LocalDate.parse("2026-11-29")
        val zone = ZoneId.of("Pacific/Apia")
        val range = ReportingDateRange.parse("2011-12-29", "2011-12-31", today)
        assertEquals(listOf("2011-12-29", "2011-12-31"), range.days(zone).map { it.date.toString() })

        val oldest = ReportingDateRange.parse("1901-01-01", "1901-03-31", today)
        assertEquals(MAX_HEALTH_BATCH_DAYS, oldest.days(ZoneOffset.UTC).size)
        for ((first, last) in listOf(
            "1901-01-01" to "1901-04-01",
            "1900-12-31" to "1901-01-01",
            "2026-11-28" to "2026-11-29",
            "2026-11-28" to "2026-11-27",
            "2026-02-29" to "2026-03-02",
        )) {
            assertThrows(IllegalArgumentException::class.java) { ReportingDateRange.parse(first, last, today) }
        }
    }

    @Test
    fun historyImportDatesCanCoverYearsWithoutExpandingTheWireBatch() {
        val today = LocalDate.parse("2026-11-29")
        val year = HistoryDateRange.parse(" 2024-01-01 ", "2024-12-31", today)
        assertEquals(LocalDate.parse("2024-01-01"), year.first)
        assertEquals(LocalDate.parse("2024-12-31"), year.last)
        assertEquals(366L, year.dayCount)
        assertThrows(IllegalArgumentException::class.java) {
            ReportingDateRange.parse("2024-01-01", "2024-12-31", today)
        }
        assertThrows(IllegalArgumentException::class.java) {
            HistoryDateRange.parse("2024-01-01", today.toString(), today)
        }
    }

    @Test
    fun canonicalPairingRejectsInsecureOrAmbiguousOrigins() {
        val settings = PairingSettings.parse("HTTPS://FITNESS.EXAMPLE.ORG:443/", "UTC")
        assertEquals("https://fitness.example.org", settings.origin.toString())
        assertEquals("UTC", settings.zone.id)
        for (invalid in listOf(
            "http://fitness.example.org", "https://owner@fitness.example.org",
            "https://fitness.example.org/prefix", "https://fitness.example.org?token=test",
            "https://fitness.example.org/#test", "https://fitness.example.org:0",
        )) {
            assertThrows(IllegalArgumentException::class.java) { PairingSettings.parse(invalid, "UTC") }
        }
        assertThrows(IllegalArgumentException::class.java) {
            PairingSettings.parse("https://fitness.example.org", "+01:00")
        }
    }

    @Test
    fun payloadKeepsMeasuredZeroAndOmitsUnknownMetrics() {
        val first = LocalDate.parse("2026-11-29")
        val second = first.plusDays(1)
        assertFalse(DailyTotals().hasData)
        val body = JSONObject(
            HealthUploader.encodeDays(mapOf(
                first to DailyTotals(steps = 0),
                second to DailyTotals(sleepMinutes = 432, exerciseMinutes = 18.5, activeEnergyKcal = 0.0),
                second.plusDays(1) to DailyTotals(weightKg = 76.25),
            )),
        ).getJSONObject("days")
        val firstDay = body.getJSONObject(first.toString())
        assertEquals(0, firstDay.getInt("steps"))
        assertFalse(firstDay.has("sleepMinutes"))
        assertFalse(firstDay.has("health"))
        val secondDay = body.getJSONObject(second.toString())
        assertFalse(secondDay.has("steps"))
        assertEquals(432, secondDay.getInt("sleepMinutes"))
        val activity = secondDay.getJSONObject("health")
        assertEquals(18.5, activity.getDouble("exerciseMinutes"), 0.0001)
        assertEquals(0.0, activity.getDouble("activeEnergyKcal"), 0.0)
        assertFalse(activity.has("weightKg"))
        val weightOnly = body.getJSONObject(second.plusDays(1).toString())
        assertEquals(setOf("health"), weightOnly.keys().asSequence().toSet())
        assertEquals(76.25, weightOnly.getJSONObject("health").getDouble("weightKg"), 0.0001)
    }

    @Test
    fun hydrationNutritionAndGlucoseUseSparseCanonicalFields() {
        val date = LocalDate.parse("2026-11-29")
        val readings = DailyTotals(
            waterMl = 0.0, dietaryEnergyKcal = 645.5, carbohydrateG = 80.125,
            proteinG = 32.25, fatG = 16.625, fiberG = 0.0, sugarG = 12.25,
            sodiumMg = 521.875, caffeineMg = 45.25, bloodGlucoseMgDl = 98.75,
        )
        val days = mapOf(date to readings, date.plusDays(1) to DailyTotals(proteinG = 0.0))
        val body = JSONObject(HealthUploader.encodeDays(days)).getJSONObject("days")
        val expected = mapOf("waterMl" to 0.0, "dietaryEnergyKcal" to 645.5, "carbohydrateG" to 80.125,
            "proteinG" to 32.25, "fatG" to 16.625, "fiberG" to 0.0, "sugarG" to 12.25,
            "sodiumMg" to 521.875, "caffeineMg" to 45.25, "bloodGlucoseMgDl" to 98.75)
        val all = body.getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(expected, all.keys().asSequence().associateWith { all.getDouble(it) })
        val sparse = body.getJSONObject(date.plusDays(1).toString()).getJSONObject("health")
        assertEquals(mapOf("proteinG" to 0.0), sparse.keys().asSequence().associateWith { sparse.getDouble(it) })
    }

    @Test
    fun nutritionAndGlucoseUploadsRespectWireBounds() {
        val date = LocalDate.parse("2026-11-29")
        val atLimit = DailyTotals(waterMl = 1_000_000.0, dietaryEnergyKcal = 100_000.0,
            sodiumMg = 1_000_000.0, bloodGlucoseMgDl = 10_000.0)
        val encoded = JSONObject(HealthUploader.encodeDays(mapOf(date to atLimit)))
        assertEquals(10_000.0,
            encoded.getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health").getDouble("bloodGlucoseMgDl"), 0.0)
        for (invalid in listOf(DailyTotals(waterMl = 1_000_000.01), DailyTotals(proteinG = 100_000.01),
            DailyTotals(sodiumMg = 1_000_000.01), DailyTotals(bloodGlucoseMgDl = 10_000.01),
            DailyTotals(fiberG = -0.01), DailyTotals(caffeineMg = Double.POSITIVE_INFINITY),
            DailyTotals(fatG = Double.NaN))) {
            assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(mapOf(date to invalid)) }
        }
    }

    @Test
    fun micronutrientsUseSparseVersionedFieldsWithUnitSpecificBounds() {
        val date = LocalDate.parse("2026-11-29")
        val utc = ZoneId.of("UTC")
        val totals = DailyTotals(vitaminDUg = 100_000_000.0, vitaminB12Ug = 0.0, ironMg = 100_000.0, calciumMg = 299.0)
        val encoded = JSONObject(HealthUploader.encodeBatch(utc, 1, mapOf(date to totals,
            date.plusDays(1) to DailyTotals(calciumMg = 0.0))))
        val days = encoded.getJSONObject("days")
        val health = days.getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(mapOf("vitaminDUg" to 100_000_000.0, "vitaminB12Ug" to 0.0, "ironMg" to 100_000.0, "calciumMg" to 299.0),
            health.keys().asSequence().associateWith { health.getDouble(it) })
        val sparse = days.getJSONObject(date.plusDays(1).toString()).getJSONObject("health")
        assertEquals(mapOf("calciumMg" to 0.0), sparse.keys().asSequence().associateWith { sparse.getDouble(it) })
        assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(mapOf(date to totals)) }
        for (invalid in listOf(DailyTotals(vitaminDUg = 100_000_000.01), DailyTotals(vitaminB12Ug = -0.01),
            DailyTotals(ironMg = Double.POSITIVE_INFINITY), DailyTotals(calciumMg = 100_000.01))) {
            assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeBatch(utc, 1, mapOf(date to invalid)) }
        }
    }

    @Test
    fun expandedMicronutrientsUseSparseVersionedFieldsAndTheMilligramBounds() {
        val date = LocalDate.parse("2026-11-29")
        val utc = ZoneId.of("UTC")
        val totals = DailyTotals(potassiumMg = 100_000.0, magnesiumMg = 0.0, zincMg = 7.5, vitaminCMg = 62.1255)
        val encoded = JSONObject(HealthUploader.encodeBatch(utc, 1, mapOf(date to totals,
            date.plusDays(1) to DailyTotals(zincMg = 0.0))))
        val days = encoded.getJSONObject("days")
        val health = days.getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(mapOf("potassiumMg" to 100_000.0, "magnesiumMg" to 0.0, "zincMg" to 7.5, "vitaminCMg" to 62.1255),
            health.keys().asSequence().associateWith { health.getDouble(it) })
        val sparse = days.getJSONObject(date.plusDays(1).toString()).getJSONObject("health")
        assertEquals(mapOf("zincMg" to 0.0), sparse.keys().asSequence().associateWith { sparse.getDouble(it) })
        assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeDays(mapOf(date to totals)) }
        for (invalid in listOf(DailyTotals(potassiumMg = 100_000.01), DailyTotals(magnesiumMg = -0.01),
            DailyTotals(zincMg = Double.POSITIVE_INFINITY), DailyTotals(vitaminCMg = Double.NaN))) {
            assertThrows(IllegalArgumentException::class.java) { HealthUploader.encodeBatch(utc, 1, mapOf(date to invalid)) }
        }
    }
}
