package org.fitnesslog.health

import android.annotation.SuppressLint
import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject
import org.json.JSONTokener
import java.io.IOException
import java.io.InputStream
import java.net.URI
import java.net.URISyntaxException
import java.net.URL
import java.security.KeyStore
import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import javax.net.ssl.HttpsURLConnection

@ConsistentCopyVisibility
data class PairingSettings private constructor(val origin: URI, val zone: ZoneId) {
    companion object {
        fun parse(origin: String, zone: String): PairingSettings {
            val canonicalOrigin = parseOrigin(origin)
            val zoneId = zone.trim()
            require(zoneId == "UTC" || zoneId in ZoneId.getAvailableZoneIds()) {
                "Enter a reporting timezone such as Europe/Rome or UTC."
            }
            return PairingSettings(canonicalOrigin, ZoneId.of(zoneId))
        }

        internal fun parseOrigin(origin: String): URI {
            val parsed = try {
                URI(origin.trim())
            } catch (_: URISyntaxException) {
                throw IllegalArgumentException(ORIGIN_ERROR)
            }
            val host = parsed.host
            require(
                parsed.scheme.equals("https", ignoreCase = true) && host != null &&
                    parsed.rawUserInfo == null && parsed.rawQuery == null && parsed.rawFragment == null &&
                    (parsed.rawPath == "" || parsed.rawPath == "/") &&
                    (parsed.port in 1..65535 || (parsed.port == -1 && parsed.rawAuthority == host)),
            ) { ORIGIN_ERROR }
            val port = if (parsed.port == 443) -1 else parsed.port
            return URI("https", null, host.lowercase(), port, null, null, null)
        }

        private const val ORIGIN_ERROR = "Enter an HTTPS server origin such as https://fitness.example."
    }
}

private val syncTokenPattern = Regex("[A-Za-z0-9._~-]{32,1024}")
private val healthDeviceTokenPattern = Regex("h1_([A-Za-z0-9_-]{22})\\.[A-Za-z0-9_-]{43}")
private val batchKeyPattern = Regex("[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}")
private val pairingCodePattern = Regex("p1_[A-Za-z0-9_-]{32}")
// Android's JSONObject accepts some non-JSON forms and can overwrite duplicate fields.
// Require the four scalar members of a rejection proof before trusting its decoded fields.
private const val jsonSpace = """[ \t\r\n]*"""
private const val jsonQuoted = """"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+""""
private const val timezoneRejectionMember = "$jsonQuoted$jsonSpace:$jsonSpace(?:$jsonQuoted|[1-9][0-9]*)"
private val timezoneRejectionJson = Regex(
    "$jsonSpace\\{$jsonSpace$timezoneRejectionMember($jsonSpace,$jsonSpace$timezoneRejectionMember){3}$jsonSpace\\}$jsonSpace",
)

internal const val MAX_MICRONUTRIENT_UG = 100_000_000.0
internal const val MAX_MICRONUTRIENT_MG = 100_000.0

// Match the wire limits enforced by app/shared_server.py for these optional measurements.
private val dietaryAndGlucoseLimits = mapOf(
    "waterMl" to 1_000_000.0,
    "dietaryEnergyKcal" to 100_000.0,
    "carbohydrateG" to 100_000.0,
    "proteinG" to 100_000.0,
    "fatG" to 100_000.0,
    "fiberG" to 100_000.0,
    "sugarG" to 100_000.0,
    "sodiumMg" to 1_000_000.0,
    "caffeineMg" to 100_000.0,
    "bloodGlucoseMgDl" to 10_000.0,
    "vitaminDUg" to MAX_MICRONUTRIENT_UG,
    "vitaminB12Ug" to MAX_MICRONUTRIENT_UG,
    "ironMg" to MAX_MICRONUTRIENT_MG,
    "calciumMg" to MAX_MICRONUTRIENT_MG,
    "potassiumMg" to MAX_MICRONUTRIENT_MG,
    "magnesiumMg" to MAX_MICRONUTRIENT_MG,
    "zincMg" to MAX_MICRONUTRIENT_MG,
    "vitaminCMg" to MAX_MICRONUTRIENT_MG,
)

internal fun boundedHealthReading(field: String, value: Double): Double {
    require(value in 0.0..dietaryAndGlucoseLimits.getValue(field)) { "Invalid Health Connect reading for $field." }
    return value
}

internal fun isHealthPairingCode(value: String): Boolean = pairingCodePattern.matches(value)

internal fun healthDeviceId(token: String): String? {
    require(!isHealthPairingCode(token)) { "Use this code to pair the phone first." }
    if (token.startsWith("h1_")) {
        return requireNotNull(healthDeviceTokenPattern.matchEntire(token)) {
            "Enter a valid Fitness Log device key."
        }.groupValues[1]
    }
    require(syncTokenPattern.matches(token)) { "Enter a valid Fitness Log sync token." }
    return null
}

internal class HealthEnrollmentReceipt(val settings: PairingSettings, val token: String)
internal class HealthEnrollmentFailure(message: String) : IOException(message)

internal fun reportingTimezoneConnection(settings: PairingSettings, generation: String, token: String): String {
    val digest = MessageDigest.getInstance("SHA-256")
    digest.update("${settings.origin}\n${settings.zone.id}\n$generation\n".toByteArray(Charsets.UTF_8))
    val bytes = token.toByteArray(Charsets.US_ASCII)
    try {
        return digest.digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
    } finally {
        bytes.fill(0)
    }
}

internal sealed interface HealthBatchResult {
    data class Accepted(val sequence: Long, val daysUpdated: Int) : HealthBatchResult
    data class Conflict(val expectedSequence: Long) : HealthBatchResult
}

class PairingRepository(context: Context) {
    private val application = context.applicationContext
    private val preferences = application.getSharedPreferences(
        "fitness_log_health_pairing",
        Context.MODE_PRIVATE,
    )

    private fun configuredSettings(): PairingSettings? {
        val origin = preferences.getString("origin", null) ?: return null
        val zone = preferences.getString("zone", null) ?: return null
        return PairingSettings.parse(origin, zone)
    }

    fun read(): PairingSettings? = configuredSettings()?.let { settings ->
        effectiveSettings(settings, storedToken(settings))
    }

    private fun timezoneConnection(configured: PairingSettings, token: String): String =
        reportingTimezoneConnection(configured, preferences.getString("configurationGeneration", "").orEmpty(), token)

    private fun effectiveSettings(configured: PairingSettings, token: String): PairingSettings {
        val device = healthDeviceId(token) ?: return configured
        val identity = HealthQueueIdentity(configured.origin.toASCIIString(), device)
        // The effective zone is part of the same encrypted record that settles the old outbox.
        // An ordinary pairing save supersedes its binding through the configuration generation.
        val override = HealthQueueRepository(application).read(identity).reportingTimezone
            ?.takeIf { it.connection == timezoneConnection(configured, token) } ?: return configured
        return PairingSettings.parse(configured.origin.toASCIIString(), override.zoneId)
    }

    internal fun confirmedTimezoneConnection(settings: PairingSettings, token: String): String {
        val configured = checkNotNull(configuredSettings()) { "The saved pairing changed." }
        val currentToken = storedToken(configured)
        check(token == currentToken && settings == effectiveSettings(configured, currentToken)) { "The saved pairing changed." }
        return timezoneConnection(configured, currentToken)
    }

    fun save(settings: PairingSettings, token: String) {
        val validated = PairingSettings.parse(settings.origin.toASCIIString(), settings.zone.id)
        val trimmed = token.trim()
        val editor = preferences.edit()
            .putString("origin", validated.origin.toASCIIString())
            .putString("zone", validated.zone.id)
            .putString("configurationGeneration", UUID.randomUUID().toString())
        if (trimmed.isEmpty()) {
            require(read()?.origin == validated.origin) {
                "Enter a sync token when pairing with a server."
            }
            require(preferences.contains("ciphertext") && preferences.contains("iv")) {
                "Enter a sync token to complete pairing."
            }
            if (read() != validated) editor.remove(SLEEP_STAGE_SCOPE)
        } else {
            val deviceId = healthDeviceId(trimmed)
            val identity = deviceId?.let { HealthQueueIdentity(validated.origin.toASCIIString(), it) }
            if (identity == null || preferences.getString(SLEEP_STAGE_SCOPE, null) != automaticScope(validated, identity)) {
                editor.remove(SLEEP_STAGE_SCOPE)
            }
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.ENCRYPT_MODE, encryptionKey())
            cipher.updateAAD(validated.origin.toASCIIString().toByteArray(Charsets.UTF_8))
            val plaintext = trimmed.toByteArray(Charsets.US_ASCII)
            val ciphertext = try {
                cipher.doFinal(plaintext)
            } finally {
                plaintext.fill(0)
            }
            editor.putString("ciphertext", Base64.encodeToString(ciphertext, Base64.NO_WRAP))
                .putString("iv", Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
        }
        check(editor.commit()) { "Could not save pairing on this device." }
    }

    internal fun sharesSleepStages(settings: PairingSettings, identity: HealthQueueIdentity): Boolean =
        read() == settings && preferences.getString(SLEEP_STAGE_SCOPE, null) == automaticScope(settings, identity)

    // Keep the commit result so the UI can report a failed consent write.
    @SuppressLint("UseKtx")
    internal fun setShareSleepStages(settings: PairingSettings, identity: HealthQueueIdentity, enabled: Boolean) {
        require(identity.origin == settings.origin.toASCIIString() && healthDeviceId(token(settings)) == identity.deviceId) {
            "The saved pairing changed. Open the paired server before sharing sleep stages."
        }
        val editor = preferences.edit()
        if (enabled) editor.putString(SLEEP_STAGE_SCOPE, automaticScope(settings, identity))
        else editor.remove(SLEEP_STAGE_SCOPE)
        check(editor.commit()) { "Could not save your sleep stage choice." }
    }

    fun token(settings: PairingSettings): String {
        val configured = requireNotNull(configuredSettings()) { "Pairing changed. Review the daily totals again before uploading." }
        val token = storedToken(configured)
        require(effectiveSettings(configured, token) == settings) { "Pairing changed. Review the daily totals again before uploading." }
        return token
    }

    private fun storedToken(settings: PairingSettings): String {
        val encrypted = preferences.getString("ciphertext", null)
            ?: throw IllegalStateException("Enter a sync token to complete pairing.")
        val iv = preferences.getString("iv", null)
            ?: throw IllegalStateException("Enter a sync token to complete pairing.")
        val key = keystore().getKey(KEY_ALIAS, null) as? SecretKey
            ?: throw IllegalStateException("Pair the server again to restore the sync token.")
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        val ivBytes = Base64.decode(iv, Base64.NO_WRAP)
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, ivBytes))
        cipher.updateAAD(settings.origin.toASCIIString().toByteArray(Charsets.UTF_8))
        val plaintext = cipher.doFinal(Base64.decode(encrypted, Base64.NO_WRAP))
        return try {
            plaintext.toString(Charsets.US_ASCII).also {
                try {
                    healthDeviceId(it)
                } catch (_: IllegalArgumentException) {
                    throw IllegalStateException("Pair the server again to restore the sync token.")
                }
            }
        } finally {
            plaintext.fill(0)
        }
    }

    fun clear() {
        check(preferences.edit().clear().commit()) { "Could not clear pairing on this device." }
        keystore().deleteEntry(KEY_ALIAS)
    }

    private fun encryptionKey(): SecretKey {
        val existing = keystore().getKey(KEY_ALIAS, null)
        if (existing is SecretKey) return existing
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).run {
            init(
                KeyGenParameterSpec.Builder(
                    KEY_ALIAS,
                    KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
                )
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build(),
            )
            generateKey()
        }
    }

    private fun keystore(): KeyStore = KeyStore.getInstance(KEYSTORE).apply { load(null) }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val KEY_ALIAS = "org.fitnesslog.health.sync-token.v1"
        const val SLEEP_STAGE_SCOPE = "sleepStageScope"
    }
}

internal data class HealthCapabilities(
    val sleepStages: Boolean = false,
    val micronutrients: Boolean = false,
    val hrvRmssd: Boolean = false,
    val recordedTotalEnergy: Boolean = false,
    val expandedMicronutrients: Boolean = false,
    val reportingTimezone: ZoneId? = null,
) {
    fun supportedMeasurements(measurements: Set<String>): Set<String> = measurements.filterTo(mutableSetOf()) {
        when (it) {
            ReviewedMetric.HRV_RMSSD.readPermission -> hrvRmssd
            ReviewedMetric.TOTAL_ENERGY.readPermission -> recordedTotalEnergy
            else -> true
        }
    }
}

internal class RetryableHealthCapabilitiesFailure : IOException()

internal class HealthReportingTimezoneUnavailable :
    IOException("Fitness Log returned an invalid reporting timezone. Check the paired server before syncing.")

internal class HealthReportingTimezoneChanged(val reportingTimezone: ZoneId, val expectedSequence: Long) :
    IOException("Fitness Log changed the reporting timezone. Review the change before syncing.")

internal class HealthDeviceKeyRejected :
    IOException("Fitness Log rejected the device key. Enter the current key for this device under Server.")

internal class HealthReadAccessChanged : IOException()

object HealthUploader {
    private const val CONNECT_TIMEOUT_MS = 8_000
    private const val READ_TIMEOUT_MS = 12_000
    private const val MAX_RESPONSE_BYTES = 4_096
    private const val ENROLLMENT_PROVIDER = "health-connect"

    suspend fun upload(settings: PairingSettings, token: String, days: Map<LocalDate, DailyTotals>): Int =
        withContext(Dispatchers.IO) {
            require(healthDeviceId(token) == null) { "Use the device batch endpoint for this key." }
            val dayTotals = days.mapValues { (_, totals) -> totals.copy(
                sleepStages = null, vitaminDUg = null, vitaminB12Ug = null, ironMg = null, calciumMg = null,
                hrvRmssdMs = null, recordedTotalEnergy = null,
                potassiumMg = null, magnesiumMg = null, zincMg = null, vitaminCMg = null,
            ) }.filterValues { it.hasData }
            post(settings, "/api/health-sync", token, encodeDays(dayTotals)) { response, _ ->
                updatedDays(response, dayTotals.size)
            }
        }

    internal suspend fun uploadVersioned(
        settings: PairingSettings,
        token: String,
        batch: PendingHealthBatch,
        readPermissions: (suspend () -> Set<String>)? = null,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
    ): HealthBatchResult = withContext(Dispatchers.IO) {
        require(healthDeviceId(token) != null) { "Enter a device key for versioned Health sync." }
        require(batch.sequence in 1..MAX_HEALTH_SEQUENCE && batchKeyPattern.matches(batch.key)) {
            "The saved Health batch is invalid."
        }
        val saved = parseResponse(batch.body)
        val count = saved.optJSONObject("days")?.length() ?: 0
        require(saved.wholeNumber("sequence") == batch.sequence && saved.opt("timezone") == settings.zone.id &&
            count in 1..MAX_HEALTH_BATCH_DAYS) { "The saved Health batch does not match the paired reporting settings." }
        if (readPermissions != null) {
            // Check the exact saved report after the dispatcher handoff and before opening HTTPS.
            val required = saved.reportCoverage(settings.zone).requiredPermissions(batch.requiresHistoryAccess)
            if (!readPermissions().containsAll(required)) throw HealthReadAccessChanged()
            currentCoroutineContext().ensureActive()
        }
        post(settings, "/api/v1/health/batches", token, batch.body, batch.key, openConnection,
            versionedSequence = batch.sequence) { response, conflict ->
            if (conflict) {
                val expected = response.wholeNumber("expectedSequence")
                    ?.takeIf { it in 1..(MAX_HEALTH_SEQUENCE + 1) }
                    ?: throw invalidResponse()
                HealthBatchResult.Conflict(expected)
            } else {
                val accepted = response.wholeNumber("sequence")?.takeIf { it == batch.sequence }
                    ?: throw invalidResponse()
                val lastSync = response.opt("lastSync") as? String ?: throw invalidResponse()
                if (runCatching { Instant.parse(lastSync) }.isFailure) throw invalidResponse()
                HealthBatchResult.Accepted(accepted, updatedDays(response, count))
            }
        }
    }

    internal suspend fun readCapabilities(
        settings: PairingSettings,
        token: String,
        retryOnTransientError: Boolean = false,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
    ): HealthCapabilities = withContext(Dispatchers.IO) {
        if (healthDeviceId(token) == null) return@withContext HealthCapabilities()
        val origin = PairingSettings.parseOrigin(settings.origin.toASCIIString())
        try {
            exchange(origin, "/api/v1/health/capabilities", token, openConnection = openConnection) { connection ->
                val status = connection.responseCode
                if (status == 401 && isRejectedDeviceKey(connection)) throw HealthDeviceKeyRejected()
                if (status in setOf(404, 405, 501)) return@exchange HealthCapabilities()
                if (status != 200 ||
                    !connection.contentType.orEmpty().substringBefore(';').trim().equals("application/json", ignoreCase = true)) {
                    throw IOException()
                }
                val capabilities = readResponse(connection.inputStream, requireCompleteObject = true)
                val reportingTimezone = if (capabilities.has("reportingTimezone")) {
                    capabilities.reportingTimezone() ?: throw HealthReportingTimezoneUnavailable()
                } else null
                HealthCapabilities(
                    sleepStages = capabilities.opt("sleepStages") == true,
                    micronutrients = capabilities.opt("micronutrients") == true,
                    expandedMicronutrients = capabilities.opt("expandedMicronutrients") == true,
                    hrvRmssd = capabilities.opt("hrvRmssd") == true,
                    recordedTotalEnergy = capabilities.opt("recordedTotalEnergy") == true,
                    reportingTimezone = reportingTimezone,
                )
            }
        } catch (error: HealthDeviceKeyRejected) {
            throw error
        } catch (error: HealthReportingTimezoneUnavailable) {
            throw error
        } catch (_: IOException) {
            if (retryOnTransientError) throw RetryableHealthCapabilitiesFailure()
            HealthCapabilities()
        }
    }

    internal suspend fun readResumableHistoryCapabilities(
        settings: PairingSettings,
        token: String,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
    ): HealthCapabilities = readCapabilities(settings, token, retryOnTransientError = true, openConnection = openConnection)

    internal suspend fun redeemPairingCode(
        origin: URI,
        code: String,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
    ): HealthEnrollmentReceipt = withContext(Dispatchers.IO) {
        require(isHealthPairingCode(code)) { "Enter a valid Fitness Log pairing code." }
        val verifiedOrigin = PairingSettings.parseOrigin(origin.toASCIIString())
        val body = JSONObject().put("provider", ENROLLMENT_PROVIDER).toString()
        try {
            exchange(verifiedOrigin, "/api/v1/health/enroll", code, body, openConnection = openConnection) { connection ->
                when (connection.responseCode) {
                    201 -> {
                        if (!connection.contentType.orEmpty().substringBefore(';').trim().equals("application/json", ignoreCase = true)) {
                            throw invalidEnrollmentReceipt()
                        }
                        parseEnrollmentReceipt(verifiedOrigin, connection.inputStream)
                    }
                    401 -> throw HealthEnrollmentFailure("This pairing code is invalid, expired, or used. Create a fresh code in Fitness Log.")
                    403, 404 -> throw HealthEnrollmentFailure("Pairing codes are unavailable at this server. Check its HTTPS address and setup.")
                    in 300..399 -> throw HealthEnrollmentFailure("The server redirected pairing. Enter its final HTTPS address and use a fresh code.")
                    else -> throw HealthEnrollmentFailure("Could not complete pairing. Check your server and create a fresh code before trying again.")
                }
            }
        } catch (error: HealthEnrollmentFailure) {
            throw error
        } catch (_: IOException) {
            throw HealthEnrollmentFailure("Could not confirm pairing over HTTPS. Check your connection and create a fresh code before trying again.")
        }
    }

    private fun parseEnrollmentReceipt(origin: URI, input: InputStream?): HealthEnrollmentReceipt {
        try {
            val response = readResponse(input)
            val token = response.opt("token") as? String
            val deviceId = token?.let { healthDeviceTokenPattern.matchEntire(it)?.groupValues?.get(1) }
            val zone = response.opt("timezone") as? String
            if (response.opt("provider") == ENROLLMENT_PROVIDER && token != null && deviceId != null &&
                response.opt("deviceId") == deviceId && zone != null
            ) {
                return HealthEnrollmentReceipt(PairingSettings.parse(origin.toASCIIString(), zone), token)
            }
        } catch (_: SyncFailure) {
            // A malformed receipt must never become a saved pairing.
        } catch (_: IllegalArgumentException) {
            // The server must supply a valid reporting timezone.
        }
        throw invalidEnrollmentReceipt()
    }

    private fun invalidEnrollmentReceipt() =
        HealthEnrollmentFailure("Fitness Log returned an invalid pairing result. Create a fresh code before trying again.")

    private fun <T> post(
        settings: PairingSettings,
        path: String,
        token: String,
        body: String,
        idempotencyKey: String? = null,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
        versionedSequence: Long? = null,
        result: (response: JSONObject, conflict: Boolean) -> T,
    ): T {
        val validated = PairingSettings.parse(settings.origin.toASCIIString(), settings.zone.id)
        return try {
            exchange(validated.origin, path, token, body, idempotencyKey, openConnection) { connection ->
                when (connection.responseCode) {
                    200 -> result(readResponse(connection.inputStream), false)
                    400 -> throw (versionedSequence?.let { timezoneRejection(connection, validated.zone, it) }
                        ?: SyncFailure("Fitness Log did not accept the health summaries."))
                    409 -> {
                        if (idempotencyKey == null) throw SyncFailure("Fitness Log did not accept the health summaries.")
                        result(readResponse(connection.errorStream), true)
                    }
                    401 -> {
                        if (idempotencyKey != null && isRejectedDeviceKey(connection)) throw HealthDeviceKeyRejected()
                        throw SyncFailure("Fitness Log rejected the sync token.")
                    }
                    404 -> throw SyncFailure("Health sync is unavailable at the paired server.")
                    in 300..399 -> throw SyncFailure("The paired server redirected the health sync request.")
                    else -> throw SyncFailure("Fitness Log did not accept the health summaries.")
                }
            }
        } catch (error: HealthDeviceKeyRejected) {
            throw error
        } catch (error: HealthReportingTimezoneChanged) {
            throw error
        } catch (error: SyncFailure) {
            throw error
        } catch (_: IOException) {
            throw SyncFailure("Could not reach the paired server over HTTPS.")
        }
    }

    private fun openHttpsConnection(url: URL): HttpsURLConnection = url.openConnection() as HttpsURLConnection

    private fun timezoneRejection(
        connection: HttpsURLConnection,
        submittedZone: ZoneId,
        sequence: Long,
    ): HealthReportingTimezoneChanged? {
        if (!connection.contentType.orEmpty().substringBefore(';').trim().equals("application/json", ignoreCase = true)) {
            return null
        }
        val response = try {
            val body = readJsonBody(connection.errorStream)
            if (!timezoneRejectionJson.matches(body)) return null
            parseResponse(body)
        } catch (_: IOException) {
            return null
        }
        if (response.length() != 4 || response.opt("code") != "health_reporting_timezone_changed" ||
            (response.opt("error") as? String).isNullOrBlank() || response.wholeNumber("expectedSequence") != sequence) {
            return null
        }
        val zone = response.reportingTimezone()?.takeIf { it != submittedZone } ?: return null
        return HealthReportingTimezoneChanged(zone, sequence)
    }

    private fun JSONObject.reportingTimezone(): ZoneId? {
        val id = opt("reportingTimezone") as? String ?: return null
        return id.takeIf { it == "UTC" || it in ZoneId.getAvailableZoneIds() }?.let(ZoneId::of)
    }

    private fun isRejectedDeviceKey(connection: HttpsURLConnection): Boolean {
        if (!connection.getHeaderField("WWW-Authenticate").equals("Bearer", ignoreCase = true) ||
            !connection.contentType.orEmpty().substringBefore(';').trim().equals("application/json", ignoreCase = true)) {
            return false
        }
        // Legacy Fitness Log versions can return a Bearer challenge from the agent router.
        // Only the native Health response proves that the paired device key was rejected.
        val response = try {
            readResponse(connection.errorStream)
        } catch (_: IOException) {
            return false
        }
        return response.length() == 1 && response.opt("error") == "Health sync needs a valid device bearer."
    }

    private fun <T> exchange(
        origin: URI,
        path: String,
        token: String,
        body: String? = null,
        idempotencyKey: String? = null,
        openConnection: (URL) -> HttpsURLConnection = ::openHttpsConnection,
        result: (HttpsURLConnection) -> T,
    ): T {
        val connection = openConnection(origin.resolve(path).toURL())
        val payload = body?.toByteArray(Charsets.UTF_8)
        try {
            connection.requestMethod = if (payload == null) "GET" else "POST"
            connection.instanceFollowRedirects = false
            connection.useCaches = false
            connection.connectTimeout = CONNECT_TIMEOUT_MS
            connection.readTimeout = READ_TIMEOUT_MS
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $token")
            if (idempotencyKey != null) connection.setRequestProperty("Idempotency-Key", idempotencyKey)
            if (payload != null) {
                connection.doOutput = true
                connection.setFixedLengthStreamingMode(payload.size)
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(payload) }
            }
            return result(connection)
        } finally {
            connection.disconnect()
            payload?.fill(0)
        }
    }

    internal fun encodeDays(days: Map<LocalDate, DailyTotals>): String {
        require(days.values.none { it.sleepStages != null }) { "Sleep stages require a device batch." }
        require(days.values.none { it.hasMicronutrients }) { "Micronutrients require a device batch." }
        require(days.values.none { it.hrvRmssdMs != null }) { "Heart rate variability (RMSSD) requires a device batch." }
        require(days.values.none { it.recordedTotalEnergy != null }) { "Total energy burned requires a device batch." }
        return JSONObject().put("days", encodeDailyTotals(days)).toString()
    }

    internal fun encodeBatch(
        zone: ZoneId,
        sequence: Long,
        days: Map<LocalDate, DailyTotals>,
        allowWeightCorrection: Boolean = false,
    ): String {
        require(sequence in 1..MAX_HEALTH_SEQUENCE) { "Use a valid Health batch sequence." }
        for ((date, totals) in days) totals.recordedTotalEnergy?.requireFits(date, zone)
        return JSONObject().put("sequence", sequence).put("timezone", zone.id)
            .put("days", encodeDailyTotals(days, allowWeightCorrection)).toString()
    }

    internal fun encodeDailyTotals(days: Map<LocalDate, DailyTotals>, allowWeightCorrection: Boolean = false): JSONObject {
        require(days.size in 1..MAX_HEALTH_BATCH_DAYS && days.values.all { it.hasData }) {
            "There are no daily totals to upload, or the batch is too large."
        }
        val body = JSONObject()
        for ((date, totals) in days.toSortedMap()) {
            val entry = JSONObject()
            totals.steps?.let { entry.put("steps", it) }
            totals.sleepMinutes?.let { entry.put("sleepMinutes", it) }
            val health = JSONObject()
            totals.exerciseMinutes?.let { health.put("exerciseMinutes", it) }
            totals.activeEnergyKcal?.let { health.put("activeEnergyKcal", it) }
            totals.recordedTotalEnergy?.let { reading ->
                health.put("totalEnergyKcal", reading.kilocalories)
                health.put("totalEnergyCoverageSeconds", reading.coverageSeconds)
            }
            totals.weightKg?.let { health.put("weightKg", it) }
            totals.distanceKm?.let { health.put("distanceKm", it) }
            totals.flightsClimbed?.let { health.put("flightsClimbed", it) }
            totals.heartRateBpm?.let { health.put("heartRateBpm", it) }
            totals.restingHeartRateBpm?.let { health.put("restingHeartRateBpm", it) }
            totals.hrvRmssdMs?.let { health.put("hrvRmssdMs", it) }
            totals.bodyFatPct?.let { health.put("bodyFatPct", it) }
            totals.leanMassKg?.let { health.put("leanMassKg", it) }
            totals.bodyTempC?.let { health.put("bodyTempC", it) }
            totals.cardioFitness?.let { health.put("cardioFitness", it) }
            totals.bloodOxygenPct?.let { health.put("bloodOxygenPct", it) }
            totals.respiratoryRate?.let { health.put("respiratoryRate", it) }
            totals.bloodPressure?.let { reading ->
                health.put("systolicMmHg", reading.systolicMmHg)
                health.put("diastolicMmHg", reading.diastolicMmHg)
            }
            totals.sleepStages?.let { stages ->
                health.put("sleepLightMinutes", stages.light)
                health.put("sleepDeepMinutes", stages.deep)
                health.put("sleepRemMinutes", stages.rem)
                health.put("sleepAwakeMinutes", stages.awake)
            }
            health.putBoundedReading("waterMl", totals.waterMl)
            health.putBoundedReading("dietaryEnergyKcal", totals.dietaryEnergyKcal)
            health.putBoundedReading("carbohydrateG", totals.carbohydrateG)
            health.putBoundedReading("proteinG", totals.proteinG)
            health.putBoundedReading("fatG", totals.fatG)
            health.putBoundedReading("fiberG", totals.fiberG)
            health.putBoundedReading("sugarG", totals.sugarG)
            health.putBoundedReading("sodiumMg", totals.sodiumMg)
            health.putBoundedReading("caffeineMg", totals.caffeineMg)
            health.putBoundedReading("bloodGlucoseMgDl", totals.bloodGlucoseMgDl)
            health.putBoundedReading("vitaminDUg", totals.vitaminDUg)
            health.putBoundedReading("vitaminB12Ug", totals.vitaminB12Ug)
            health.putBoundedReading("ironMg", totals.ironMg)
            health.putBoundedReading("calciumMg", totals.calciumMg)
            health.putBoundedReading("potassiumMg", totals.potassiumMg)
            health.putBoundedReading("magnesiumMg", totals.magnesiumMg)
            health.putBoundedReading("zincMg", totals.zincMg)
            health.putBoundedReading("vitaminCMg", totals.vitaminCMg)
            if (totals.clearWeight) {
                require(allowWeightCorrection && totals.weightKg == null) { "Review the weight correction before uploading." }
                health.put("weightKg", JSONObject.NULL)
            }
            if (health.length() > 0) entry.put("health", health)
            body.put(date.toString(), entry)
        }
        return body
    }

    private fun JSONObject.putBoundedReading(field: String, value: Double?) {
        if (value != null) put(field, boundedHealthReading(field, value))
    }

    private fun readResponse(input: InputStream?, requireCompleteObject: Boolean = false): JSONObject {
        val body = readJsonBody(input)
        if (!requireCompleteObject) return parseResponse(body)
        try {
            val parser = JSONTokener(body)
            val response = parser.nextValue() as? JSONObject ?: throw invalidResponse()
            if (parser.nextClean() != '\u0000') throw invalidResponse()
            return response
        } catch (_: JSONException) {
            throw invalidResponse()
        }
    }

    private fun readJsonBody(input: InputStream?): String {
        if (input == null) throw invalidResponse()
        val buffer = ByteArray(MAX_RESPONSE_BYTES + 1)
        val bytesRead = input.use { stream ->
            var count = 0
            while (count < buffer.size) {
                val next = stream.read(buffer, count, buffer.size - count)
                if (next == -1) break
                count += next
            }
            count
        }
        if (bytesRead > MAX_RESPONSE_BYTES) throw invalidResponse()
        return String(buffer, 0, bytesRead, Charsets.UTF_8)
    }

    private fun parseResponse(body: String): JSONObject = try {
        JSONObject(body)
    } catch (_: JSONException) {
        throw invalidResponse()
    }

    private fun updatedDays(response: JSONObject, sent: Int): Int =
        response.wholeNumber("daysUpdated")?.takeIf { it in 0..sent.toLong() }?.toInt()
            ?: throw invalidResponse()

    private fun JSONObject.wholeNumber(field: String): Long? {
        val value = opt(field)
        return if (value is Int) value.toLong() else value as? Long
    }

    private fun invalidResponse() = SyncFailure("Fitness Log returned an invalid sync result.")

    private class SyncFailure(message: String) : IOException(message)
}
