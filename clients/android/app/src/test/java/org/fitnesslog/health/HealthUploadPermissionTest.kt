package org.fitnesslog.health

import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test
import java.time.LocalDate

class HealthUploadPermissionTest {
    @Test
    fun historyRechecksAllApprovedPermissionsBeforeHttpsAndReplaysUnchanged() = runBlocking {
        val history = PERMISSION_READ_HEALTH_DATA_HISTORY
        val approved = setOf(steps, sleep, history)
        val queue = Queue(HealthQueueState().beginHistoryImport(date, date.plusDays(99), settings.zone,
            setOf(steps, sleep), requiresHistoryAccess = true, includeSleepStages = false))
        val transport = Transport()
        val reads = mutableListOf<LocalDate>()
        var granted = approved
        suspend fun sync() = runHistoryImport(
            initial = queue.state,
            permissions = { granted },
            read = { progress ->
                reads += progress.nextDay
                if (progress.nextDay == date) stepsReport else emptyMap()
            },
            save = queue::save,
            upload = transport::upload,
        )

        // Sleep was approved for the import but this batch contains only Steps.
        transport.atHandoff = { granted -= sleep }
        assertEquals(HistoryImportReport(HistoryImportStatus.NEEDS_ACCESS, date, 0, 0), sync())
        val batch = checkNotNull(queue.state.pending)
        val saved = encodeHealthQueueState(queue.state)
        assertEquals(0, transport.opens)
        assertEquals(1, queue.writes.size)
        assertEquals(listOf(date), reads)

        // The separate older-data grant can also disappear while reopening a saved batch.
        granted = approved
        transport.atHandoff = { granted -= history }
        assertEquals(HistoryImportReport(HistoryImportStatus.NEEDS_ACCESS, date, 0, 0), sync())
        assertEquals(saved, encodeHealthQueueState(queue.state))
        assertEquals(0, transport.opens)
        assertEquals(listOf(date), reads)

        granted = approved
        transport.atHandoff = {}
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1), sync())
        assertEquals(listOf(date, date.plusDays(90)), reads)
        transport.assertSent(batch)
        assertEquals(HealthQueueState(nextSequence = 2L), queue.state)
    }

    @Test
    fun historyKeepsSavedStageBatchWhenSharingIsSwitchedOffAtTheTransportBoundary() = runBlocking {
        val queue = Queue(HealthQueueState().beginHistoryImport(date, date, settings.zone,
            setOf(sleep), requiresHistoryAccess = false, includeSleepStages = true))
        val transport = Transport()
        var stagesShared = true
        var reads = 0
        suspend fun sync() = runHistoryImport(
            initial = queue.state, permissions = { setOf(sleep) },
            read = { reads += 1; stageReport }, save = queue::save, upload = transport::upload,
            sharesSleepStages = { stagesShared }, sleepStagesSupported = { true },
        )

        transport.atHandoff = { stagesShared = false }
        assertEquals(HistoryImportReport(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE, date, 0, 0), sync())
        val batch = checkNotNull(queue.state.pending)
        val saved = encodeHealthQueueState(queue.state)
        assertEquals(0, transport.opens)
        assertEquals(1, reads)
        assertEquals(HistoryImportReport(HistoryImportStatus.SLEEP_STAGES_UNAVAILABLE, date, 0, 0), sync())
        assertEquals(saved, encodeHealthQueueState(queue.state))

        stagesShared = true
        transport.atHandoff = {}
        assertEquals(HistoryImportReport(HistoryImportStatus.COMPLETED, null, 1, 1), sync())
        assertEquals(1, reads)
        transport.assertSent(batch)
    }

    @Test
    fun savedAutomaticBatchHoldsAcrossBackgroundRevocationAndConsentReplacement() = runBlocking {
        val stored = HealthQueueState().queueReport(settings.zone, stepsReport, automaticConsentId = consent)
        val batch = checkNotNull(stored.pending)
        val queue = Queue(stored)
        val transport = Transport()
        var granted = setOf(steps, PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND)
        var enabled = true
        suspend fun sync() = automatic(queue, transport, { granted }, { enabled }) { emptyMap() }

        transport.atHandoff = { granted -= PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND }
        assertEquals(AutomaticSyncStatus.NEEDS_ACCESS, sync())
        assertEquals(stored, queue.state)
        assertEquals(0, transport.opens)
        assertEquals(emptyList<HealthQueueState>(), queue.writes)

        granted += PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        transport.atHandoff = {}
        assertEquals(AutomaticSyncStatus.UPLOADED, sync())
        transport.assertSent(batch)
        assertEquals(HealthQueueState(nextSequence = 2L), queue.state)

        val oldConsentQueue = Queue(stored)
        val stoppedTransport = Transport().apply { atHandoff = { enabled = false } }
        assertEquals(AutomaticSyncStatus.STOPPED,
            automatic(oldConsentQueue, stoppedTransport, { granted }, { enabled }) { emptyMap() })
        assertEquals(stored, oldConsentQueue.state)
        assertEquals(0, stoppedTransport.opens)
        assertEquals(emptyList<HealthQueueState>(), oldConsentQueue.writes)
    }

    @Test
    fun automaticBatchStagedThisRunCanRollBackWhenTransportSeesReducedAccess() = runBlocking {
        val initial = HealthQueueState()
        val queue = Queue(initial)
        var granted = setOf(steps, sleep, PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND)
        val transport = Transport().apply { atHandoff = { granted -= sleep } }
        val both = mapOf(date to DailyTotals(steps = 15, sleepMinutes = 90))

        assertEquals(AutomaticSyncStatus.RETRYING, automatic(queue, transport, { granted }, { true }) { both })
        assertEquals(0, transport.opens)
        assertNotNull(queue.writes.first().pending)
        assertEquals(initial, queue.writes.last())
        assertEquals(initial, queue.state)

        transport.atHandoff = {}
        assertEquals(AutomaticSyncStatus.UPLOADED, automatic(queue, transport, { granted }, { true }) { stepsReport })
        transport.assertSent(checkNotNull(queue.writes[2].pending))
        assertEquals(HealthQueueState(nextSequence = 2L), queue.state)
    }

    @Test
    fun optOutPreservesSavedAutomaticStagesButAllowsFreshDurationOnlyRetry() = runBlocking {
        val stored = HealthQueueState().queueReport(settings.zone, stageReport, automaticConsentId = consent)
        val grants = { setOf(sleep, PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND) }
        val savedQueue = Queue(stored)
        var stagesShared = true
        val savedTransport = Transport().apply { atHandoff = { stagesShared = false } }
        assertEquals(AutomaticSyncStatus.SLEEP_STAGES_OFF,
            automatic(savedQueue, savedTransport, grants, { true }, { stagesShared }) { emptyMap() })
        assertEquals(stored, savedQueue.state)
        assertEquals(0, savedTransport.opens)
        assertEquals(AutomaticSyncStatus.SLEEP_STAGES_OFF,
            automaticStatusForDisplay(AutomaticSyncStatus.SLEEP_STAGES_OFF, savedQueue.state))

        stagesShared = true
        savedTransport.atHandoff = {}
        assertEquals(AutomaticSyncStatus.UPLOADED,
            automatic(savedQueue, savedTransport, grants, { true }, { stagesShared }) { emptyMap() })
        savedTransport.assertSent(checkNotNull(stored.pending))
        assertEquals(AutomaticSyncStatus.WAITING,
            automaticStatusForDisplay(AutomaticSyncStatus.SLEEP_STAGES_OFF, savedQueue.state))

        val freshQueue = Queue(HealthQueueState())
        val freshTransport = Transport().apply { atHandoff = { stagesShared = false } }
        assertEquals(AutomaticSyncStatus.RETRYING,
            automatic(freshQueue, freshTransport, grants, { true }, { stagesShared }) { stageReport })
        assertEquals(HealthQueueState(), freshQueue.state)
        assertEquals(0, freshTransport.opens)

        freshTransport.atHandoff = {}
        val durationOnly = stageReport.mapValues { (_, totals) -> totals.copy(sleepStages = null) }
        assertEquals(AutomaticSyncStatus.UPLOADED,
            automatic(freshQueue, freshTransport, grants, { true }, { stagesShared }) { durationOnly })
        val sent = checkNotNull(freshQueue.writes[2].pending)
        assertEquals(0, sent.coverage(settings.zone).sleepStageDays)
        freshTransport.assertSent(sent)
    }

    private suspend fun automatic(queue: Queue, transport: Transport, permissions: () -> Set<String>, enabled: () -> Boolean,
                                  sharesSleepStages: () -> Boolean = { true },
                                  readRecent: () -> Map<LocalDate, DailyTotals>) = syncAutomaticRecentReport(
        zone = settings.zone, consentId = consent, initial = queue.state, isEnabled = enabled,
        permissions = { permissions() }, sharesSleepStages = sharesSleepStages, readRecent = { readRecent() }, save = queue::save,
        upload = transport::upload,
    )

    private class Queue(var state: HealthQueueState) {
        val writes = mutableListOf<HealthQueueState>()

        fun save(previous: HealthQueueState, next: HealthQueueState) {
            assertEquals(state, previous)
            state = decodeHealthQueueState(encodeHealthQueueState(next))
            writes += state
        }
    }

    private class Transport {
        var atHandoff: () -> Unit = {}
        var opens = 0
        private val response = FixtureConnection(200, """{"sequence":1,"lastSync":"2026-11-25T10:00:00Z","daysUpdated":1}""")

        suspend fun upload(batch: PendingHealthBatch, readPermissions: suspend () -> Set<String>): HealthBatchResult {
            atHandoff()
            return HealthUploader.uploadVersioned(settings, token, batch, readPermissions = readPermissions) {
                opens += 1
                response
            }
        }

        fun assertSent(batch: PendingHealthBatch) {
            assertEquals(1, opens)
            assertEquals(batch.body, response.body.toString("UTF-8"))
            assertEquals(batch.key, response.getRequestProperty("Idempotency-Key"))
        }
    }

    private companion object {
        val settings = PairingSettings.parse("https://fitness.example.org", "Europe/Rome")
        val token = "h1_${"d".repeat(22)}.${"t".repeat(43)}"
        val date = LocalDate.of(2026, 8, 24)
        val steps = ReviewedMetric.STEPS.readPermission
        val sleep = ReviewedMetric.SLEEP.readPermission
        val stepsReport = mapOf(date to DailyTotals(steps = 15))
        val stageReport = mapOf(date to DailyTotals(sleepMinutes = 395, sleepStages = DailySleepStages(241, 53, 65, 36)))
        const val consent = "10000000-0000-4000-8000-000000000001"
    }
}
