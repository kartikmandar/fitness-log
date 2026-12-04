package org.fitnesslog.health

import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.changes.DeletionChange
import androidx.health.connect.client.changes.UpsertionChange
import androidx.health.connect.client.permission.HealthPermission.Companion.PERMISSION_READ_HEALTH_DATA_HISTORY
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.records.metadata.DataOrigin
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.response.ChangesResponse
import androidx.health.connect.client.response.ReadRecordsResponse
import androidx.health.connect.client.testing.FakeHealthConnectClient
import androidx.health.connect.client.testing.FakePermissionController
import androidx.health.connect.client.testing.populatedWithTestValues
import androidx.health.connect.client.testing.stubs.Stub
import androidx.health.connect.client.testing.stubs.stub
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.health.connect.client.units.Mass
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.time.Clock
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

class WeightCorrectionTest {
    private val zone = ZoneId.of("UTC")
    private val clock = Clock.fixed(Instant.parse("2026-11-30T09:00:00Z"), zone)
    private val date = LocalDate.of(2026, 11, 24)

    @Test
    fun aMatchedNativeDeletionOffersRemovalOnlyAfterAnAuthorizedEmptyRead() = runBlocking {
        val client = client()
        val source = insert(client)
        val token = startWeightTracking(client)
        val monitor = WeightChangeMonitor(token, zone.id, mapOf(date to source))
        client.deleteRecords(WeightRecord::class, listOf(source), emptyList())
        val confirmed = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(clearWeight = true)), confirmed.days)
        assertFalse(confirmed.requiresHistory)

        val before = HealthQueueState(weightMonitor = monitor)
        val encodedBefore = encodeHealthQueueState(before)
        val tokens = mutableListOf<String?>()
        client.overrides.getChanges = stub { error("Approval keeps the changes cursor from the preview.") }
        client.overrides.readRecords = Stub { request ->
            tokens += request.pageToken
            if (request.pageToken == null) ReadRecordsResponse(emptyList(), "next")
            else ReadRecordsResponse(listOf(weight("native-replacement")), null)
        }
        assertNull(before.stageReviewedWeightCorrection(client, zone, confirmed, clock) { true })
        assertEquals(listOf(null, "next"), tokens)
        assertEquals(encodedBefore, encodeHealthQueueState(before))

        client.overrides.readRecords = stub(ReadRecordsResponse(emptyList<WeightRecord>(), ""))
        val frozen = checkNotNull(before.stageReviewedWeightCorrection(client, zone, confirmed, clock) { true })
        val retry = decodeHealthQueueState(encodeHealthQueueState(frozen))
        assertEquals(frozen, retry)
        val pending = checkNotNull(retry.pending)
        assertEquals(setOf(ReviewedMetric.WEIGHT.readPermission), pending.coverage(zone).requiredPermissions())
        assertEquals(listOf(date), pending.coverage(zone).weightRemovals)
        val day = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString())
        assertEquals(JSONObject.NULL, day.getJSONObject("health").get("weightKg"))
        assertFalse(pending.body.contains(source))
        assertEquals(monitor, frozen.weightMonitor)
        assertEquals(WeightChangeMonitor(confirmed.token, zone.id), retry.confirmReceipt(1).weightMonitor)
        assertNull(retry.copy(conflictExpected = 7L).initialResumeSequence)
    }

    @Test
    fun deletedLatestReadingWithAnotherSourceOffersItsReplacement() = runBlocking {
        val client = client()
        val deleted = insert(client)
        val token = startWeightTracking(client)
        val other = insert(client, kilograms = 74.0)
        client.deleteRecords(WeightRecord::class, listOf(deleted), emptyList())
        val monitor = WeightChangeMonitor(token, zone.id, mapOf(date to deleted))
        val reviewed = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 74.0, weightSourceId = other)), reviewed.days)
        val queue = HealthQueueState(weightMonitor = monitor)
            .queueReport(zone, reviewed.days, nextWeightToken = reviewed.token)
        assertEquals(mapOf(date to other), queue.confirmReceipt(1).weightMonitor?.sourceIds)
    }

    @Test
    fun equalTimestampCorrectionKeepsTheSameReviewedWinnerWhenProviderOrderChanges() = runBlocking {
        val client = client()
        val stale = weight("copied-weight", kilograms = 75.0, modifiedAt = clock.instant().minusSeconds(1),
            origin = "org.fixture.mirror")
        val winner = weight("edited-weight", kilograms = 72.0)
        val monitor = WeightChangeMonitor("before-edit", zone.id, mapOf(date to winner.metadata.id))
        val before = HealthQueueState(weightMonitor = monitor)
        client.overrides.getChanges = stub(ChangesResponse(listOf(UpsertionChange(winner)), "after-edit", false, false))
        client.overrides.readRecords = Stub { request ->
            if (request.pageToken == null) ReadRecordsResponse(listOf(stale), "tie")
            else ReadRecordsResponse(listOf(winner), null)
        }
        val preview = inspectWeightChanges(client, zone, monitor, clock)
        val expected = mapOf(date to DailyTotals(weightKg = 72.0, weightSourceId = winner.metadata.id))
        assertEquals(WeightCorrectionResult.Review("after-edit", expected, requiresHistory = false), preview)

        client.overrides.getChanges = stub { error("Approval keeps the changes cursor from the preview.") }
        client.overrides.readRecords = Stub { request ->
            if (request.pageToken == null) ReadRecordsResponse(listOf(winner), "tie")
            else ReadRecordsResponse(listOf(stale), null)
        }
        val queued = checkNotNull(before.stageReviewedWeightCorrection(client, zone,
            preview as WeightCorrectionResult.Review, clock) { true })
        assertEquals(monitor, queued.weightMonitor)
        assertEquals(mapOf(date to winner.metadata.id), queued.pending?.weightSources)
        val accepted = queued.recordResult(HealthBatchResult.Accepted(1L, 1))
        assertEquals(monitor.copy(token = "after-edit"), accepted.weightMonitor)
    }

    @Test
    fun aTrackedSameDateEditReviewsTheLiveValueAndAdvancesOnlyOnItsMatchingReceipt() = runBlocking {
        val client = client()
        val source = "native-edited-weight"
        val before = HealthQueueState(weightMonitor = WeightChangeMonitor("before-edit", zone.id))
            .queueReport(zone, mapOf(date to DailyTotals(weightKg = 76.0, weightSourceId = source)))
            .recordResult(HealthBatchResult.Accepted(sequence = 1L, daysUpdated = 1))
        val monitor = checkNotNull(before.weightMonitor)
        val window = checkNotNull(date.reportingDay(zone))
        val requestedCursors = mutableListOf<String>()
        client.overrides.getChanges = Stub { cursor ->
            requestedCursors += cursor
            assertEquals("before-edit", cursor)
            ChangesResponse(listOf(UpsertionChange(weight(source, kilograms = 75.0))), "after-edit", true, false)
        }
        client.overrides.readRecords = Stub { actual ->
            assertEquals(ReadRecordsRequest(WeightRecord::class, TimeRangeFilter.between(window.dayStart, window.dayEnd),
                ascendingOrder = false, pageSize = 50), actual)
            ReadRecordsResponse(listOf(weight(source, kilograms = 74.0)), null)
        }

        val preview = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 74.0, weightSourceId = source)), preview.days)
        assertFalse(preview.requiresHistory)
        assertFalse(preview.hasMovedWeights)
        assertNull(before.pending)
        assertEquals("before-edit", before.weightMonitor?.token)
        assertEquals(listOf("before-edit"), requestedCursors)

        client.overrides.getChanges = stub { error("Approval keeps the changes cursor from the preview.") }
        val saved = checkNotNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        val encoded = encodeHealthQueueState(saved)
        assertEquals(setOf("token", "zoneId", "sourceIds"),
            JSONObject(encoded).getJSONObject("weightMonitor").keys().asSequence().toSet())
        val retry = decodeHealthQueueState(encoded)
        assertEquals(saved.pending, retry.pending)
        assertEquals(monitor, retry.weightMonitor)
        val pending = checkNotNull(retry.pending)
        client.overrides.readRecords = stub { error("An approved pending retry must keep its exact batch.") }
        assertNull(retry.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        val fields = JSONObject(pending.body).getJSONObject("days").getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(setOf("weightKg"), fields.keys().asSequence().toSet())
        assertEquals(74.0, fields.getDouble("weightKg"), 0.0)
        assertFalse(pending.body.contains(source))
        assertNull(retry.copy(conflictExpected = 7L).initialResumeSequence)
        assertThrows(IllegalStateException::class.java) {
            retry.recordResult(HealthBatchResult.Accepted(sequence = 3L, daysUpdated = 0))
        }
        val conflict = retry.recordResult(HealthBatchResult.Conflict(3L))
        assertEquals(pending, conflict.pending)
        assertEquals(monitor, conflict.weightMonitor)

        // The current value may already match the server. That receipt can still commit the checkpoint.
        val acknowledged = retry.recordResult(HealthBatchResult.Accepted(sequence = 2L, daysUpdated = 0))
        assertNull(acknowledged.pending)
        assertEquals(3L, acknowledged.nextSequence)
        assertEquals(monitor.copy(token = "after-edit"), acknowledged.weightMonitor)
    }

    @Test
    fun aLaterNativeReadingReconcilesAnAlreadySyncedDayAfterApprovalAndReceipt() = runBlocking {
        val client = client()
        val originalId = insert(client, kilograms = 72.5)
        val token = startWeightTracking(client)
        val before = HealthQueueState(weightMonitor = WeightChangeMonitor(token, zone.id))
            .queueReport(zone, mapOf(date to DailyTotals(weightKg = 72.5, weightSourceId = originalId)))
            .recordResult(HealthBatchResult.Accepted(sequence = 1L, daysUpdated = 1))
        val monitor = checkNotNull(before.weightMonitor)
        val newId = insert(client, kilograms = 71.9, hour = 18)
        insert(client, day = date.minusDays(1), kilograms = 72.4)
        val original = weight(originalId, kilograms = 72.5)
        var readings = listOf(weight(newId, kilograms = 71.9, hour = 18), original)
        val window = checkNotNull(date.reportingDay(zone))
        // The JVM fake returns insertion order, so model the provider's requested descending order here.
        client.overrides.readRecords = Stub { actual ->
            assertEquals(ReadRecordsRequest(WeightRecord::class, TimeRangeFilter.between(window.dayStart, window.dayEnd),
                ascendingOrder = false, pageSize = 50), actual)
            ReadRecordsResponse(readings, null)
        }

        val preview = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 71.9, weightSourceId = newId)), preview.days)
        assertFalse(preview.requiresHistory)
        assertNull(before.pending)
        assertEquals(mapOf(date to originalId), before.weightMonitor?.sourceIds)

        val newWinner = insert(client, kilograms = 71.8, hour = 19)
        readings = listOf(weight(newWinner, kilograms = 71.8, hour = 19)) + readings
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        val current = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        val staged = checkNotNull(before.stageReviewedWeightCorrection(client, zone, current, clock) { true })
        val restored = decodeHealthQueueState(encodeHealthQueueState(staged))
        val batch = checkNotNull(restored.pending)
        assertEquals(staged.pending, batch)
        assertEquals(monitor, restored.weightMonitor)
        val days = JSONObject(batch.body).getJSONObject("days")
        assertEquals(setOf(date.toString()), days.keys().asSequence().toSet())
        val fields = days.getJSONObject(date.toString()).getJSONObject("health")
        assertEquals(setOf("weightKg"), fields.keys().asSequence().toSet())
        assertEquals(71.8, fields.getDouble("weightKg"), 0.0)
        assertFalse(batch.body.contains(newWinner))
        assertFalse(batch.body.contains(originalId))
        val accepted = restored.recordResult(HealthBatchResult.Accepted(sequence = 2L, daysUpdated = 1))
        assertEquals(monitor.copy(token = current.token, sourceIds = mapOf(date to newWinner)), accepted.weightMonitor)
        assertNull(accepted.pending)
    }

    @Test
    fun anUnconfirmedNewReadingNeverOffersARemovalOrAnUnrelatedWinner() = runBlocking {
        val client = client()
        val original = weight("original", kilograms = 72.5)
        val candidate = weight("new-reading", kilograms = 71.9, hour = 18)
        val evidence = mapOf(date to setOf(candidate.evidence()))
        val monitor = WeightChangeMonitor("before", zone.id, mapOf(date to original.metadata.id))
        val change = UpsertionChange(candidate)
        client.overrides.getChanges = stub(ChangesResponse(listOf(change), "next", true, false))
        for (latest in listOf(listOf(original), listOf(weight("uncorrelated-winner")), emptyList())) {
            client.overrides.readRecords = stub(ReadRecordsResponse(latest, null))
            assertEquals(WeightCorrectionResult.Continue("next", hasMore = true, deferredWeightEvidence = evidence),
                inspectWeightChanges(client, zone, monitor, clock))
        }

        val deferred = monitor.copy(token = "next", deferredWeightEvidence = evidence)
        client.overrides.getChanges = stub(ChangesResponse(listOf(DeletionChange(original.metadata.id)),
            "deleted-while-candidate-is-hidden", false, false))
        client.overrides.readRecords = stub(ReadRecordsResponse(emptyList<WeightRecord>(), null))
        assertEquals(WeightCorrectionResult.ChangedDuringReview, inspectWeightChanges(client, zone, deferred, clock))

        val competingDate = weight(candidate.metadata.id, day = date.minusDays(1), hour = 18)
        client.overrides.getChanges = stub(ChangesResponse(
            listOf(DeletionChange(original.metadata.id), change, UpsertionChange(competingDate)), "ambiguous-date", false, false,
        ))
        assertEquals(WeightCorrectionResult.ChangedDuringReview, inspectWeightChanges(client, zone, monitor, clock))

        val deletion = DeletionChange(candidate.metadata.id)
        client.overrides.readRecords = stub { error("A deleted add-on cannot verify a correction.") }
        for ((saved, events) in listOf(monitor to listOf(change, deletion), deferred to listOf(deletion))) {
            client.overrides.getChanges = stub(ChangesResponse(events, "deleted-candidate", false, false))
            assertEquals(WeightCorrectionResult.Continue("deleted-candidate", hasMore = false),
                inspectWeightChanges(client, zone, saved, clock))
        }
    }

    @Test
    fun aContinuationCanConfirmDeletionWithoutConsumingTheSavedCursorBeforeReceipt() = runBlocking {
        val client = client()
        val trackedId = "tracked-deletion"
        val candidate = weight("hidden-replacement", kilograms = 75.4, hour = 18)
        val storedEvidence = mapOf(date to setOf(candidate.evidence()))
        val originalMonitor = WeightChangeMonitor("before-removals", zone.id, mapOf(date to trackedId), storedEvidence)
        val original = HealthQueueState(nextSequence = 2L, weightMonitor = originalMonitor)
        val originalBytes = encodeHealthQueueState(original)
        val requested = mutableListOf<String>()
        client.overrides.getChanges = Stub { cursor ->
            requested += cursor
            when (cursor) {
                "before-removals" -> ChangesResponse(listOf(DeletionChange(trackedId)), "candidate-deletion", true, false)
                "candidate-deletion" -> ChangesResponse(listOf(DeletionChange(candidate.metadata.id)), "after-removals", true, false)
                else -> error("A resolved deletion must not inspect another page.")
            }
        }
        val window = checkNotNull(date.reportingDay(zone))
        val reads = mutableListOf<TimeRangeFilter>()
        client.overrides.readRecords = Stub { request ->
            reads += request.timeRangeFilter
            ReadRecordsResponse(emptyList<WeightRecord>(), null)
        }

        val review = inspectWeightChanges(client, zone, originalMonitor, clock) as WeightCorrectionResult.Review
        assertEquals(listOf("before-removals", "candidate-deletion"), requested)
        assertTrue(reads.isNotEmpty())
        assertTrue(reads.all { it == TimeRangeFilter.between(window.dayStart, window.dayEnd) })
        assertEquals("after-removals", review.token)
        assertEquals(mapOf(date to DailyTotals(clearWeight = true)), review.days)
        assertEquals(emptyMap<LocalDate, Set<WeightEvidence>>(), review.deferredWeightEvidence)
        assertEquals(originalBytes, encodeHealthQueueState(original))
        assertNull(original.pending)

        client.overrides.getChanges = stub { error("Approval must keep the reviewed cursor.") }
        reads.clear()
        val staged = checkNotNull(original.stageReviewedWeightCorrection(client, zone, review, clock) { true })
        assertEquals(listOf(TimeRangeFilter.between(window.dayStart, window.dayEnd)), reads)
        val reopened = decodeHealthQueueState(encodeHealthQueueState(staged))
        val batch = checkNotNull(reopened.pending)
        assertEquals(staged.pending, batch)
        assertEquals(originalMonitor, reopened.weightMonitor)
        assertEquals("after-removals", batch.nextWeightToken)
        assertEquals(emptyMap<LocalDate, Set<WeightEvidence>>(), batch.nextWeightEvidence)
        val day = JSONObject(batch.body).getJSONObject("days").getJSONObject(date.toString())
        assertEquals(JSONObject.NULL, day.getJSONObject("health").get("weightKg"))
        assertFalse(batch.body.contains(trackedId))
        assertFalse(batch.body.contains(candidate.metadata.id))

        val pendingBytes = encodeHealthQueueState(reopened)
        assertThrows(IllegalStateException::class.java) {
            reopened.recordResult(HealthBatchResult.Accepted(3L, 1))
        }
        assertEquals(pendingBytes, encodeHealthQueueState(reopened))
        val accepted = reopened.recordResult(HealthBatchResult.Accepted(2L, 1))
        assertNull(accepted.pending)
        assertEquals(3L, accepted.nextSequence)
        assertEquals(WeightChangeMonitor("after-removals", zone.id), accepted.weightMonitor)
    }

    @Test
    fun anUncertainContinuationDoesNotExposeADeletionOrReplaceTheOriginalCursor() = runBlocking {
        val client = client()
        val trackedId = "tracked-deletion"
        val candidate = weight("hidden-replacement", hour = 18)
        val candidateDeletion = DeletionChange(candidate.metadata.id)
        val monitor = WeightChangeMonitor("before-removals", zone.id, mapOf(date to trackedId),
            mapOf(date to setOf(candidate.evidence())))
        val original = HealthQueueState(weightMonitor = monitor)
        val originalBytes = encodeHealthQueueState(original)
        val continuations = mapOf<String, () -> ChangesResponse>(
            "still hidden" to { ChangesResponse(emptyList(), "end", false, false) },
            "repeated terminal cursor" to { ChangesResponse(listOf(candidateDeletion), "next-page", false, false) },
            "expired cursor" to { ChangesResponse(listOf(candidateDeletion), "end", false, true) },
            "rejected cursor" to { throw IllegalArgumentException("The provider rejected the cursor.") },
            "failed provider" to { throw IOException("The provider did not return this page.") },
            "contradictory positive" to {
                ChangesResponse(listOf(candidateDeletion, UpsertionChange(weight(trackedId))), "end", false, false)
            },
        )
        client.overrides.readRecords = stub(ReadRecordsResponse(emptyList<WeightRecord>(), null))
        for ((fixture, continuation) in continuations) {
            val requested = mutableListOf<String>()
            client.overrides.getChanges = Stub { cursor ->
                requested += cursor
                when (cursor) {
                    monitor.token -> ChangesResponse(listOf(DeletionChange(trackedId)), "next-page", true, false)
                    "next-page" -> continuation()
                    else -> error("An invalid continuation must stop the review.")
                }
            }
            assertEquals(fixture, WeightCorrectionResult.ChangedDuringReview, inspectWeightChanges(client, zone, monitor, clock))
            assertEquals(listOf(monitor.token, "next-page"), requested)
            assertEquals(originalBytes, encodeHealthQueueState(original))
            assertNull(original.pending)
        }
        client.overrides.getChanges = Stub { cursor ->
            if (cursor == monitor.token) ChangesResponse(listOf(DeletionChange(trackedId)), "next-page", true, false)
            else throw SecurityException("The provider revoked Weight access.")
        }
        assertEquals(WeightCorrectionResult.NeedWeightAccess, inspectWeightChanges(client, zone, monitor, clock))
        assertEquals(originalBytes, encodeHealthQueueState(original))
    }

    @Test
    fun unresolvedDeletionReadsAtMostFourPagesWithoutSavingPartialEvidence() = runBlocking {
        val client = client()
        val trackedId = "tracked-deletion"
        val candidate = weight("hidden-replacement", hour = 18)
        val monitor = WeightChangeMonitor("page-0", zone.id, mapOf(date to trackedId), mapOf(date to setOf(candidate.evidence())))
        val original = HealthQueueState(weightMonitor = monitor)
        val originalBytes = encodeHealthQueueState(original)
        val requested = mutableListOf<String>()
        client.overrides.readRecords = stub(ReadRecordsResponse(emptyList<WeightRecord>(), null))
        client.overrides.getChanges = Stub { cursor ->
            requested += cursor
            val page = cursor.removePrefix("page-").toInt()
            when (page) {
                0 -> ChangesResponse(listOf(DeletionChange(trackedId)), "page-1", true, false)
                in 1..3 -> ChangesResponse(emptyList(), "page-${page + 1}", true, false)
                else -> error("The bounded review must not consume a fifth page.")
            }
        }

        assertEquals(WeightCorrectionResult.ChangedDuringReview, inspectWeightChanges(client, zone, monitor, clock))
        assertEquals(listOf("page-0", "page-1", "page-2", "page-3"), requested)
        assertEquals(originalBytes, encodeHealthQueueState(original))
        assertNull(original.pending)
    }

    @Test
    fun hiddenPositiveEvidenceForATenDayOldReadingSurvivesEmptyPagesAndQueueReopen() = runBlocking {
        val client = client()
        val olderDay = LocalDate.now(clock).minusDays(10)
        val original = weight("synced-old-reading", day = olderDay, kilograms = 76.0)
        val later = weight("newly-visible-reading", day = olderDay, kilograms = 75.4, hour = 18)
        val expected = mapOf(olderDay to setOf(later.evidence()))
        val monitor = WeightChangeMonitor("before", zone.id, mapOf(olderDay to original.metadata.id))
        client.overrides.getChanges = stub(ChangesResponse(listOf(UpsertionChange(later)), "after-insert", true, false))
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(original), null))
        val deferred = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Continue
        assertEquals("after-insert", deferred.token)
        assertEquals(expected, deferred.deferredWeightEvidence)

        val state = HealthQueueState(weightMonitor = monitor.copy(token = deferred.token,
            deferredWeightEvidence = deferred.deferredWeightEvidence))
        val reopened = decodeHealthQueueState(encodeHealthQueueState(state))
        assertEquals(state, reopened)
        val persisted = checkNotNull(reopened.weightMonitor)
        client.overrides.getChanges = Stub { cursor ->
            assertEquals("after-insert", cursor)
            ChangesResponse(emptyList(), "still-hidden", false, false)
        }
        client.overrides.readRecords = stub(ReadRecordsResponse(emptyList<WeightRecord>(), null))
        val empty = inspectWeightChanges(client, zone, persisted, clock) as WeightCorrectionResult.Continue
        assertEquals(expected, empty.deferredWeightEvidence)

        val waiting = reopened.copy(weightMonitor = persisted.copy(token = empty.token,
            deferredWeightEvidence = empty.deferredWeightEvidence))
        val reopenedAgain = decodeHealthQueueState(encodeHealthQueueState(waiting))
        client.overrides.getChanges = Stub { cursor ->
            assertEquals("still-hidden", cursor)
            ChangesResponse(emptyList(), "visible", false, false)
        }
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(later), null))
        val review = inspectWeightChanges(client, zone, checkNotNull(reopenedAgain.weightMonitor), clock)
            as WeightCorrectionResult.Review
        assertEquals("visible", review.token)
        assertEquals(mapOf(olderDay to DailyTotals(weightKg = 75.4, weightSourceId = later.metadata.id)), review.days)
        assertFalse(review.requiresHistory)
        assertNull(reopenedAgain.pending)
    }

    @Test
    fun deferredPositiveEvidenceUsesTheNativeMeasurementModificationAndIdOrder() = runBlocking {
        val client = client()
        val measured = clock.instant().minusSeconds(1)
        val original = weight("m-live-source", hour = 12, modifiedAt = measured)
        val monitor = WeightChangeMonitor("before", zone.id, mapOf(date to original.metadata.id))
        val candidates = listOf(
            weight("z-earlier-measurement", hour = 11) to false,
            weight("a-later-measurement", hour = 13, modifiedAt = measured.minusSeconds(1)) to true,
            weight("z-earlier-edit", hour = 12, modifiedAt = measured.minusSeconds(1)) to false,
            weight("a-later-edit", hour = 12) to true,
            weight("a-earlier-id", hour = 12, modifiedAt = measured) to false,
            weight("z-later-id", hour = 12, modifiedAt = measured) to true,
        )
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(original), null))
        for ((candidate, couldWin) in candidates) {
            client.overrides.getChanges = stub(ChangesResponse(listOf(UpsertionChange(candidate)), "after", false, false))
            val result = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Continue
            val expected = if (couldWin) mapOf(date to setOf(candidate.evidence())) else emptyMap()
            assertEquals(candidate.metadata.id, expected, result.deferredWeightEvidence)
        }
    }

    @Test
    fun aStaleRevisionOfTheTrackedIdDoesNotConsumeAnEditMovingEarlierWithinTheSameDate() = runBlocking {
        val client = client()
        val original = weight("tracked", kilograms = 76.0, hour = 18, modifiedAt = clock.instant().minusSeconds(1))
        val edited = weight("tracked", kilograms = 75.4, hour = 12)
        val monitor = WeightChangeMonitor("before", zone.id, mapOf(date to original.metadata.id))
        client.overrides.getChanges = stub(ChangesResponse(listOf(UpsertionChange(edited)), "edited", false, false))
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(original), null))
        val deferred = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Continue
        assertEquals(mapOf(date to setOf(edited.evidence())), deferred.deferredWeightEvidence)

        val saved = monitor.copy(token = deferred.token, deferredWeightEvidence = deferred.deferredWeightEvidence)
        client.overrides.getChanges = stub(ChangesResponse(emptyList(), "visible", false, false))
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(edited), null))
        val visible = inspectWeightChanges(client, zone, saved, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 75.4, weightSourceId = edited.metadata.id)), visible.days)
        assertEquals(emptyMap<LocalDate, Set<WeightEvidence>>(), visible.deferredWeightEvidence)
    }

    @Test
    fun approvingAnOlderCorrectionKeepsDifferentHiddenEvidenceOnlyAfterTheExactReceipt() = runBlocking {
        val client = client()
        val olderDay = date.minusDays(1)
        val older = weight("confirmed-older-replacement", day = olderDay, kilograms = 74.4, hour = 18)
        val original = weight("synced-later-day", kilograms = 76.0)
        val later = weight("hidden-later-day", kilograms = 75.4, hour = 18)
        val expected = mapOf(date to setOf(later.evidence()))
        val monitor = WeightChangeMonitor("before", zone.id,
            mapOf(olderDay to "synced-older-day", date to original.metadata.id))
        val before = HealthQueueState(nextSequence = 2L, weightMonitor = monitor)
        client.overrides.getChanges = stub(ChangesResponse(listOf(UpsertionChange(older), UpsertionChange(later)),
            "after-mixed", true, false))
        val olderWindow = checkNotNull(olderDay.reportingDay(zone))
        val newerWindow = checkNotNull(date.reportingDay(zone))
        client.overrides.readRecords = Stub { request ->
            val reading = when (request.timeRangeFilter.startTime) {
                olderWindow.dayStart -> older
                newerWindow.dayStart -> original
                else -> error("A correction read used an untracked date.")
            }
            ReadRecordsResponse(listOf(reading), null)
        }
        val review = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(olderDay to DailyTotals(weightKg = 74.4, weightSourceId = older.metadata.id)), review.days)
        assertEquals(expected, review.deferredWeightEvidence)

        client.overrides.getChanges = stub { error("An approved batch uses its reviewed cursor.") }
        client.overrides.readRecords = Stub { request ->
            assertEquals(olderWindow.dayStart, request.timeRangeFilter.startTime)
            ReadRecordsResponse(listOf(older), null)
        }
        val staged = checkNotNull(before.stageReviewedWeightCorrection(client, zone, review, clock) { true })
        val frozen = decodeHealthQueueState(encodeHealthQueueState(staged))
        val batch = checkNotNull(frozen.pending)
        assertEquals(staged.pending, batch)
        assertEquals(monitor, frozen.weightMonitor)
        assertEquals(expected, batch.nextWeightEvidence)
        val days = JSONObject(batch.body).getJSONObject("days")
        assertEquals(setOf(olderDay.toString()), days.keys().asSequence().toSet())
        assertFalse(batch.body.contains(older.metadata.id))
        assertFalse(batch.body.contains(later.metadata.id))
        val conflict = frozen.recordResult(HealthBatchResult.Conflict(3L))
        assertEquals(batch, conflict.pending)
        assertEquals(monitor, conflict.weightMonitor)
        assertThrows(IllegalStateException::class.java) {
            frozen.recordResult(HealthBatchResult.Accepted(3L, 1))
        }

        val accepted = frozen.recordResult(HealthBatchResult.Accepted(2L, 1))
        val reopened = decodeHealthQueueState(encodeHealthQueueState(accepted))
        val confirmed = checkNotNull(reopened.weightMonitor)
        assertNull(reopened.pending)
        assertEquals("after-mixed", confirmed.token)
        assertEquals(mapOf(olderDay to older.metadata.id, date to original.metadata.id), confirmed.sourceIds)
        assertEquals(expected, confirmed.deferredWeightEvidence)
        client.overrides.getChanges = stub(ChangesResponse(emptyList(), "after-visible", false, false))
        client.overrides.readRecords = Stub { request ->
            assertEquals(newerWindow.dayStart, request.timeRangeFilter.startTime)
            ReadRecordsResponse(listOf(later), null)
        }
        val next = inspectWeightChanges(client, zone, confirmed, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 75.4, weightSourceId = later.metadata.id)), next.days)
    }

    @Test
    fun exceedingTheDeferredEvidenceLimitKeepsTheOriginalCursor() = runBlocking {
        val client = client()
        val original = weight("live-original")
        val monitor = WeightChangeMonitor("before", zone.id, mapOf(date to original.metadata.id))
        val candidates = (1..MAX_DEFERRED_WEIGHT_EVIDENCE).map { weight("potential-winner-$it", hour = 18) }
        client.overrides.getChanges = stub(ChangesResponse(candidates.map(::UpsertionChange), "at-limit", true, false))
        client.overrides.readRecords = stub(ReadRecordsResponse(listOf(original), null))
        val boundary = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Continue
        assertEquals(mapOf(date to candidates.map { it.evidence() }.toSet()), boundary.deferredWeightEvidence)
        val waiting = HealthQueueState(weightMonitor = monitor.copy(token = boundary.token,
            deferredWeightEvidence = boundary.deferredWeightEvidence))
        val originalState = encodeHealthQueueState(waiting)
        val restored = decodeHealthQueueState(originalState)
        val extra = weight("extra-winner", hour = 18)
        client.overrides.getChanges = Stub { cursor ->
            assertEquals("at-limit", cursor)
            ChangesResponse(listOf(UpsertionChange(extra)), "would-lose-evidence", false, false)
        }
        assertEquals(WeightCorrectionResult.ChangedDuringReview,
            inspectWeightChanges(client, zone, checkNotNull(restored.weightMonitor), clock))
        assertEquals(originalState, encodeHealthQueueState(restored))
        assertNull(restored.pending)

        client.overrides.getChanges = Stub { cursor ->
            assertEquals("at-limit", cursor)
            ChangesResponse(listOf(UpsertionChange(extra), DeletionChange(candidates.first().metadata.id)), "fits-again", false, false)
        }
        val resumed = inspectWeightChanges(client, zone, checkNotNull(restored.weightMonitor), clock)
            as WeightCorrectionResult.Continue
        val remaining = candidates.drop(1).map { it.evidence() }.toSet() + extra.evidence()
        assertEquals("fits-again", resumed.token)
        assertEquals(mapOf(date to remaining), resumed.deferredWeightEvidence)
    }

    @Test
    fun legacyPendingBytesKeepTheirKeyAndCursorWithoutEitherDeferredField() {
        val key = "10000000-0000-4000-8000-000000000001"
        val body = """{ "sequence": 1, "timezone": "UTC", "days": { "$date": { "health": { "weightKg": 71.9 } } } }"""
        val originalId = "original-legacy-source"
        val replacementId = "replacement-legacy-source"
        val originalToken = "legacy-cursor"
        for (nextToken in listOf(null, "legacy-correction-cursor")) {
            val legacyPending = JSONObject().put("sequence", 1).put("key", key).put("body", body)
                .put("weightSources", JSONObject().put(date.toString(), replacementId))
            if (nextToken != null) legacyPending.put("nextWeightToken", nextToken)
            val legacyMonitor = JSONObject().put("token", originalToken).put("zoneId", zone.id)
                .put("sourceIds", JSONObject().put(date.toString(), originalId))
            val original = JSONObject().put("nextSequence", 1).put("pending", legacyPending)
                .put("weightMonitor", legacyMonitor).toString()

            val saved = decodeHealthQueueState(original)
            val reencoded = encodeHealthQueueState(saved)
            val fields = JSONObject(reencoded)
            val pendingFields = fields.getJSONObject("pending")
            val monitorFields = fields.getJSONObject("weightMonitor")
            assertFalse(pendingFields.has("nextWeightEvidence"))
            assertFalse(monitorFields.has("deferredWeightEvidence"))
            assertEquals(body, pendingFields.getString("body"))
            assertEquals(key, pendingFields.getString("key"))
            assertEquals(originalToken, monitorFields.getString("token"))
            assertEquals(saved, decodeHealthQueueState(reencoded))

            val accepted = saved.recordResult(HealthBatchResult.Accepted(1L, 1))
            assertNull(accepted.pending)
            assertEquals(2L, accepted.nextSequence)
            assertEquals(WeightChangeMonitor(nextToken ?: originalToken, zone.id, mapOf(date to replacementId)),
                accepted.weightMonitor)
        }
    }

    @Test
    fun anOlderUnchangedDateDoesNotExpandTheApprovalScopeForARecentReplacement() = runBlocking {
        val access = FakePermissionController(grantAll = false)
        access.grantPermissions(setOf(ReviewedMetric.WEIGHT.readPermission, PERMISSION_READ_HEALTH_DATA_HISTORY))
        val fake = FakeHealthConnectClient(permissionController = access, clock = clock)
        val client = object : HealthConnectClient by fake {
            override val features = object : HealthConnectFeatures {
                override fun getFeatureStatus(feature: Int): Int {
                    assertEquals(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_HISTORY, feature)
                    return HealthConnectFeatures.FEATURE_STATUS_AVAILABLE
                }
            }
        }
        val older = date.minusDays(40)
        val original = weight("original-older", day = older)
        val newer = weight("new-on-recent-date", kilograms = 71.9)
        val monitored = WeightChangeMonitor("before", zone.id,
            mapOf(older to original.metadata.id, date to "original-recent"))
        fake.overrides.getChanges = stub(ChangesResponse(listOf(
            UpsertionChange(weight("superseded", day = older)), UpsertionChange(newer),
        ), "after", false, false))
        val olderWindow = checkNotNull(older.reportingDay(zone))
        val readWindows = mutableListOf<Instant?>()
        fake.overrides.readRecords = Stub { actual ->
            val start = actual.timeRangeFilter.startTime
            readWindows += start
            ReadRecordsResponse(listOf(if (start == olderWindow.dayStart) original else newer), null)
        }
        val preview = inspectWeightChanges(client, zone, monitored, clock) as WeightCorrectionResult.Review
        assertEquals(mapOf(date to DailyTotals(weightKg = 71.9, weightSourceId = newer.metadata.id)), preview.days)
        assertFalse(preview.requiresHistory)
        assertEquals(listOf(olderWindow.dayStart, date.reportingDay(zone)?.dayStart), readWindows)

        access.revokePermission(PERMISSION_READ_HEALTH_DATA_HISTORY)
        readWindows.clear()
        val state = HealthQueueState(weightMonitor = monitored)
        val staged = checkNotNull(state.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        assertEquals(listOf(date.reportingDay(zone)?.dayStart), readWindows)
        assertEquals(setOf(ReviewedMetric.WEIGHT.readPermission), staged.pending?.coverage(zone)?.requiredPermissions())
    }

    @Test
    fun approvalRejectsANewerValueReplacementOrMissingTrackedRowForTheWholeReview() = runBlocking {
        val client = client()
        val source = "native-edited-weight"
        val priorDate = date.minusDays(1)
        val priorSource = "native-first-weight"
        val before = HealthQueueState(weightMonitor = WeightChangeMonitor("before", zone.id,
            linkedMapOf(priorDate to priorSource, date to source)))
        val preview = WeightCorrectionResult.Review("after", linkedMapOf(
            priorDate to DailyTotals(weightKg = 76.0, weightSourceId = priorSource),
            date to DailyTotals(weightKg = 74.0, weightSourceId = source),
        ), requiresHistory = false)
        val encodedBefore = encodeHealthQueueState(before)
        val priorDay = checkNotNull(priorDate.reportingDay(zone))
        client.overrides.getChanges = stub { error("Approval must never replace the reviewed changes cursor.") }

        for (latest in listOf(
            listOf(weight(source, kilograms = 73.0)),
            listOf(weight("native-other-weight", kilograms = 74.0)),
            emptyList(),
        )) {
            var reads = 0
            client.overrides.readRecords = Stub { request ->
                reads += 1
                val records = if (request.timeRangeFilter.startTime == priorDay.dayStart) {
                    listOf(weight(priorSource, priorDate))
                } else {
                    latest
                }
                ReadRecordsResponse(records, null)
            }
            assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
            assertEquals(2, reads)
            assertEquals(encodedBefore, encodeHealthQueueState(before))
        }
    }

    @Test
    fun approvalFailsClosedWhenAccessVisibilityOrHistoryWindowChanges() = runBlocking {
        val permission = ReviewedMetric.WEIGHT.readPermission
        val access = FakePermissionController(grantAll = false)
        val client = FakeHealthConnectClient(permissionController = access, clock = clock)
        val source = "native-tracked-weight"
        val before = HealthQueueState(weightMonitor = WeightChangeMonitor("before", zone.id, mapOf(date to source)))
        val preview = WeightCorrectionResult.Review("after", mapOf(
            date to DailyTotals(weightKg = 76.0, weightSourceId = source),
        ), requiresHistory = false)
        val encodedBefore = encodeHealthQueueState(before)

        client.overrides.readRecords = stub { error("No read outside the reviewed foreground and Health scope.") }
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        access.grantPermission(permission)
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { false })
        val agedOut = Clock.fixed(Instant.parse("2026-12-24T09:00:00Z"), zone)
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, agedOut) { true })

        var foreground = true
        client.overrides.readRecords = Stub {
            foreground = false
            ReadRecordsResponse(listOf(weight(source)), null)
        }
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { foreground })
        client.overrides.readRecords = Stub {
            access.revokePermission(permission)
            ReadRecordsResponse(listOf(weight(source)), null)
        }
        assertNull(before.stageReviewedWeightCorrection(client, zone, preview, clock) { true })
        access.grantPermission(permission)
        client.overrides.readRecords = stub { throw SecurityException("Health Connect access interrupted") }
        assertTrue(runCatching { before.stageReviewedWeightCorrection(client, zone, preview, clock) { true } }
            .exceptionOrNull() is SecurityException)
        assertEquals(encodedBefore, encodeHealthQueueState(before))
    }

    @Test
    fun aMoveDoesNotClearTheOldDateOrDiscardAnotherTrackedDateForTheSameId() = runBlocking {
        val client = client()
        val source = "native-moved-weight"
        val newDate = date.plusDays(1)
        val update = UpsertionChange(weight(source, day = newDate, kilograms = 72.0))
        val earlierInsertion = UpsertionChange(weight(source, modifiedAt = clock.instant().minusSeconds(1)))
        client.overrides.getChanges = stub(ChangesResponse(listOf(update, earlierInsertion), "after-move", true, false))
        client.overrides.readRecords = stub { error("Do not reread or clear the source date from a move.") }
        val previousDateOnly = WeightChangeMonitor("before-move", zone.id, mapOf(date to source))
        assertEquals(WeightCorrectionResult.Continue("after-move", hasMore = true, hasMovedWeights = true),
            inspectWeightChanges(client, zone, previousDateOnly, clock))

        // Regular uploads may already have tracked this id on both dates.
        val both = previousDateOnly.copy(sourceIds = mapOf(date to source, newDate to source))
        val newWindow = checkNotNull(newDate.reportingDay(zone))
        client.overrides.readRecords = Stub { actual ->
            assertEquals(TimeRangeFilter.between(newWindow.dayStart, newWindow.dayEnd), actual.timeRangeFilter)
            ReadRecordsResponse(listOf(weight(source, day = newDate, kilograms = 72.0)), null)
        }
        val preview = inspectWeightChanges(client, zone, both, clock) as WeightCorrectionResult.Review
        assertTrue(preview.hasMovedWeights)
        assertEquals(mapOf(newDate to DailyTotals(weightKg = 72.0, weightSourceId = source)), preview.days)
        val approved = HealthQueueState(weightMonitor = both)
            .queueReport(zone, preview.days, nextWeightToken = preview.token)
            .recordResult(HealthBatchResult.Accepted(sequence = 1L, daysUpdated = 1))
        assertEquals(both.copy(token = "after-move"), approved.weightMonitor)
    }

    @Test
    fun aSameDateEditWithoutItsTrackedLiveRecordPausesTheWholePage() = runBlocking {
        val client = client()
        val editId = "native-unverified-edit"
        val deletedId = "native-deleted-neighbor"
        val deletedDate = date.minusDays(1)
        val monitor = WeightChangeMonitor("before-mixed", zone.id, linkedMapOf(deletedDate to deletedId, date to editId))
        val original = HealthQueueState(weightMonitor = monitor)
        val before = encodeHealthQueueState(original)
        client.overrides.getChanges = stub(ChangesResponse(
            listOf(DeletionChange(deletedId), UpsertionChange(weight(editId))), "after-mixed", true, false,
        ))
        val deletedWindow = checkNotNull(deletedDate.reportingDay(zone))
        val editedWindow = checkNotNull(date.reportingDay(zone))
        for (latest in listOf(emptyList(), listOf(weight("another-native-id", kilograms = 74.0)))) {
            val windows = mutableListOf<TimeRangeFilter>()
            client.overrides.readRecords = Stub { actual ->
                windows += actual.timeRangeFilter
                ReadRecordsResponse(if (windows.size == 1) emptyList() else latest, null)
            }
            assertEquals(WeightCorrectionResult.ChangedDuringReview, inspectWeightChanges(client, zone, monitor, clock))
            assertEquals(listOf(
                TimeRangeFilter.between(deletedWindow.dayStart, deletedWindow.dayEnd),
                TimeRangeFilter.between(editedWindow.dayStart, editedWindow.dayEnd),
            ), windows)
            assertEquals(before, encodeHealthQueueState(original))
            assertNull(original.pending)
        }
    }

    @Test
    fun aHistoricalSameDateEditRequiresOlderDataAccess() = runBlocking {
        val client = client()
        val earlier = date.minusYears(1)
        val source = "native-older-edit"
        val monitor = WeightChangeMonitor("before-old-edit", zone.id, mapOf(earlier to source))
        client.overrides.getChanges = stub(ChangesResponse(
            listOf(UpsertionChange(weight(source, day = earlier))), "after-old-edit", false, false,
        ))
        client.overrides.readRecords = stub { error("No historical reread before the history grant.") }
        assertEquals(WeightCorrectionResult.NeedHistoryAccess, inspectWeightChanges(client, zone, monitor, clock))
    }

    @Test
    fun missingRowsAndUntrackedEventsNeverCreateACorrection() = runBlocking {
        val client = client()
        val unrelated = insert(client)
        val monitor = WeightChangeMonitor(startWeightTracking(client), zone.id, mapOf(date to "previously-seen-id"))
        client.deleteRecords(WeightRecord::class, listOf(unrelated), emptyList())
        client.overrides.readRecords = stub { error("No tracked deletion means no reread") }
        val result = inspectWeightChanges(client, zone, monitor, clock)
        assertTrue(result is WeightCorrectionResult.Continue)
        assertEquals(mapOf(date to "previously-seen-id"), monitor.sourceIds)
    }

    @Test
    fun olderDeletionRequiresCompleteAccessAndExpiredCursorOnlyRestartsTracking() = runBlocking {
        val client = client()
        val earlier = date.minusYears(1)
        val source = insert(client, earlier)
        val token = startWeightTracking(client)
        client.deleteRecords(WeightRecord::class, listOf(source), emptyList())
        val monitor = WeightChangeMonitor(token, zone.id, mapOf(earlier to source))
        assertEquals(WeightCorrectionResult.NeedHistoryAccess, inspectWeightChanges(client, zone, monitor, clock))

        client.overrides.getChanges = stub(ChangesResponse(emptyList(), "expired", false, true))
        val restarted = inspectWeightChanges(client, zone, monitor, clock) as WeightCorrectionResult.Continue
        assertTrue(restarted.expired)
        assertEquals(mapOf(earlier to source), monitor.copy(token = restarted.token).sourceIds)

        val denied = FakeHealthConnectClient(permissionController = FakePermissionController(grantAll = false))
        denied.overrides.getChanges = stub { error("Denied weight must not inspect changes") }
        assertEquals(WeightCorrectionResult.NeedWeightAccess, inspectWeightChanges(denied, zone, monitor, clock))
    }

    @Test
    fun onlyAConfirmedUploadTracksItsSourceAndChangingTimezoneDropsTheOldScope() {
        val initial = HealthQueueState(weightMonitor = WeightChangeMonitor("start-token", zone.id))
        val values = mapOf(date to DailyTotals(weightKg = 77.0, weightSourceId = "native-id"))
        val sent = initial.queueReport(zone, values)
        assertEquals(emptyMap<LocalDate, String>(), sent.weightMonitor?.sourceIds)
        val received = sent.confirmReceipt(1)
        assertEquals(mapOf(date to "native-id"), received.weightMonitor?.sourceIds)
        assertNull(received.queueReport(ZoneId.of("Europe/Rome"), values).weightMonitor)
        assertThrows(IllegalArgumentException::class.java) {
            HealthQueueState().queueReport(zone, mapOf(date to DailyTotals(clearWeight = true)))
        }
        assertThrows(IllegalStateException::class.java) {
            initial.queueReport(zone, mapOf(date to DailyTotals(clearWeight = true)),
                automaticConsentId = "10000000-0000-4000-8000-000000000001", nextWeightToken = "fake-proof")
        }
    }

    private fun weight(
        source: String, day: LocalDate = date, kilograms: Double = 76.0, modifiedAt: Instant = clock.instant(),
        origin: String = "org.fixture.scale", hour: Int = 8,
    ): WeightRecord = WeightRecord(day.atTime(hour, 0).atZone(zone).toInstant(), null, Mass.kilograms(kilograms),
        Metadata.manualEntry().populatedWithTestValues(source, DataOrigin(origin), modifiedAt))

    private fun WeightRecord.evidence(): WeightEvidence = WeightEvidence(metadata.id, time, metadata.lastModifiedTime)

    private fun client(): FakeHealthConnectClient {
        val permission = FakePermissionController(grantAll = false)
        permission.grantPermission(ReviewedMetric.WEIGHT.readPermission)
        return FakeHealthConnectClient(permissionController = permission, clock = clock)
    }

    private suspend fun insert(
        client: FakeHealthConnectClient, day: LocalDate = date, kilograms: Double = 76.0, hour: Int = 8,
    ): String =
        client.insertRecords(listOf(WeightRecord(day.atTime(hour, 0).atZone(zone).toInstant(), null,
            Mass.kilograms(kilograms), Metadata.manualEntry()))).recordIdsList.single()
}
