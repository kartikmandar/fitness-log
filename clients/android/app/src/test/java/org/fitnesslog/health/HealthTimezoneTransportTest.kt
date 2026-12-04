package org.fitnesslog.health

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.time.LocalDate
import java.time.ZoneId

class HealthTimezoneTransportTest {
    private val settings = PairingSettings.parse("https://fitness.example.org:8443", "Europe/Rome")
    private val bearer = "h1_${"d".repeat(22)}.${"t".repeat(43)}"
    private val day = LocalDate.of(2026, 11, 24)

    @Test
    fun exposesTheAuthenticatedReportingTimezoneWhileAllowingAnOlderServer() = runBlocking {
        val connection = FixtureConnection(200, """{"sleepStages":true,"reportingTimezone":"UTC"}""")
        val supported = HealthUploader.readCapabilities(settings, bearer) { url ->
            assertEquals("https://fitness.example.org:8443/api/v1/health/capabilities", url.toString())
            connection
        }
        assertEquals(ZoneId.of("UTC"), supported.reportingTimezone)
        assertTrue(supported.sleepStages)
        assertEquals("Bearer $bearer", connection.getRequestProperty("Authorization"))
        assertTrue(connection.disconnected)
        val older = HealthUploader.readResumableHistoryCapabilities(settings, bearer) {
            FixtureConnection(200, """{"sleepStages":true}""")
        }
        assertNull(older.reportingTimezone)
        assertTrue(older.sleepStages)
    }

    @Test
    fun rejectsAnAdvertisedTimezoneWithAnInvalidTypeOrValueInEitherCapabilitiesPath() {
        for (timezone in listOf(JSONObject.NULL, 1, "+01:00", "Definitely/Unknown", " UTC ")) {
            for (retryOnTransientError in listOf(true, false)) {
                assertThrows(HealthReportingTimezoneUnavailable::class.java) {
                    runBlocking {
                        HealthUploader.readCapabilities(settings, bearer, retryOnTransientError) {
                            FixtureConnection(200, JSONObject().put("reportingTimezone", timezone).toString())
                        }
                    }
                }
            }
        }
    }

    @Test
    fun receivesAnExactRejectionWithoutModifyingTheSentBytesOrSequence() {
        val queue = HealthQueueState(nextSequence = 12L).queueReport(settings.zone, mapOf(day to DailyTotals(steps = 2400)))
        val pending = checkNotNull(queue.pending)
        val restored = decodeHealthQueueState(encodeHealthQueueState(queue))
        val connection = FixtureConnection(400, mismatch(sequence = 12).toString())
        val failure = assertThrows(HealthReportingTimezoneChanged::class.java) {
            runBlocking {
                HealthUploader.uploadVersioned(settings, bearer, checkNotNull(restored.pending)) { connection }
            }
        }
        assertEquals(ZoneId.of("UTC"), failure.reportingTimezone)
        assertEquals(12L, failure.expectedSequence)
        assertEquals(pending.body, connection.body.toString("UTF-8"))
        assertEquals(pending.key, connection.getRequestProperty("Idempotency-Key"))
        assertEquals(pending, restored.pending)
        assertTrue(connection.disconnected)
    }

    @Test
    fun ambiguousFailuresCannotAuthorizeClearingAPendingRequest() {
        val pending = checkNotNull(HealthQueueState().queueReport(settings.zone, mapOf(day to DailyTotals(steps = 2400))).pending)
        val genuine = mismatch().toString()
        val cases = listOf(
            FixtureConnection(400, """{"error":"Fitness Log could not validate the request."}"""),
            FixtureConnection(400, mismatch(sequence = 2).toString()),
            FixtureConnection(400, mismatch(sequence = "1").toString()),
            FixtureConnection(400, genuine.replace("\"expectedSequence\":1", "\"expectedSequence\":1.0")),
            FixtureConnection(400, mismatch(zone = "Europe/Rome").toString()),
            FixtureConnection(400, mismatch(zone = "+01:00").toString()),
            FixtureConnection(400, mismatch(zone = " UTC ").toString()),
            FixtureConnection(400, mismatch().put("error", "   ").toString()),
            FixtureConnection(400, mismatch().put("extra", true).toString()),
            FixtureConnection(400, genuine.replace("\"expectedSequence\":1", "\"expectedSequence\":01")),
            FixtureConnection(400, genuine.replace("\"code\":", "code:")),
            FixtureConnection(400, genuine.dropLast(1) + ",\"expectedSequence\":1}"),
            FixtureConnection(400, "$genuine trailing text"),
            FixtureConnection(400, genuine.takeLast(28)),
            FixtureConnection(400, genuine, "text/html"),
            FixtureConnection(401, genuine),
            FixtureConnection(503, genuine),
        )
        for (connection in cases) {
            val failure = assertThrows(IOException::class.java) {
                runBlocking { HealthUploader.uploadVersioned(settings, bearer, pending) { connection } }
            }
            assertTrue(failure !is HealthReportingTimezoneChanged)
            assertEquals(pending.body, connection.body.toString("UTF-8"))
        }
    }

    @Test
    fun aHistoricalReceiptOrSequenceConflictStillUsesTheExistingResultPath() = runBlocking {
        val queue = HealthQueueState().queueReport(settings.zone, mapOf(day to DailyTotals(steps = 2400)))
        val pending = checkNotNull(queue.pending)
        val historical = FixtureConnection(200, """{"sequence":1,"lastSync":"2026-11-25T10:00:00Z","daysUpdated":1}""")
        val accepted = HealthUploader.uploadVersioned(settings, bearer, pending) { historical }
        val recorded = queue.recordResult(accepted)
        assertNull(recorded.pending)
        assertEquals(2L, recorded.nextSequence)
        assertEquals(pending.body, historical.body.toString("UTF-8"))
        assertEquals(pending.key, historical.getRequestProperty("Idempotency-Key"))

        val conflict = HealthUploader.uploadVersioned(settings, bearer, pending) {
            FixtureConnection(409, mismatch(sequence = 3).toString())
        }
        assertEquals(HealthBatchResult.Conflict(3), conflict)
        assertNotNull(queue.pending)
    }

    private fun mismatch(zone: String = "UTC", sequence: Any = 1) = JSONObject()
        .put("error", "The health reporting timezone changed.")
        .put("code", "health_reporting_timezone_changed")
        .put("reportingTimezone", zone)
        .put("expectedSequence", sequence)
}
