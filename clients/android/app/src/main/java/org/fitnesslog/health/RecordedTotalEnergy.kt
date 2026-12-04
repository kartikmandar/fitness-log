package org.fitnesslog.health

import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.PriorityQueue

private val validEnergyKilocalories = 0.0..100_000.0

data class RecordedTotalEnergy(val kilocalories: Double, val coverageSeconds: Long) {
    init {
        require(kilocalories in validEnergyKilocalories && coverageSeconds > 0) {
            "Invalid recorded Health Connect total energy reading."
        }
    }

    internal fun requireFits(date: LocalDate, zone: ZoneId) {
        val day = date.reportingDay(zone)
        require(day != null && coverageSeconds <= Duration.between(day.dayStart, day.dayEnd).seconds) {
            "Recorded Health Connect total energy coverage exceeds the reporting day."
        }
    }

    internal companion object {
        fun reported(kilocalories: Double, coverageSeconds: Long): RecordedTotalEnergy? =
            if (kilocalories in validEnergyKilocalories && coverageSeconds > 0) {
                RecordedTotalEnergy(kilocalories, coverageSeconds)
            } else null
    }
}

private data class EnergySegment(
    val record: TotalCaloriesBurnedRecord,
    val start: Instant,
    val end: Instant,
    val originalSeconds: Double,
) {
    val modified: Instant get() = record.metadata.lastModifiedTime
    val kilocalories: Double get() = record.energy.inKilocalories
}

private data class OriginEnergy(
    val origin: String,
    val coveredNanos: Long,
    val kilocalories: Double,
    val latestModification: Instant,
)

private val preferredSegment = compareByDescending<EnergySegment> { it.modified }
    .thenBy { it.record.metadata.id }
    .thenBy { it.record.startTime }
    .thenBy { it.record.endTime }
    .thenBy { it.kilocalories }

internal fun recordedTotalEnergyForDay(
    records: List<TotalCaloriesBurnedRecord>,
    day: ReportingDay,
    earliestStart: Instant,
): RecordedTotalEnergy? {
    val byOrigin = mutableMapOf<String, MutableList<EnergySegment>>()
    for (record in records) {
        val origin = record.metadata.dataOrigin.packageName
        if (origin.isBlank() || record.startTime < earliestStart) continue
        val start = maxOf(record.startTime, day.dayStart)
        val end = minOf(record.endTime, day.dayEnd)
        if (start >= end) continue
        val kilocalories = record.energy.inKilocalories
        if (!kilocalories.isFinite() || kilocalories < 0) continue
        val duration = Duration.between(record.startTime, record.endTime)
        val originalSeconds = duration.seconds + duration.nano / 1_000_000_000.0
        byOrigin.getOrPut(origin) { mutableListOf() }.add(EnergySegment(record, start, end, originalSeconds))
    }
    val preferredOrigin = compareByDescending<OriginEnergy> { it.coveredNanos }
        .thenByDescending { it.latestModification }
        .thenBy { it.origin }
    return byOrigin.asSequence()
        .map { (origin, segments) -> summarizeOrigin(origin, segments) }
        .minWithOrNull(preferredOrigin)
        ?.let { RecordedTotalEnergy.reported(it.kilocalories, it.coveredNanos / 1_000_000_000) }
}

private fun summarizeOrigin(origin: String, segments: MutableList<EnergySegment>): OriginEnergy {
    segments.sortBy { it.start }
    val active = PriorityQueue(preferredSegment)
    var next = 0
    var time = segments.first().start
    var covered = 0L
    var kilocalories = 0.0
    while (next < segments.size || active.isNotEmpty()) {
        while (next < segments.size && segments[next].start <= time) active.add(segments[next++])
        while (active.peek()?.let { it.end <= time } == true) active.remove()
        val segment = active.peek()
        val nextStart = segments.getOrNull(next)?.start
        if (segment == null) {
            time = nextStart ?: break
            continue
        }

        // Divide each covered portion by the original duration, including time on other dates.
        // On overlapping portions count only the newest record from this same origin.
        val end = if (nextStart == null) segment.end else minOf(segment.end, nextStart)
        val nanos = Duration.between(time, end).toNanos()
        covered += nanos
        kilocalories += segment.kilocalories * (nanos / 1_000_000_000.0 / segment.originalSeconds)
        time = end
    }
    return OriginEnergy(origin, covered, kilocalories, segments.maxOf { it.modified })
}
