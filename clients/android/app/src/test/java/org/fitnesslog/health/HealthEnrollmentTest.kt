package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.URI
import java.net.URL
import java.security.cert.Certificate
import java.time.LocalDate
import javax.net.ssl.HttpsURLConnection

class HealthEnrollmentTest {
    private val origin = URI("https://fitness.example.org:8443")
    private val code = "p1_" + "aZ_0".repeat(8)
    private val device = "d".repeat(22)
    private val bearer = "h1_$device." + "t".repeat(43)

    @Test
    fun sendsTheCodeOnlyToTheReviewedHttpsOriginAndUsesTheServerTimezone() = runBlocking {
        val connection = FixtureConnection(201, receipt())
        val settings = HealthUploader.redeemPairingCode(origin, code) { url ->
            assertEquals("https://fitness.example.org:8443/api/v1/health/enroll", url.toString())
            connection
        }
        assertEquals(origin, settings.settings.origin)
        assertEquals("Europe/Rome", settings.settings.zone.id)
        assertEquals(bearer, settings.token)
        assertFalse(settings.toString().contains(bearer))
        assertEquals("POST", connection.requestMethod)
        assertEquals("Bearer $code", connection.getRequestProperty("Authorization"))
        assertEquals("application/json", connection.getRequestProperty("Accept"))
        assertEquals("health-connect", JSONObject(connection.body.toString("UTF-8")).getString("provider"))
        assertFalse(connection.body.toString("UTF-8").contains(code))
        assertNull(connection.getRequestProperty("Idempotency-Key"))
        assertFalse(connection.instanceFollowRedirects)
        assertFalse(connection.useCaches)
        assertTrue(connection.disconnected)
        assertThrows(IllegalArgumentException::class.java) { healthDeviceId(code) }
        Unit
    }

    @Test
    fun rejectsMalformedCodesAndNonHttpsOriginsBeforeOpeningAConnection() {
        for ((target, input) in listOf(
            origin to "p1_short",
            origin to bearer,
            URI("http://fitness.example.org") to code,
            URI("https://fitness.example.org/path") to code,
        )) {
            assertThrows(IllegalArgumentException::class.java) {
                runBlocking {
                    HealthUploader.redeemPairingCode(target, input) { error("Opened an unapproved connection") }
                }
            }
        }
    }

    @Test
    fun keepsExistingSharedKeysWithThePairingPrefixAndADifferentLength() {
        val sharedKey = "p1_" + "Z".repeat(40)
        assertFalse(isHealthPairingCode(sharedKey))
        assertNull(healthDeviceId(sharedKey))
    }

    @Test
    fun rejectsRedirectsExpiredCodesAndUnverifiedReceiptsWithoutEchoingCredentials() {
        val cases = listOf(
            Triple(307, receipt(), "redirected"),
            Triple(401, "$code $bearer", "expired"),
            Triple(201, receipt(provider = "healthkit"), "invalid pairing result"),
            Triple(201, receipt(id = "e".repeat(22)), "invalid pairing result"),
            Triple(201, receipt(token = code), "invalid pairing result"),
            Triple(201, receipt(zone = "+01:00"), "invalid pairing result"),
            Triple(201, "unexpected text", "invalid pairing result"),
            Triple(201, "x".repeat(4097), "invalid pairing result"),
        )
        for ((status, body, expected) in cases) {
            val connection = FixtureConnection(status, body)
            var requests = 0
            val failure = assertThrows(HealthEnrollmentFailure::class.java) {
                runBlocking {
                    HealthUploader.redeemPairingCode(origin, code) {
                        requests++
                        connection
                    }
                }
            }
            assertEquals(1, requests)
            assertTrue(failure.message.orEmpty().contains(expected))
            assertFalse(failure.message.orEmpty().contains(code))
            assertFalse(failure.message.orEmpty().contains(bearer))
            assertFalse(connection.instanceFollowRedirects)
            assertTrue(connection.disconnected)
        }
    }

    @Test
    fun ambiguousNetworkFailureSuggestsANewCodeWithoutAutomaticReplay() {
        var requests = 0
        val failure = assertThrows(HealthEnrollmentFailure::class.java) {
            runBlocking {
                HealthUploader.redeemPairingCode(origin, code) {
                    requests++
                    throw IOException("Untrusted transport message containing $code")
                }
            }
        }
        assertEquals(1, requests)
        assertTrue(failure.message.orEmpty().contains("create a fresh code"))
        assertFalse(failure.message.orEmpty().contains(code))
    }

    @Test
    fun rejectsSuccessfulResponsesFromNonJsonRoutes() {
        val connection = FixtureConnection(201, receipt(), mimeType = "text/html")
        val failure = assertThrows(HealthEnrollmentFailure::class.java) {
            runBlocking { HealthUploader.redeemPairingCode(origin, code) { connection } }
        }
        assertTrue(failure.message.orEmpty().contains("invalid pairing result"))
        assertTrue(connection.disconnected)
    }

    @Test
    fun optionalReadingsUseAnAuthenticatedNonRedirectingReadOfServerCapabilities() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val connection = FixtureConnection(200,
            """{"sleepStages":true,"micronutrients":true,"hrvRmssd":true,"expandedMicronutrients":true}""")
        val capabilities = HealthUploader.readCapabilities(settings, bearer) { url ->
            assertEquals("https://fitness.example.org:8443/api/v1/health/capabilities", url.toString())
            connection
        }
        assertEquals(HealthCapabilities(sleepStages = true, micronutrients = true, hrvRmssd = true,
            expandedMicronutrients = true), capabilities)
        assertEquals("GET", connection.requestMethod)
        assertEquals("Bearer $bearer", connection.getRequestProperty("Authorization"))
        assertEquals(0, connection.body.size())
        assertFalse(connection.doOutput)
        assertFalse(connection.instanceFollowRedirects)
        assertFalse(connection.useCaches)
        assertTrue(connection.disconnected)
    }

    @Test
    fun unavailableOrUnverifiedCapabilitiesKeepUploadingLegacySummaries() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val cases = listOf(
            FixtureConnection(404, ""),
            FixtureConnection(405, ""),
            FixtureConnection(503, ""),
            FixtureConnection(302, """{"sleepStages":true,"micronutrients":true}"""),
            FixtureConnection(200, """{"sleepStages":"true","micronutrients":"true","hrvRmssd":"true","expandedMicronutrients":"true"}"""),
            FixtureConnection(200, """{"sleepStages":false,"micronutrients":1,"hrvRmssd":1,"expandedMicronutrients":1}"""),
            FixtureConnection(200, "{}"),
            FixtureConnection(200, "unexpected HTML"),
            FixtureConnection(200, """{"sleepStages":true,"micronutrients":true}""", mimeType = "text/html"),
        )
        for (case in cases) {
            assertEquals(HealthCapabilities(), HealthUploader.readCapabilities(settings, bearer) { case })
            assertTrue(case.disconnected)
        }
        assertEquals(HealthCapabilities(), HealthUploader.readCapabilities(settings, bearer) { throw IOException("unavailable") })
        assertEquals(HealthCapabilities(), HealthUploader.readCapabilities(settings, "p1_" + "Z".repeat(40)) {
            error("The shared ingest token must not be sent to a device route.")
        })
    }

    @Test
    fun olderServersKeepSleepStagesAndOnlyExplicitMicronutrientSupportEnablesNewReadings() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        assertEquals(HealthCapabilities(sleepStages = true), HealthUploader.readCapabilities(settings, bearer) {
            FixtureConnection(200, """{"sleepStages":true}""")
        })
        assertEquals(HealthCapabilities(micronutrients = true), HealthUploader.readCapabilities(settings, bearer) {
            FixtureConnection(200, """{"micronutrients":true}""")
        })
        assertEquals(HealthCapabilities(micronutrients = true), HealthUploader.readCapabilities(settings, bearer) {
            FixtureConnection(200, """{"micronutrients":true,"expandedMicronutrients":false}""")
        })
        assertEquals(HealthCapabilities(expandedMicronutrients = true), HealthUploader.readCapabilities(settings, bearer) {
            FixtureConnection(200, """{"expandedMicronutrients":true}""")
        })
    }

    @Test
    fun automaticCapabilityDiscoveryRetriesTransientFailuresAndKeepsOlderServerFallback() {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val ambiguous = listOf(302, 401, 403, 408, 429, 500, 503, 504).map { FixtureConnection(it, "") } + listOf(
            FixtureConnection(401, LEGACY_AGENT_CHALLENGE, challenge = "Bearer"),
            FixtureConnection(200, "unexpected HTML"),
            FixtureConnection(200, "{} trailing text"),
            FixtureConnection(200, "{}", mimeType = "text/html"),
        )
        for (connection in ambiguous) {
            assertThrows(RetryableHealthCapabilitiesFailure::class.java) {
                runBlocking { HealthUploader.readCapabilities(settings, bearer, retryOnTransientError = true) { connection } }
            }
            assertTrue(connection.disconnected)
        }
        assertThrows(RetryableHealthCapabilitiesFailure::class.java) {
            runBlocking {
                HealthUploader.readCapabilities(settings, bearer, retryOnTransientError = true) {
                    throw IOException("temporary network failure")
                }
            }
        }
        val fallback = listOf(FixtureConnection(404, ""), FixtureConnection(405, ""), FixtureConnection(501, ""),
            FixtureConnection(200, "{}"))
        for (connection in fallback) {
            val capabilities = runBlocking {
                HealthUploader.readCapabilities(settings, bearer, retryOnTransientError = true) { connection }
            }
            assertEquals(HealthCapabilities(), capabilities)
            assertTrue(connection.disconnected)
        }
    }

    @Test
    fun historyCapabilityDiscoveryKeepsOlderServerFallbackAndSurfacesTransientFailures() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        for (connection in listOf(
            FixtureConnection(404, ""),
            FixtureConnection(501, ""),
        )) {
            assertEquals(HealthCapabilities(), HealthUploader.readResumableHistoryCapabilities(settings, bearer) { connection })
            assertTrue(connection.disconnected)
        }
        val failure = runCatching {
            HealthUploader.readResumableHistoryCapabilities(settings, bearer) { throw IOException("temporary network failure") }
        }.exceptionOrNull()
        assertTrue(failure is RetryableHealthCapabilitiesFailure)
    }

    @Test
    fun nativeDeviceRejectionIsDistinctFromLegacyOrProxyChallengesOnBothRoutes() {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val batch = checkNotNull(HealthQueueState().queueReport(settings.zone,
            mapOf(LocalDate.of(2026, 11, 24) to DailyTotals(steps = 42))).pending)

        for (retryOnTransientError in listOf(false, true)) {
            val discovery = FixtureConnection(401, NATIVE_DEVICE_CHALLENGE, challenge = "Bearer")
            assertThrows(HealthDeviceKeyRejected::class.java) {
                runBlocking {
                    HealthUploader.readCapabilities(settings, bearer, retryOnTransientError) { url ->
                        assertEquals(origin.resolve("/api/v1/health/capabilities").toString(), url.toString())
                        discovery
                    }
                }
            }
            assertEquals("GET", discovery.requestMethod)
            assertTrue(discovery.disconnected)
        }

        val upload = FixtureConnection(401, NATIVE_DEVICE_CHALLENGE, challenge = "bearer")
        assertThrows(HealthDeviceKeyRejected::class.java) {
            runBlocking {
                HealthUploader.uploadVersioned(settings, bearer, batch) { url ->
                    assertEquals(origin.resolve("/api/v1/health/batches").toString(), url.toString())
                    upload
                }
            }
        }
        assertEquals("POST", upload.requestMethod)
        assertEquals(batch.body, upload.body.toString("UTF-8"))
        assertEquals(batch.key, upload.getRequestProperty("Idempotency-Key"))
        assertTrue(upload.disconnected)

        for ((reply, header, mimeType) in listOf(
            Triple(LEGACY_AGENT_CHALLENGE, "Bearer", "application/json"),
            Triple(NATIVE_DEVICE_CHALLENGE, "Basic", "application/json"),
            Triple(NATIVE_DEVICE_CHALLENGE, null, "application/json"),
            Triple(NATIVE_DEVICE_CHALLENGE, "Bearer", "text/html"),
            Triple(NATIVE_DEVICE_CHALLENGE.dropLast(1) + ",\"other\":true}", "Bearer", "application/json"),
            Triple(" ".repeat(4096) + NATIVE_DEVICE_CHALLENGE, "Bearer", "application/json"),
        )) {
            assertThrows(RetryableHealthCapabilitiesFailure::class.java) {
                runBlocking {
                    HealthUploader.readCapabilities(settings, bearer, retryOnTransientError = true) {
                        FixtureConnection(401, reply, mimeType, header)
                    }
                }
            }
            val legacyUpload = runCatching {
                runBlocking {
                    HealthUploader.uploadVersioned(settings, bearer, batch) {
                        FixtureConnection(401, reply, mimeType, header)
                    }
                }
            }.exceptionOrNull()
            assertTrue(legacyUpload is IOException && legacyUpload !is HealthDeviceKeyRejected)
        }
    }

    @Test
    fun manualTransportHoldsReviewedStepsWhenAccessChangesAndThenRetriesTheExactBatch() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val date = LocalDate.of(2026, 11, 24)
        val state = HealthQueueState().queueReport(settings.zone, mapOf(date to DailyTotals(steps = 3_000)))
        val batch = checkNotNull(state.pending)
        val steps = ReviewedMetric.STEPS.readPermission
        var granted = setOf(steps)
        assertTrue(granted.containsAll(batch.coverage(settings.zone).requiredPermissions()))
        val saved = encodeHealthQueueState(state)

        // The user originally had access. Revoke it after the queue operation and before HTTPS.
        val reopened = decodeHealthQueueState(saved)
        granted = emptySet()
        val held = runCatching {
            HealthUploader.uploadVersioned(settings, bearer, checkNotNull(reopened.pending),
                readPermissions = { granted }) { error("Revoked Steps access reached the HTTPS connection.") }
        }.exceptionOrNull()
        assertTrue(held is HealthReadAccessChanged)
        assertEquals(batch, reopened.pending)
        assertEquals(state.nextSequence, reopened.nextSequence)

        granted = setOf(steps)
        val response = FixtureConnection(200, """{"sequence":1,"lastSync":"2026-11-25T10:00:00Z","daysUpdated":1}""")
        val accepted = HealthUploader.uploadVersioned(settings, bearer, checkNotNull(reopened.pending),
            readPermissions = { granted }) { response }
        assertEquals(batch.body, response.body.toString("UTF-8"))
        assertEquals(batch.key, response.getRequestProperty("Idempotency-Key"))
        val recorded = reopened.recordResult(accepted)
        assertEquals(2L, recorded.nextSequence)
        assertNull(recorded.pending)
    }

    @Test
    fun manualTransportRequiresBothWeightAndHistoryForASavedOldRemoval() = runBlocking {
        val settings = PairingSettings.parse(origin.toString(), "Europe/Rome")
        val date = LocalDate.of(2026, 8, 24)
        val monitor = WeightChangeMonitor("old", settings.zone.id, mapOf(date to "synthetic-record"))
        val queued = HealthQueueState(weightMonitor = monitor).queueReport(settings.zone,
            mapOf(date to DailyTotals(clearWeight = true)), requiresHistoryAccess = true, nextWeightToken = "new")
        val batch = checkNotNull(queued.pending)
        val weight = ReviewedMetric.WEIGHT.readPermission
        val history = PERMISSION_READ_HEALTH_DATA_HISTORY

        for (partial in listOf(setOf(weight), setOf(history))) {
            val failure = runCatching {
                HealthUploader.uploadVersioned(settings, bearer, batch, readPermissions = { partial }) {
                    error("Missing correction permission reached the HTTPS connection.")
                }
            }.exceptionOrNull()
            assertTrue(failure is HealthReadAccessChanged)
            assertEquals(monitor, queued.weightMonitor)
        }

        val response = FixtureConnection(200, """{"sequence":1,"lastSync":"2026-11-25T10:00:00Z","daysUpdated":1}""")
        val accepted = HealthUploader.uploadVersioned(settings, bearer, batch,
            readPermissions = { setOf(weight, history) }) { response }
        assertEquals(batch.body, response.body.toString("UTF-8"))
        assertEquals(batch.key, response.getRequestProperty("Idempotency-Key"))
        val recorded = queued.recordResult(accepted)
        assertEquals(WeightChangeMonitor("new", settings.zone.id), recorded.weightMonitor)
        assertNull(recorded.pending)
    }

    private fun receipt(
        provider: String = "health-connect",
        id: String = device,
        token: String = bearer,
        zone: String = "Europe/Rome",
    ) = JSONObject()
        .put("provider", provider)
        .put("deviceId", id)
        .put("token", token)
        .put("timezone", zone)
        .toString()
}

internal const val LEGACY_AGENT_CHALLENGE = """{"error":"A valid Fitness Log agent token is required."}"""
internal const val NATIVE_DEVICE_CHALLENGE = """{"error":"Health sync needs a valid device bearer."}"""

internal class FixtureConnection(
    private val status: Int,
    private val reply: String,
    private val mimeType: String = "application/json; charset=utf-8",
    private val challenge: String? = null,
) : HttpsURLConnection(URI("https://fitness.example.org:8443").toURL()) {
    val body = ByteArrayOutputStream()
    var disconnected = false
        private set

    override fun getResponseCode() = status
    override fun getContentType() = mimeType
    override fun getHeaderField(name: String?): String? =
        if (name.equals("WWW-Authenticate", ignoreCase = true)) challenge else super.getHeaderField(name)
    override fun getOutputStream() = body
    override fun getInputStream() = reply.byteInputStream()
    override fun getErrorStream() = reply.byteInputStream()
    override fun disconnect() { disconnected = true }
    override fun usingProxy() = false
    override fun connect() = Unit
    override fun getCipherSuite() = "fixture"
    override fun getLocalCertificates(): Array<Certificate>? = null
    override fun getServerCertificates(): Array<Certificate> = emptyArray()
}
