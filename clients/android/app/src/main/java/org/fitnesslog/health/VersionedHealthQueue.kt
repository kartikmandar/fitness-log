package org.fitnesslog.health

import android.content.Context
import android.content.SharedPreferences
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import java.security.KeyStore
import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal const val MAX_HEALTH_SEQUENCE = 9007199254740991L
private const val MAX_HEALTH_BODY_BYTES = 256 * 1024
private const val GCM_NONCE_BYTES = 12
private const val GCM_TAG_BITS = 128
private val healthDeviceIdPattern = Regex("[A-Za-z0-9_-]{22}")
private val healthDatePattern = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")
private val historyImportFields = setOf("first", "last", "nextDay", "zoneId", "allowedMeasurements",
    "requiresHistoryAccess", "includeSleepStages", "updatedDays")

internal data class HealthQueueIdentity(val origin: String, val deviceId: String) {
    init {
        require(PairingSettings.parse(origin, "UTC").origin.toASCIIString() == origin) {
            "The health queue requires the saved HTTPS origin."
        }
        require(healthDeviceIdPattern.matches(deviceId)) { "Invalid health device ID." }
    }

    override fun toString(): String = "HealthQueueIdentity"
}

internal data class PendingHealthBatch(
    val sequence: Long,
    val key: String,
    val body: String,
    val requiresHistoryAccess: Boolean = false,
    val automaticConsentId: String? = null,
    val weightSources: Map<LocalDate, String> = emptyMap(),
    val nextWeightToken: String? = null,
    val nextWeightEvidence: Map<LocalDate, Set<WeightEvidence>>? = null,
) {
    override fun toString(): String = "PendingHealthBatch(sequence=$sequence)"
}

internal data class HistoryImportProgress(
    val first: LocalDate,
    val last: LocalDate,
    val nextDay: LocalDate,
    val zoneId: String,
    val allowedMeasurements: Set<String>,
    val requiresHistoryAccess: Boolean,
    val includeSleepStages: Boolean,
    val updatedDays: Int = 0,
) {
    val chunkEnd: LocalDate
        get() = minOf(last, nextDay.plusDays((MAX_HEALTH_BATCH_DAYS - 1).toLong()))

    override fun toString(): String = "HistoryImportProgress"
}

internal data class HealthQueueState(
    val nextSequence: Long = 1L,
    val pending: PendingHealthBatch? = null,
    val conflictExpected: Long? = null,
    val weightMonitor: WeightChangeMonitor? = null,
    val historyImport: HistoryImportProgress? = null,
    val reportingTimezone: SavedReportingTimezone? = null,
    val historyTimezoneReview: HistoryImportProgress? = null,
    val weightTimezoneReview: WeightTimezoneReview? = null,
)

internal data class SavedReportingTimezone(val connection: String, val zoneId: String)

internal data class WeightTimezoneReview(val zoneId: String, val first: LocalDate, val last: LocalDate)

internal fun HealthQueueState.adoptReportingTimezone(
    connection: String,
    oldZone: ZoneId,
    newZone: ZoneId,
    rejected: PendingHealthBatch?,
    expectedSequence: Long?,
): HealthQueueState {
    check(oldZone != newZone && pending == rejected) { "The reviewed timezone or saved batch changed." }
    val rejectedBody = rejected?.let { parseHealthObject(it.body) }
    check(if (rejected == null) expectedSequence == null else
        rejected.sequence == nextSequence && expectedSequence == nextSequence && rejectedBody?.get("timezone") == oldZone.id) {
        "The server did not confirm rejection of this exact saved batch."
    }
    val correctionDates = if (rejected?.nextWeightToken != null) {
        checkNotNull(rejectedBody).getJSONObject("days").keys().asSequence().map(LocalDate::parse).sorted().toList()
    } else emptyList()
    return copy(
        pending = null,
        conflictExpected = null,
        weightMonitor = null,
        historyImport = null,
        reportingTimezone = SavedReportingTimezone(connection, newZone.id),
        historyTimezoneReview = historyImport ?: historyTimezoneReview,
        weightTimezoneReview = if (correctionDates.isEmpty()) weightTimezoneReview else
            WeightTimezoneReview(oldZone.id, correctionDates.first(), correctionDates.last()),
    ).also(::validateHealthQueueState)
}

internal fun encodeHealthQueueState(state: HealthQueueState): String {
    validateHealthQueueState(state)
    return JSONObject().apply {
        put("nextSequence", state.nextSequence)
        state.pending?.let {
            put("pending", JSONObject().apply {
                put("sequence", it.sequence)
                put("key", it.key)
                put("body", it.body)
                if (it.requiresHistoryAccess) put("requiresHistoryAccess", true)
                it.automaticConsentId?.let { id -> put("automaticConsentId", id) }
                if (it.weightSources.isNotEmpty()) put("weightSources", weightSourcesObject(it.weightSources))
                it.nextWeightToken?.let { token -> put("nextWeightToken", token) }
                it.nextWeightEvidence?.let { evidence -> put("nextWeightEvidence", weightEvidenceObject(evidence)) }
            })
        }
        state.conflictExpected?.let { put("conflictExpected", it) }
        state.weightMonitor?.let { monitor ->
            put("weightMonitor", JSONObject().put("token", monitor.token).put("zoneId", monitor.zoneId)
                .put("sourceIds", weightSourcesObject(monitor.sourceIds)).apply {
                    if (monitor.deferredWeightEvidence.isNotEmpty()) {
                        put("deferredWeightEvidence", weightEvidenceObject(monitor.deferredWeightEvidence))
                    }
                })
        }
        state.historyImport?.let { put("historyImport", it.toHealthQueueJson()) }
        state.reportingTimezone?.let {
            put("reportingTimezone", JSONObject().put("connection", it.connection).put("zoneId", it.zoneId))
        }
        state.historyTimezoneReview?.let { put("historyTimezoneReview", it.toHealthQueueJson()) }
        state.weightTimezoneReview?.let {
            put("weightTimezoneReview", JSONObject().put("zoneId", it.zoneId)
                .put("first", it.first.toString()).put("last", it.last.toString()))
        }
    }.toString()
}

internal fun decodeHealthQueueState(encoded: String): HealthQueueState {
    try {
        val saved = parseHealthObject(encoded)
        require(saved.keys().asSequence().all {
            it in setOf("nextSequence", "pending", "conflictExpected", "weightMonitor", "historyImport",
                "reportingTimezone", "historyTimezoneReview", "weightTimezoneReview")
        })
        val pending = if (saved.has("pending")) {
            val data = saved.getJSONObject("pending")
            require(data.keys().asSequence().all {
                it in setOf("sequence", "key", "body", "requiresHistoryAccess", "automaticConsentId",
                    "weightSources", "nextWeightToken", "nextWeightEvidence")
            })
            PendingHealthBatch(
                sequence = data.exactSequence("sequence"),
                key = data.get("key") as String,
                body = data.get("body") as String,
                requiresHistoryAccess = if (data.has("requiresHistoryAccess")) data.get("requiresHistoryAccess") as Boolean else false,
                automaticConsentId = if (data.has("automaticConsentId")) data.get("automaticConsentId") as String else null,
                weightSources = if (data.has("weightSources")) data.getJSONObject("weightSources").weightSources() else emptyMap(),
                nextWeightToken = if (data.has("nextWeightToken")) data.get("nextWeightToken") as String else null,
                nextWeightEvidence = if (data.has("nextWeightEvidence")) {
                    data.getJSONObject("nextWeightEvidence").weightEvidence()
                } else null,
            )
        } else null
        val state = HealthQueueState(
            nextSequence = saved.exactSequence("nextSequence"),
            pending = pending,
            conflictExpected = if (saved.has("conflictExpected")) saved.exactSequence("conflictExpected") else null,
            weightMonitor = if (saved.has("weightMonitor")) saved.getJSONObject("weightMonitor").let {
                require(it.keys().asSequence().all { field -> field in setOf("token", "zoneId", "sourceIds", "deferredWeightEvidence") })
                WeightChangeMonitor(it.get("token") as String, it.get("zoneId") as String,
                    it.getJSONObject("sourceIds").weightSources(), if (it.has("deferredWeightEvidence")) {
                        it.getJSONObject("deferredWeightEvidence").weightEvidence()
                    } else emptyMap())
            } else null,
            historyImport = if (saved.has("historyImport")) saved.getJSONObject("historyImport").historyImportProgress() else null,
            reportingTimezone = if (saved.has("reportingTimezone")) saved.getJSONObject("reportingTimezone").let {
                require(it.keys().asSequence().toSet() == setOf("connection", "zoneId"))
                SavedReportingTimezone(it.get("connection") as String, it.get("zoneId") as String)
            } else null,
            historyTimezoneReview = if (saved.has("historyTimezoneReview")) {
                saved.getJSONObject("historyTimezoneReview").historyImportProgress()
            } else null,
            weightTimezoneReview = if (saved.has("weightTimezoneReview")) saved.getJSONObject("weightTimezoneReview").let {
                require(it.keys().asSequence().toSet() == setOf("zoneId", "first", "last"))
                WeightTimezoneReview(it.get("zoneId") as String, it.queueDate("first"), it.queueDate("last"))
            } else null,
        )
        validateHealthQueueState(state)
        return state
    } catch (_: Exception) {
        throw IllegalStateException("The saved health queue could not be read.")
    }
}

private fun HistoryImportProgress.toHealthQueueJson(): JSONObject = JSONObject()
    .put("first", first.toString())
    .put("last", last.toString())
    .put("nextDay", nextDay.toString())
    .put("zoneId", zoneId)
    .put("allowedMeasurements", JSONArray(allowedMeasurements.sorted()))
    .put("requiresHistoryAccess", requiresHistoryAccess)
    .put("includeSleepStages", includeSleepStages)
    .put("updatedDays", updatedDays)

private fun JSONObject.historyImportProgress(): HistoryImportProgress {
    require(keys().asSequence().toSet() == historyImportFields)
    val permissions = getJSONArray("allowedMeasurements")
    require(permissions.length() <= HealthConnectReader.permissions.size)
    val allowedMeasurements = (0 until permissions.length()).mapTo(mutableSetOf()) { permissions.get(it) as String }
    require(allowedMeasurements.size == permissions.length())
    return HistoryImportProgress(
        first = queueDate("first"),
        last = queueDate("last"),
        nextDay = queueDate("nextDay"),
        zoneId = get("zoneId") as String,
        allowedMeasurements = allowedMeasurements,
        requiresHistoryAccess = get("requiresHistoryAccess") as Boolean,
        includeSleepStages = get("includeSleepStages") as Boolean,
        updatedDays = get("updatedDays") as Int,
    )
}

private fun JSONObject.queueDate(field: String): LocalDate {
    val value = get(field) as String
    require(healthDatePattern.matches(value))
    return LocalDate.parse(value)
}

internal fun HistoryImportProgress.validate() {
    require(first >= firstHealthDate && last <= lastHealthDate && nextDay in first..last) {
        "Choose a valid history date range between $firstHealthDate and $lastHealthDate."
    }
    require(updatedDays.toLong() in 0..ChronoUnit.DAYS.between(first, nextDay)) {
        "The saved history progress is invalid."
    }
    require((zoneId == "UTC" || zoneId in ZoneId.getAvailableZoneIds()) && ZoneId.of(zoneId).id == zoneId) {
        "Enter a reporting timezone such as Europe/Rome or UTC."
    }
    require(allowedMeasurements.isNotEmpty() && HealthConnectReader.permissions.containsAll(allowedMeasurements)) {
        "Approve at least one supported measurement in Health Connect."
    }
    require(!includeSleepStages || ReviewedMetric.SLEEP.readPermission in allowedMeasurements) {
        "Allow sleep readings in Health Connect to share sleep stages."
    }
}

private fun validateHealthQueueState(state: HealthQueueState) {
    require(state.nextSequence in 1..MAX_HEALTH_SEQUENCE + 1) { "Invalid local health sequence." }
    state.conflictExpected?.let {
        require(state.pending != null && it in 1..MAX_HEALTH_SEQUENCE + 1) {
            "Invalid health sequence conflict."
        }
    }
    state.weightMonitor?.let {
        require(it.token.length in 1..16_384 && it.sourceIds.validWeightSources())
        require(ZoneId.of(it.zoneId).id == it.zoneId)
        require(it.deferredWeightEvidence.validWeightEvidence(it))
    }
    state.historyImport?.validate()
    state.historyTimezoneReview?.validate()
    state.reportingTimezone?.let {
        require(it.connection.matches(Regex("[0-9a-f]{64}")) && ZoneId.of(it.zoneId).id == it.zoneId &&
            (it.zoneId == "UTC" || it.zoneId in ZoneId.getAvailableZoneIds()))
    }
    state.weightTimezoneReview?.let {
        require(ZoneId.of(it.zoneId).id == it.zoneId && it.first >= firstHealthDate && it.last <= lastHealthDate && it.first <= it.last)
    }
    val pending = state.pending ?: return
    require(pending.weightSources.validWeightSources())
    require(pending.weightSources.isEmpty() || state.weightMonitor != null)
    pending.nextWeightToken?.let {
        require(it.length in 1..16_384 && state.weightMonitor != null && pending.automaticConsentId == null)
    }
    pending.nextWeightEvidence?.let {
        require(pending.nextWeightToken != null && state.weightMonitor != null && it.validWeightEvidence(state.weightMonitor))
    }
    if (pending.nextWeightToken != null || pending.weightSources.isNotEmpty()) {
        require(parseHealthObject(pending.body).get("timezone") == state.weightMonitor?.zoneId)
    }
    pending.automaticConsentId?.let { id ->
        require(!pending.requiresHistoryAccess && UUID.fromString(id).toString() == id) {
            "The saved automatic sync scope is invalid."
        }
    }
    require(pending.sequence == state.nextSequence && pending.sequence <= MAX_HEALTH_SEQUENCE) {
        "The pending health batch must use the next local sequence."
    }
    require(validHealthBatchBody(pending, state.historyImport)) { "The pending health batch is invalid." }
}

private fun validHealthBatchBody(pending: PendingHealthBatch, historyImport: HistoryImportProgress?): Boolean = try {
    val keyIsUuid = UUID.fromString(pending.key).toString() == pending.key
    val bytes = pending.body.toByteArray(Charsets.UTF_8)
    val size = bytes.size
    bytes.fill(0)
    require(keyIsUuid && size in 1..MAX_HEALTH_BODY_BYTES)
    val body = parseHealthObject(pending.body)
    val zone = body.get("timezone")
    val totals = body.getJSONObject("days")
    require(body.keys().asSequence().toSet() == setOf("sequence", "timezone", "days"))
    require(body.exactSequence("sequence") == pending.sequence && zone is String && zone.length in 1..128)
    require(totals.length() in 1..MAX_HEALTH_BATCH_DAYS)
    historyImport?.let {
        require(zone == it.zoneId && pending.requiresHistoryAccess == it.requiresHistoryAccess &&
            pending.automaticConsentId == null && pending.nextWeightToken == null)
    }
    require(pending.weightSources.keys.all { day ->
        totals.optJSONObject(day.toString())?.optJSONObject("health")?.opt("weightKg") is Number
    })
    val validDays = totals.keys().asSequence().all { day ->
        if (!healthDatePattern.matches(day)) return@all false
        val date = LocalDate.parse(day)
        val daily = totals.getJSONObject(day)
        val health = daily.optJSONObject("health")
        date >= firstHealthDate && daily.length() > 0 &&
            (health?.has("weightKg") != true || !health.isNull("weightKg") || pending.nextWeightToken != null)
    }
    if (validDays && historyImport != null) {
        body.reportCoverage(ZoneId.of(historyImport.zoneId), requireCompleteCoverage = true).checkHistoryScope(historyImport)
    }
    validDays
} catch (_: Exception) {
    false
}

private fun parseHealthObject(encoded: String): JSONObject {
    val parser = JSONTokener(encoded)
    val value = parser.nextValue()
    require(value is JSONObject && parser.nextClean() == '\u0000')
    return value
}

private fun JSONObject.exactSequence(field: String): Long = when (val value = get(field)) {
    is Int -> value.toLong()
    is Long -> value
    else -> throw IllegalArgumentException("Invalid health sequence.")
}

private fun weightSourcesObject(sources: Map<LocalDate, String>): JSONObject = JSONObject().apply {
    for ((date, id) in sources.toSortedMap()) put(date.toString(), id)
}

private fun JSONObject.weightSources(): Map<LocalDate, String> = keys().asSequence().associate { date ->
    require(healthDatePattern.matches(date))
    LocalDate.parse(date) to (get(date) as String)
}

private fun Map<LocalDate, String>.validWeightSources(): Boolean = size <= MAX_HEALTH_BATCH_DAYS &&
    all { (date, id) -> date >= firstHealthDate && id.isNotBlank() && id.length <= 256 }

private fun weightEvidenceObject(evidence: Map<LocalDate, Set<WeightEvidence>>): JSONObject = JSONObject().apply {
    for ((date, candidates) in evidence.toSortedMap()) {
        put(date.toString(), JSONArray().apply {
            for (candidate in candidates.sorted()) {
                put(JSONObject().put("id", candidate.id).put("measuredAt", candidate.measuredAt.toString())
                    .put("modifiedAt", candidate.modifiedAt.toString()))
            }
        })
    }
}

private fun JSONObject.weightEvidence(): Map<LocalDate, Set<WeightEvidence>> = keys().asSequence().associate { date ->
    require(healthDatePattern.matches(date))
    val candidates = getJSONArray(date)
    require(candidates.length() in 1..MAX_DEFERRED_WEIGHT_EVIDENCE)
    LocalDate.parse(date) to buildSet {
        for (index in 0 until candidates.length()) {
            val candidate = candidates.getJSONObject(index)
            require(candidate.keys().asSequence().toSet() == setOf("id", "measuredAt", "modifiedAt"))
            require(add(WeightEvidence(candidate.get("id") as String,
                Instant.parse(candidate.get("measuredAt") as String), Instant.parse(candidate.get("modifiedAt") as String))))
        }
    }
}

private fun Map<LocalDate, Set<WeightEvidence>>.validWeightEvidence(monitor: WeightChangeMonitor): Boolean {
    if (!monitor.sourceIds.keys.containsAll(keys) || values.sumOf { it.size } > MAX_DEFERRED_WEIGHT_EVIDENCE) return false
    val ids = mutableSetOf<String>()
    val zone = ZoneId.of(monitor.zoneId)
    return all { (date, candidates) ->
        candidates.isNotEmpty() && candidates.all {
            it.id.isNotBlank() && it.id.length <= 256 && ids.add(it.id) && it.measuredAt.atZone(zone).toLocalDate() == date
        }
    }
}

internal class HealthQueueRepository(context: Context) {
    private val preferences = context.applicationContext.getSharedPreferences(
        "fitness_log_health_queue",
        Context.MODE_PRIVATE,
    )

    fun read(identity: HealthQueueIdentity): HealthQueueState = synchronized(lock) {
        readLocked(Binding(identity))
    }

    fun write(identity: HealthQueueIdentity, expected: HealthQueueState, next: HealthQueueState) {
        val plaintext = encodeHealthQueueState(next).toByteArray(Charsets.UTF_8)
        try {
            synchronized(lock) {
                val binding = Binding(identity)
                check(readLocked(binding) == expected) { "The saved health queue changed. Reload it and try again." }
                if (expected == next) return@synchronized
                if (!preferences.contains(QUEUE_FORMAT_KEY)) {
                    // This marker permits recovery if the app stops during first-time key setup.
                    commitEditor(preferences.edit().putString(QUEUE_FORMAT_KEY, QUEUE_INITIALIZING))
                }
                val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                cipher.init(Cipher.ENCRYPT_MODE, encryptionKey())
                cipher.updateAAD(binding.aad)
                check(cipher.iv.size == GCM_NONCE_BYTES) { "Unexpected health queue nonce." }
                val record = cipher.iv + cipher.doFinal(plaintext)
                commit(binding, Base64.encodeToString(record, Base64.NO_WRAP))
            }
        } finally {
            plaintext.fill(0)
        }
    }

    fun clear(identity: HealthQueueIdentity, expected: HealthQueueState) {
        synchronized(lock) {
            val binding = Binding(identity)
            check(readLocked(binding) == expected) { "The saved health queue changed. Reload it and try again." }
            if (preferences.contains(binding.preferenceKey)) commit(binding, null)
        }
    }

    private fun readLocked(binding: Binding): HealthQueueState {
        check(!commitFailed) { PERSISTENCE_ERROR }
        try {
            val savedFormat = preferences.getString(QUEUE_FORMAT_KEY, null)
            val key = keystore().getKey(QUEUE_KEY_ALIAS, null)
            // A corrupted preferences file can look empty after Android reloads it. Once the key
            // exists, an absent format marker is an error rather than permission to restart at 1.
            if (savedFormat == null && key == null && preferences.all.isEmpty()) return HealthQueueState()
            if (savedFormat == QUEUE_INITIALIZING && (key == null || key is SecretKey) &&
                preferences.all.keys == setOf(QUEUE_FORMAT_KEY)) return HealthQueueState()
            check(savedFormat == QUEUE_FORMAT && key is SecretKey)
            if (!preferences.contains(binding.preferenceKey)) return HealthQueueState()
            val encoded = checkNotNull(preferences.getString(binding.preferenceKey, null))
            require(encoded.length <= MAX_HEALTH_BODY_BYTES * 4)
            val record = Base64.decode(encoded, Base64.NO_WRAP)
            require(record.size > GCM_NONCE_BYTES + GCM_TAG_BITS / 8)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            val nonce = GCMParameterSpec(GCM_TAG_BITS, record, 0, GCM_NONCE_BYTES)
            cipher.init(Cipher.DECRYPT_MODE, key, nonce)
            cipher.updateAAD(binding.aad)
            val plaintext = cipher.doFinal(record, GCM_NONCE_BYTES, record.size - GCM_NONCE_BYTES)
            return try {
                decodeHealthQueueState(plaintext.toString(Charsets.UTF_8))
            } finally {
                plaintext.fill(0)
            }
        } catch (_: Exception) {
            throw IllegalStateException("The saved health queue could not be read.")
        }
    }

    private fun commit(binding: Binding, encoded: String?) {
        val editor = preferences.edit().putString(QUEUE_FORMAT_KEY, QUEUE_FORMAT)
        if (encoded == null) editor.remove(binding.preferenceKey)
        else editor.putString(binding.preferenceKey, encoded)
        commitEditor(editor)
    }

    private fun commitEditor(editor: SharedPreferences.Editor) {
        val durable = try {
            editor.commit()
        } catch (_: Exception) {
            false
        }
        if (!durable) {
            // SharedPreferences can expose a failed write in this process even when its disk copy failed.
            commitFailed = true
            throw IllegalStateException(PERSISTENCE_ERROR)
        }
    }

    private fun encryptionKey(): SecretKey {
        val existing = keystore().getKey(QUEUE_KEY_ALIAS, null)
        if (existing is SecretKey) return existing
        check(existing == null && preferences.all == mapOf(QUEUE_FORMAT_KEY to QUEUE_INITIALIZING)) {
            "The health queue encryption key is unavailable."
        }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE).run {
            init(
                KeyGenParameterSpec.Builder(
                    QUEUE_KEY_ALIAS,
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

    private class Binding(identity: HealthQueueIdentity) {
        val aad = "org.fitnesslog.health.queue.v1\n${identity.origin}\n${identity.deviceId}".toByteArray(Charsets.UTF_8)
        val preferenceKey = MessageDigest.getInstance("SHA-256").digest(aad)
            .joinToString(separator = "", prefix = "queue_") { "%02x".format(it.toInt() and 0xff) }
    }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val QUEUE_KEY_ALIAS = "org.fitnesslog.health.batch-queue.v1"
        const val QUEUE_FORMAT_KEY = "queue-format"
        const val QUEUE_FORMAT = "aes-gcm-1"
        const val QUEUE_INITIALIZING = "initializing"
        const val PERSISTENCE_ERROR = "The health queue could not be saved. Reopen the app before trying again."
        val lock = Any()
        var commitFailed = false
    }
}
