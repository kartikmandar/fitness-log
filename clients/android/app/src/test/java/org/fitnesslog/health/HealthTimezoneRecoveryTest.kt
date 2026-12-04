package org.fitnesslog.health

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class HealthTimezoneRecoveryTest {
    private val first = LocalDate.of(2025, 1, 1)
    private val old = ZoneId.of("Europe/Rome")
    private val new = ZoneId.of("Etc/UTC")
    private val connection = "c".repeat(64)
    private val oldKey = "91000000-0000-4000-8000-000000000001"
    private val newKey = "91000000-0000-4000-8000-000000000002"

    @Test
    fun declinedBatchCanBeRebuiltAtSameSequenceAfterRestartWithExactServerZoneKey() {
        val saved = HealthQueueState(nextSequence = 8).queueReport(old, mapOf(first to DailyTotals(steps = 42))) { oldKey }
        val recovered = saved.adoptReportingTimezone(connection, old, new, saved.pending, 8)
        assertNull(recovered.pending)
        assertEquals(8L, recovered.nextSequence)
        assertEquals(SavedReportingTimezone(connection, "Etc/UTC"), recovered.reportingTimezone)

        val reopened = decodeHealthQueueState(encodeHealthQueueState(recovered))
        assertEquals(recovered, reopened)
        val staged = reopened.queueReport(new, mapOf(first to DailyTotals(steps = 57))) { newKey }
        assertEquals(8L, staged.pending?.sequence)
        assertEquals(newKey, staged.pending?.key)
        assertNotEquals(saved.pending?.body, staged.pending?.body)
        assertEquals(reopened.reportingTimezone, decodeHealthQueueState(encodeHealthQueueState(staged)).reportingTimezone)
    }

    @Test
    fun staleReviewedBatchAndNonMatchingSequenceCannotChangeTheDurableRecord() {
        val initial = HealthQueueState().queueReport(old, mapOf(first to DailyTotals(steps = 23))) { oldKey }
        val original = checkNotNull(initial.pending)
        val intervening = initial.copy(pending = original.copy(key = newKey))
        val before = encodeHealthQueueState(intervening)

        assertThrows(IllegalStateException::class.java) {
            intervening.adoptReportingTimezone(connection, old, new, original, original.sequence)
        }
        assertThrows(IllegalStateException::class.java) {
            intervening.adoptReportingTimezone(connection, old, new, intervening.pending, 2)
        }
        assertThrows(IllegalStateException::class.java) {
            intervening.adoptReportingTimezone(connection, old, new, null, null)
        }
        assertEquals(before, encodeHealthQueueState(intervening))
        assertNull(decodeHealthQueueState(before).reportingTimezone)
    }

    @Test
    fun acceptedLostResponseInvalidatesThePendingProposalAndPreservesTheNewSequence() {
        val queued = HealthQueueState(nextSequence = 7).queueReport(old, mapOf(first to DailyTotals(steps = 18))) { oldKey }
        val oldRejection = checkNotNull(queued.pending)
        val confirmed = queued.confirmReceipt(oldRejection.sequence)
        assertThrows(IllegalStateException::class.java) {
            confirmed.adoptReportingTimezone(connection, old, new, oldRejection, oldRejection.sequence)
        }

        val recoveredFromCapabilities = confirmed.adoptReportingTimezone(connection, old, new, null, null)
        assertEquals(8L, recoveredFromCapabilities.nextSequence)
        assertEquals(SavedReportingTimezone(connection, new.id), recoveredFromCapabilities.reportingTimezone)
        assertNull(recoveredFromCapabilities.pending)
    }

    @Test
    fun historyKeepsOriginalDatesAndApprovalWithoutReusingOldCursor() {
        val progress = HistoryImportProgress(first, first.plusDays(120), first.plusDays(90), old.id,
            setOf(ReviewedMetric.STEPS.readPermission), requiresHistoryAccess = true, includeSleepStages = false, updatedDays = 17)
        val queued = HealthQueueState(nextSequence = 9, historyImport = progress)
            .queueReport(old, mapOf(progress.nextDay to DailyTotals(steps = 44)), requiresHistoryAccess = true) { oldKey }
        val changed = queued.adoptReportingTimezone(connection, old, new, queued.pending, 9)
        val reopened = decodeHealthQueueState(encodeHealthQueueState(changed))
        assertEquals(progress, reopened.historyTimezoneReview)
        assertNull(reopened.historyImport)

        val rereviewed = reopened.beginHistoryImport(progress.first, progress.last, new, progress.allowedMeasurements,
            requiresHistoryAccess = true, includeSleepStages = false, today = progress.last.plusDays(1))
        assertEquals(progress.first, rereviewed.historyImport?.nextDay)
        assertEquals(0, rereviewed.historyImport?.updatedDays)
        assertEquals(new.id, rereviewed.historyImport?.zoneId)
    }

    @Test
    fun priorCorrectionRetainsDateReferenceAndCannotReplayADeletionInNewZone() {
        val monitor = WeightChangeMonitor("prior-token", old.id, mapOf(first to "source-id"))
        val queued = HealthQueueState(weightMonitor = monitor).queueReport(old, mapOf(first to DailyTotals(clearWeight = true)),
            nextWeightToken = "correction-token") { oldKey }
        assertNotNull(queued.pending)
        val changed = queued.adoptReportingTimezone(connection, old, new, queued.pending, 1)
        val reopened = decodeHealthQueueState(encodeHealthQueueState(changed))
        assertEquals(WeightTimezoneReview(old.id, first, first), reopened.weightTimezoneReview)
        assertNull(reopened.pending)
        assertNull(reopened.weightMonitor)
        assertEquals(1L, reopened.nextSequence)
    }

    @Test
    fun recoveredZoneIsBoundToCurrentPairingGenerationTokenAndOrigin() {
        val settings = PairingSettings.parse("https://fitness.example", old.id)
        val generation = "saved-config"
        val key = "a".repeat(32)
        val binding = reportingTimezoneConnection(settings, generation, key)
        assertEquals(binding, reportingTimezoneConnection(settings, generation, key))
        assertNotEquals(binding, reportingTimezoneConnection(settings, "edited-config", key))
        assertNotEquals(binding, reportingTimezoneConnection(settings, generation, "b".repeat(32)))
        assertNotEquals(binding, reportingTimezoneConnection(PairingSettings.parse("https://other.example", old.id), generation, key))
        assertNotEquals(binding, reportingTimezoneConnection(PairingSettings.parse("https://fitness.example", new.id), generation, key))
    }
}
