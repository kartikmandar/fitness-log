package org.fitnesslog.health

import android.os.RemoteException
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_AWAKE
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_AWAKE_IN_BED
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_DEEP
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_LIGHT
import androidx.health.connect.client.records.SleepSessionRecord.Companion.STAGE_TYPE_REM
import androidx.health.connect.client.records.metadata.Device
import androidx.health.connect.client.time.TimeRangeFilter
import kotlinx.coroutines.CancellationException
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.util.TreeSet

data class DailySleepStages(val light: Int, val deep: Int, val rem: Int, val awake: Int) {
    init {
        require(listOf(light, deep, rem, awake).all { it in 0..MAX_STAGE_MINUTES } &&
            light + deep + rem + awake <= MAX_STAGE_MINUTES) { "Invalid Health Connect sleep stages." }
    }
}

private const val MAX_STAGE_MINUTES = 1_500

internal class SleepStageReadFailure(cause: Exception) : IOException(cause)

internal suspend fun readSleepStages(
    client: HealthConnectClient,
    days: List<ReportingDay>,
    failOnReadError: Boolean = false,
): Map<LocalDate, DailySleepStages> {
    val sleepDays = days.filter { it.sleepStart < it.sleepEnd }
    if (sleepDays.isEmpty()) return emptyMap()
    val start = sleepDays.first().sleepStart
    val end = sleepDays.last().sleepEnd
    // Platform reads filter by a session's start. Include the two prior elapsed days
    // to catch an overnight session straddling the first requested noon.
    val sessions = try {
        try {
            readSleepSessions(client, TimeRangeFilter.between(start.minus(Duration.ofDays(2)), end))
        } catch (_: SecurityException) {
            // The lookback can cross the provider's default historical access boundary.
            readSleepSessions(client, TimeRangeFilter.between(start, end))
        }
    } catch (error: Exception) {
        when (error) {
            is CancellationException -> throw error
            is SecurityException -> {
                if (failOnReadError) throw error
                return emptyMap()
            }
            is IllegalStateException, is IOException, is RemoteException -> {
                if (failOnReadError) throw SleepStageReadFailure(error)
                return emptyMap()
            }
            else -> throw error
        }
    }
    return sleepDays.mapNotNull { day ->
        summarizeSleepStages(day, sessions)?.let { day.date to it }
    }.toMap()
}

private suspend fun readSleepSessions(client: HealthConnectClient, window: TimeRangeFilter): List<SleepSessionRecord> {
    val sessions = mutableListOf<SleepSessionRecord>()
    readRecordPages(client, SleepSessionRecord::class, window) { session ->
        sessions.add(session)
        true
    }
    return sessions
}

private enum class Stage { LIGHT, DEEP, REM, AWAKE }

private data class SleepSource(val packageName: String, val device: Device?)

private data class StageInterval(
    val start: Instant,
    val end: Instant,
    val stage: Stage,
    val lastModified: Instant,
    val recordId: String,
)

private val stagePriority = compareBy<StageInterval>({ it.lastModified }, { it.recordId }, { it.start }, { it.end }, { it.stage })

internal fun summarizeSleepStages(day: ReportingDay, sessions: List<SleepSessionRecord>): DailySleepStages? {
    val bySource = sessions.asSequence().filter { it.startTime < day.sleepEnd && it.endTime > day.sleepStart }
        .groupBy { SleepSource(it.metadata.dataOrigin.packageName, it.metadata.device) }
    val best = bySource.mapNotNull { (source, records) ->
        val intervals = records.flatMap { record ->
            record.stages.mapNotNull intervals@{ reading ->
                val stage = when (reading.stage) {
                    STAGE_TYPE_LIGHT -> Stage.LIGHT
                    STAGE_TYPE_DEEP -> Stage.DEEP
                    STAGE_TYPE_REM -> Stage.REM
                    STAGE_TYPE_AWAKE, STAGE_TYPE_AWAKE_IN_BED -> Stage.AWAKE
                    else -> return@intervals null
                }
                val start = maxOf(reading.startTime, record.startTime, day.sleepStart)
                val end = minOf(reading.endTime, record.endTime, day.sleepEnd)
                if (start >= end) return@intervals null
                StageInterval(start, end, stage, record.metadata.lastModifiedTime, record.metadata.id)
            }
        }
        val nanos = disjointStageDurations(intervals)
        val asleep = nanos[Stage.LIGHT.ordinal] + nanos[Stage.DEEP.ordinal] + nanos[Stage.REM.ordinal]
        if (asleep == 0L) return@mapNotNull null
        ReportedStages(source, nanos, asleep, intervals.maxOf { it.lastModified })
    }.maxWithOrNull(compareBy<ReportedStages>(
        { it.asleep }, { it.lastModified }, { it.source.packageName }, { it.source.device?.manufacturer },
        { it.source.device?.model }, { it.source.device?.type },
    )) ?: return null
    val minuteNanos = Duration.ofMinutes(1).toNanos()
    val roundedTotal = ((best.nanos.sum() + minuteNanos / 2) / minuteNanos).toInt()
    if (roundedTotal > MAX_STAGE_MINUTES) return null
    // Distribute rounded minutes by largest fractional remainder so stage rounding preserves the total.
    val minutes = best.nanos.map { (it / minuteNanos).toInt() }.toIntArray()
    val byRemainder = minutes.indices.sortedByDescending { best.nanos[it] % minuteNanos }
    for (stage in byRemainder.take(roundedTotal - minutes.sum())) minutes[stage]++
    return DailySleepStages(minutes[0], minutes[1], minutes[2], minutes[3])
}

private data class ReportedStages(val source: SleepSource, val nanos: LongArray, val asleep: Long, val lastModified: Instant)

private fun disjointStageDurations(intervals: List<StageInterval>): LongArray {
    val starts = intervals.groupBy { it.start }
    val ends = intervals.groupBy { it.end }
    val active = TreeSet(stagePriority)
    val nanos = LongArray(Stage.entries.size)
    var previous: Instant? = null
    for (boundary in (starts.keys + ends.keys).sorted()) {
        val since = previous
        if (since != null && active.isNotEmpty()) {
            nanos[active.last().stage.ordinal] += Duration.between(since, boundary).toNanos()
        }
        ends[boundary]?.let(active::removeAll)
        starts[boundary]?.let(active::addAll)
        previous = boundary
    }
    return nanos
}
