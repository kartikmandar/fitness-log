import Darwin
import Foundation
import HealthKit

// Host-side tests. Build with Sources/HealthOutbox.swift and Sources/HealthTotals.swift.
struct HealthOutboxTests {
    let scratch = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
    private let origin = URL(string: "https://fitness.example.test")!
    private let deviceID = String(repeating: "d", count: 22)
    private let day = "2026-02-01"

    private enum HistoryFixtureError: Error { case temporaryReadFailure, inactive }

    private func testDirectory() -> URL {
        scratch.appendingPathComponent(UUID().uuidString, isDirectory: true)
    }

    private func totals(_ steps: Int) -> [String: DailyHealthTotal] {
        [day: DailyHealthTotal(steps: steps, sleepMinutes: nil, health: nil)]
    }

    private func receipt(_ sequence: String? = nil, daysUpdated: String = "0",
                         lastSync: String = "2026-02-01T10:00:00.123Z") -> Data {
        let version = sequence.map { "\"sequence\":\($0)," } ?? ""
        let timestamp = String(decoding: try! JSONEncoder().encode(lastSync), as: UTF8.self)
        return Data("{\(version)\"lastSync\":\(timestamp),\"daysUpdated\":\(daysUpdated)}".utf8)
    }

    private func acknowledge(_ batch: HealthOutbox.Batch, in queue: HealthOutbox) throws {
        try queue.acknowledge(batch, receipt: receipt(String(batch.sequence)))
    }

    func testRecognizesOnlyAnExactDeviceBearer() throws {
        let secret = String(repeating: "s", count: 43)
        let bearer = "h1_\(deviceID).\(secret)"
        try expectEqual(HealthOutbox.deviceID(in: bearer), deviceID)
        try expectNil(HealthOutbox.deviceID(in: secret))
        try expectNil(HealthOutbox.deviceID(in: "h1_legacy-key"))
        try expectNil(HealthOutbox.deviceID(in: bearer + "\n"))
        try expectNil(HealthOutbox.deviceID(in: " " + bearer))
        try expectNil(HealthOutbox.deviceID(in: bearer + "s"))
    }

    func testExactReplayAndSequenceAdvanceAfterAcknowledgement() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectNil(try queue.pending())
        let first = try require(queue.enqueue(totals(120), timeZoneIdentifier: "UTC"))
        try expectEqual(first.sequence, 1)

        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.pending(), first)
        try expectThrows(try reopened.enqueue(totals(180), timeZoneIdentifier: "UTC"))
        let wrongBatch = HealthOutbox.Batch(sequence: first.sequence, idempotencyKey: UUID().uuidString, body: first.body)
        try expectThrows(try acknowledge(wrongBatch, in: reopened))
        try expectEqual(try reopened.pending(), first)

        try acknowledge(first, in: reopened)
        try expectNil(try queue.pending())
        let next = try require(queue.enqueue(totals(180), timeZoneIdentifier: "Asia/Kathmandu"))
        try expectEqual(next.sequence, 2)
        try expectNotEqual(next.idempotencyKey, first.idempotencyKey)
        try expectEqual(try reopened.pending(), next)
    }

    private func timeZoneRejection(_ batch: HealthOutbox.Batch, zone: String = "US/Eastern",
                                   sequence: String? = nil, status: Int = 400,
                                   contentType: String = "application/json",
                                   endpointMatches: Bool = true, extra: String = "") -> HealthTimeZoneRejection? {
        let endpoint = origin.appending(path: "api/v1/health/batches")
        let response = HTTPURLResponse(url: endpointMatches ? endpoint : origin, statusCode: status,
            httpVersion: nil, headerFields: ["Content-Type": contentType])!
        let expected = sequence ?? String(batch.sequence)
        let body = Data("""
        {"error":"Reporting zone changed","code":"health_reporting_timezone_changed","reportingTimezone":"\(zone)","expectedSequence":\(expected)\(extra)}
        """.utf8)
        return HealthTimeZoneRejection.confirm(response: response, body: body, endpoint: endpoint, batch: batch)
    }

    func testTimeZoneRecoveryRequiresExactRejectionAndKeepsDatesAndSequenceAcrossRestart() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let accepted = try require(queue.enqueue(totals(120), timeZoneIdentifier: "UTC"))
        try acknowledge(accepted, in: queue)
        let start = Date(timeIntervalSince1970: 1_767_225_600)
        let end = start.addingTimeInterval(30 * 86_400)
        let oldRun = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let pending = try require(queue.enqueue(totals(180), timeZoneIdentifier: "UTC",
            history: HealthOutbox.HistoryCheckpoint(run: oldRun, nextDate: end, completed: false)))
        let snapshot = try queue.timeZoneReviewSnapshot(generation: "legacy", baseTimeZone: "UTC", legacyCursor: nil)
        try expectEqual(snapshot.expectedSequence, 2)
        try expectEqual(snapshot.pending, pending)
        try expectEqual(snapshot.history.nextDate, start)
        try expectEqual(snapshot.history.savedHistoryDays, [day])
        try expectEqual(snapshot.history.savedWindowEnd, end)

        try expectNil(timeZoneRejection(pending, zone: "UTC"))
        try expectNil(timeZoneRejection(pending, zone: "GMT+0500"))
        try expectNil(timeZoneRejection(pending, zone: "US/Eastern "))
        try expectNil(timeZoneRejection(pending, sequence: "1"))
        try expectNil(timeZoneRejection(pending, sequence: "2.5"))
        try expectNil(timeZoneRejection(pending, sequence: "\"2\""))
        try expectNil(timeZoneRejection(pending, sequence: "true"))
        try expectNil(timeZoneRejection(pending, status: 409))
        try expectNil(timeZoneRejection(pending, contentType: "text/html"))
        try expectNil(timeZoneRejection(pending, endpointMatches: false))
        try expectNil(timeZoneRejection(pending, extra: ",\"unexpected\":true"))
        let proof = try require(timeZoneRejection(pending))
        let differentIdentity = HealthOutbox.Batch(sequence: pending.sequence, idempotencyKey: UUID().uuidString,
                                                    body: pending.body, history: pending.history)
        let wrongProof = try require(timeZoneRejection(differentIdentity))
        try expectThrows(try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: wrongProof))
        try expectThrows(try queue.recoverReportingTimeZone(snapshot, generation: UUID().uuidString, baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof))
        try expectThrows(try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "Etc/UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof))
        try expectThrows(try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: nil))
        try expectThrows(try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "America/New_York", rejection: proof))
        try expectEqual(try queue.pending(), pending)
        try expectEqual(try queue.historyCheckpoint(for: oldRun)?.nextDate, start)

        if geteuid() != 0 {
            let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
            let original = try Data(contentsOf: file)
            try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: directory.path)
            defer {
                try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
            }
            do {
                _ = try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "UTC",
                    legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof)
                throw TestFailure(line: #line)
            } catch HealthOutboxError.storageUnavailable {
                try expectEqual(try Data(contentsOf: file), original)
                try expectEqual(try queue.pending(), pending)
                try expectEqual(try queue.effectiveReportingTimeZone(generation: "legacy", baseTimeZone: "UTC").timeZone, "UTC")
            }
        }

        let archived = try queue.recoverReportingTimeZone(snapshot, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof)
        try expectEqual(archived, snapshot.history)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let recovered = try reopened.effectiveReportingTimeZone(generation: "legacy", baseTimeZone: "UTC")
        try expectEqual(recovered.timeZone, "US/Eastern")
        try expectEqual(recovered.history, archived)
        try expectEqual(try reopened.effectiveReportingTimeZone(generation: UUID().uuidString,
                                                                 baseTimeZone: "UTC").timeZone, "UTC")
        try expectNil(try reopened.pending())
        try expectNil(try reopened.historyCheckpoint(for: oldRun))
        let newRun = try reopened.beginHistory(timeZone: "US/Eastern", migrating: start)
        try expectNil(try reopened.historyCheckpoint(for: newRun))
        let rebuilt = try require(reopened.enqueue(totals(240), timeZoneIdentifier: "US/Eastern"))
        try expectEqual(rebuilt.sequence, pending.sequence)
        try expectEqual(rebuilt.reportingTimeZone, "US/Eastern")
        try expectNotEqual(rebuilt.idempotencyKey, pending.idempotencyKey)
    }

    func testTimeZoneRecoveryRejectsStalePendingAfterLostReceiptIsAcknowledged() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let pending = try require(queue.enqueue(totals(180), timeZoneIdentifier: "UTC"))
        let old = try queue.timeZoneReviewSnapshot(generation: "legacy", baseTimeZone: "UTC", legacyCursor: nil)
        let proof = try require(timeZoneRejection(pending))
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let exactRetry = try require(reopened.pending())
        try expectEqual(exactRetry, pending)
        try acknowledge(exactRetry, in: reopened)
        try expectThrows(try reopened.recoverReportingTimeZone(old, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof))
        let fresh = try reopened.timeZoneReviewSnapshot(generation: "legacy", baseTimeZone: "UTC", legacyCursor: nil)
        try expectNil(fresh.pending)
        try expectEqual(fresh.expectedSequence, 2)
        try expectThrows(try reopened.recoverReportingTimeZone(fresh, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: proof))
        _ = try reopened.recoverReportingTimeZone(fresh, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "US/Eastern", rejection: nil)
        let next = try require(reopened.enqueue(totals(240), timeZoneIdentifier: "US/Eastern"))
        try expectEqual(next.sequence, fresh.expectedSequence)
        // A crash after the protected queue write can leave base settings at the old timezone.
        try expectEqual(try reopened.effectiveReportingTimeZone(generation: "legacy", baseTimeZone: "UTC").timeZone,
                        "US/Eastern")
        try expectEqual(try reopened.pending(), next)
    }

    @MainActor
    func testTimeZoneRecoveryNeverReusesAWeightRemovalApprovalInTheNewZone() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let original = UUID()
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        let first = try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
            health: ["weightKg": 72], weightSourceID: original)], timeZoneIdentifier: "UTC"))
        try acknowledge(first, in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let correction = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
            changes: [WeightCorrection(day: day, previousSourceID: original, replacement: nil)])
        let approved = try await queue.weightCorrectionForUpload(.review(correction, confirmedRemovals: true),
            timeZoneIdentifier: "UTC", requireForeground: {}) { _ in nil }
        let review = try queue.timeZoneReviewSnapshot(generation: "legacy", baseTimeZone: "UTC", legacyCursor: nil)
        try expectEqual(review.history.hadPendingWeightCorrection, true)
        try expectEqual(review.pending, approved)
        let proof = try require(timeZoneRejection(approved, zone: "Europe/Rome"))
        _ = try queue.recoverReportingTimeZone(review, generation: "legacy", baseTimeZone: "UTC",
            legacyCursor: nil, newTimeZone: "Europe/Rome", rejection: proof)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.effectiveReportingTimeZone(generation: "legacy", baseTimeZone: "UTC")
            .history?.hadPendingWeightCorrection, true)
        try expectNil(try reopened.weightCheckpoint(timeZone: "UTC"))
        try expectNil(try reopened.weightCheckpoint(timeZone: "Europe/Rome"))
        try await expectAsyncThrows {
            try await reopened.weightCorrectionForUpload(.review(correction, confirmedRemovals: true),
                timeZoneIdentifier: "Europe/Rome", requireForeground: {}) { _ in
                    preconditionFailure("An old-zone approval cannot cause even a new Apple Health read.")
                }
        }
        try expectNil(try reopened.pending())
        let fresh = try require(reopened.enqueue(totals(120), timeZoneIdentifier: "Europe/Rome"))
        try expectEqual(fresh.sequence, approved.sequence)
        try expectEqual(fresh.isWeightCorrection, false)
        try expectNotEqual(fresh.idempotencyKey, approved.idempotencyKey)
    }

    func testSparseHistoryAdvancesItsQueriedEndOnlyWithItsReceipt() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let dates = ISO8601DateFormatter()
        let start = try require(dates.date(from: "2026-02-01T00:00:00Z"))
        let end = try require(dates.date(from: "2026-03-03T00:00:00Z"))
        let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let initial = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let checkpoint = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        let batch = try require(queue.enqueue(totals(120), timeZoneIdentifier: "UTC", history: checkpoint))
        try expectEqual(batch.sequence, 1)
        let envelope = try require(JSONSerialization.jsonObject(with: batch.body) as? [String: Any])
        try expectEqual(Set(envelope.keys), ["sequence", "timezone", "days"])
        let measurements = try require(envelope["days"] as? [String: Any])
        try expectEqual(Set(measurements.keys), [day])

        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.pending(), batch)
        try expectEqual(try reopened.beginHistory(timeZone: "UTC", migrating: end), run)
        try expectEqual(try reopened.historyCheckpoint(for: run), initial)
        var wrong = batch
        wrong.history = initial
        try expectThrows(try acknowledge(wrong, in: reopened))
        try expectEqual(try reopened.pending(), batch)

        try acknowledge(batch, in: reopened)
        let afterReceipt = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectNil(try afterReceipt.pending())
        try expectEqual(try afterReceipt.historyCheckpoint(for: run), checkpoint)
        let next = try require(afterReceipt.enqueue(["2026-03-03": DailyHealthTotal(steps: 320, sleepMinutes: nil, health: nil)],
                                                     timeZoneIdentifier: "UTC"))
        try expectEqual(next.sequence, 2)
        try expectNotEqual(next.idempotencyKey, batch.idempotencyKey)
    }

    func testFreshWorkoutTotalsPreserveExactPreFixReplayAndItsHistoryCheckpoint() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let zone = TimeZone(identifier: "UTC")!
        let calendar = HealthTotals.calendar(in: zone)
        let dayStart = try require(ISO8601DateFormatter().date(from: "2026-02-01T00:00:00Z"))
        let dayEnd = dayStart.addingTimeInterval(86_400)
        let window = DateInterval(start: dayStart, end: dayEnd)
        let workout = HealthTotals.WorkoutReading(interval: DateInterval(start: dayStart.addingTimeInterval(3_600), duration: 1_800),
                                                  activeSeconds: 1_800)
        let preFix = HealthTotals.summarizeWorkouts([workout, workout], window: window, calendar: calendar)
        try expectEqual(preFix[day], ["workoutMinutes": 60, "workoutCount": 2])
        let run = try queue.beginHistory(timeZone: zone.identifier, migrating: dayStart)
        let earlier = HealthOutbox.HistoryCheckpoint(run: run, nextDate: dayStart, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: dayEnd, completed: false)
        let oldBody = [day: DailyHealthTotal(steps: 4_200, sleepMinutes: nil, health: preFix[day])]
        let queued = try require(queue.enqueue(oldBody, timeZoneIdentifier: zone.identifier, history: next))

        let external = UUID().uuidString
        var linked = workout
        linked.identity = try require(HealthTotals.WorkoutIdentity(metadata: [HKMetadataKeyExternalUUID: external], activity: .running))
        let corrected = HealthTotals.summarizeWorkouts([linked, linked], window: window, calendar: calendar)
        try expectEqual(corrected[day], ["workoutMinutes": 30, "workoutCount": 1])
        let fresh = [day: DailyHealthTotal(steps: nil, sleepMinutes: nil, health: corrected[day])]

        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let saved = try require(reopened.pending())
        try expectEqual(saved, queued)
        try expectThrows(try reopened.enqueue(fresh, timeZoneIdentifier: zone.identifier))
        try expectEqual(try reopened.historyCheckpoint(for: run), earlier)
        try expectEqual(try reopened.pending(), queued)
        try reopened.acknowledge(saved, receipt: receipt(String(saved.sequence), daysUpdated: "1"))
        try expectEqual(try reopened.historyCheckpoint(for: run), next)

        let replacement = try require(reopened.enqueue(fresh, timeZoneIdentifier: zone.identifier))
        try expectEqual(replacement.sequence, queued.sequence + 1)
        try expectNotEqual(replacement.idempotencyKey, queued.idempotencyKey)
        let envelope = try require(JSONSerialization.jsonObject(with: replacement.body) as? [String: Any])
        let dates = try require(envelope["days"] as? [String: [String: Any]])
        let fields = try require(dates[day])
        try expectEqual(Set(fields.keys), ["health"])
        try expectEqual(fields["health"] as? [String: Double], corrected[day])
        try expectEqual(String(decoding: replacement.body, as: UTF8.self).contains(external), false)
    }

    func testMalformedReceiptsPreserveSparseHistoryWithItsExactQueuedBytes() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let formatter = ISO8601DateFormatter()
        let start = try require(formatter.date(from: "2026-02-01T00:00:00Z"))
        let end = try require(formatter.date(from: "2026-03-03T00:00:00Z"))
        let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let original = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        var readings = totals(120)
        readings["2026-02-02"] = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: nil)
        let batch = try require(queue.enqueue(readings, timeZoneIdentifier: "UTC", history: next))
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let saved = try Data(contentsOf: file)
        let wrong = [
            receipt("1", daysUpdated: "2"), receipt("1", daysUpdated: "999"), receipt("1", daysUpdated: "-1"),
            receipt("1", daysUpdated: "1.0"), receipt("1", daysUpdated: "1e0"),
            receipt("1", daysUpdated: "true"), receipt("1", daysUpdated: "\"1\""), receipt("1", daysUpdated: "null"),
            receipt("1", lastSync: "invalid"), receipt("1", lastSync: "2026-02-29T10:00:00Z"),
            receipt("0"), receipt("2"), receipt("1.0"), receipt("1e0"), receipt("true"), receipt("null"), receipt(),
            receipt("1") + Data(repeating: 32, count: 4_096),
        ]

        for bad in wrong {
            let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
            do {
                try reopened.acknowledge(batch, receipt: bad)
                throw TestFailure(line: #line)
            } catch HealthOutboxError.invalidReceipt {
                try expectEqual(try Data(contentsOf: file), saved)
                try expectEqual(try reopened.pending(), batch)
                try expectEqual(try reopened.historyCheckpoint(for: run), original)
            }
        }

        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let valid = receipt("1", lastSync: "2026-02-01T10:00:00Z")
        try reopened.acknowledge(batch, receipt: valid)
        try expectNil(try queue.pending())
        try expectEqual(try queue.historyCheckpoint(for: run), next)
        try expectThrows(try queue.acknowledge(batch, receipt: valid))
        try expectEqual(try require(queue.enqueue(totals(150), timeZoneIdentifier: "UTC")).sequence, 2)
    }

    func testLegacyReceiptsAcceptCanonicalAndValidOlderTimestampsWithoutDeviceSequence() throws {
        let body = Data(#"{"days":{"2026-02-01":{"steps":120}}}"#.utf8)
        for timestamp in [
            "2026-02-01T10:00:00.123Z", "2026-02-01T10:00:00Z", "2024-02-29T10:00:00.1Z",
            "2026-02-01T10:00:00.123456789-18:00", "2026-02-01T10:00:00+05:30", "1582-10-10T10:00:00Z",
        ] {
            try HealthUploadReceipt.validate(receipt(daysUpdated: "1", lastSync: timestamp), for: body)
        }
        try HealthUploadReceipt.validate(receipt("null"), for: body)
        for timestamp in [
            "2026-02-29T10:00:00Z", "2024-02-30T10:00:00Z", "2026-04-31T10:00:00Z", "0000-02-01T10:00:00Z",
            "1500-02-29T10:00:00Z",
            "2026-02-01T24:00:00Z", "2026-02-01T23:59:60Z", "2026-02-01T10:60:00Z",
            "2026-02-01T10:00:00", "2026-02-01T10:00:00.Z", "2026-02-01T10:00:00.1234567890Z",
            "2026-02-01T10:00:00Z\n", "2026-02-01T10:00:00Zgarbage", "2026-02-01T10:00:00Z+01:30",
            "2026-02-01T10:00:00+18:01", "2026-02-01T10:00:00+04:60", "2026-02-01T10:00:00+0130",
        ] {
            try expectThrows(try HealthUploadReceipt.validate(receipt(lastSync: timestamp), for: body))
        }
        try expectThrows(try HealthUploadReceipt.validate(receipt(daysUpdated: "2"), for: body))
    }

    @MainActor
    func testFailedHistoryCategoryKeepsItsWindowAndRetryStagesAllReadings() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let formatter = ISO8601DateFormatter()
        let start = try require(formatter.date(from: "2026-02-01T00:00:00Z"))
        let end = try require(formatter.date(from: "2026-03-03T00:00:00Z"))
        let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let original = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let saved = try Data(contentsOf: file)

        func readSleep(failing: Bool) async throws -> [String: DailyHealthTotal] {
            var days = totals(120)
            let sleep: Int? = try await HealthTotals.optionalQuery(.history) {
                if failing { throw HistoryFixtureError.temporaryReadFailure }
                return 420
            }
            days[day]?.sleepMinutes = sleep
            return days
        }

        do {
            _ = try await queue.enqueueHistoryWindow(next, requireForeground: {}) { try await readSleep(failing: true) }
            throw TestFailure(line: #line)
        } catch HistoryFixtureError.temporaryReadFailure {
            try expectEqual(try Data(contentsOf: file), saved)
            try expectNil(try queue.pending())
            try expectEqual(try queue.historyCheckpoint(for: run), original)
        }

        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let staged = try require(try await reopened.enqueueHistoryWindow(next, requireForeground: {}) {
            try await readSleep(failing: false)
        })
        try expectEqual(staged.dayCount, 1)
        try expectEqual(staged.batch.sequence, 1)
        let body = try require(JSONSerialization.jsonObject(with: staged.batch.body) as? [String: Any])
        let rows = try require(body["days"] as? [String: [String: Int]])
        try expectEqual(rows, [day: ["steps": 120, "sleepMinutes": 420]])
        try expectEqual(try reopened.historyCheckpoint(for: run), original)

        let afterInterruption = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try afterInterruption.pending(), staged.batch)
        try acknowledge(staged.batch, in: afterInterruption)
        try expectNil(try afterInterruption.pending())
        try expectEqual(try afterInterruption.historyCheckpoint(for: run), next)
        try expectThrows(try acknowledge(staged.batch, in: afterInterruption))
    }

    @MainActor
    func testExplicitNoDataCanAdvanceAnEmptyHistoryWindow() async throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let run = try queue.beginHistory(timeZone: "UTC")
        let end = try require(ISO8601DateFormatter().date(from: "2026-03-03T00:00:00Z"))
        let checkpoint = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        let staged = try await queue.enqueueHistoryWindow(checkpoint, requireForeground: {}) {
            let days: [String: DailyHealthTotal]? = try await HealthTotals.optionalQuery(.history) {
                throw HKError(.errorNoData)
            }
            return days ?? [:]
        }
        try expectNil(staged)
        try expectNil(try queue.pending())
        try expectEqual(try queue.historyCheckpoint(for: run), checkpoint)
    }

    @MainActor
    func testLeavingForegroundDuringHistoryReadKeepsAnEmptyOrNonemptyWindowForResume() async throws {
        let formatter = ISO8601DateFormatter()
        let start = try require(formatter.date(from: "2026-02-01T00:00:00Z"))
        let end = try require(formatter.date(from: "2026-03-03T00:00:00Z"))
        for days in [[:], totals(120)] {
            let directory = testDirectory()
            let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
            let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
            let original = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
            let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
            let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
            let saved = try Data(contentsOf: file)
            var active = true
            var readCount = 0

            func requireForeground() throws {
                if !active { throw HistoryFixtureError.inactive }
            }

            do {
                _ = try await queue.enqueueHistoryWindow(next, requireForeground: requireForeground) {
                    readCount += 1
                    await Task.yield()
                    active = false
                    return days
                }
                throw TestFailure(line: #line)
            } catch HistoryFixtureError.inactive {
                try expectEqual(readCount, 1)
            }

            let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
            try expectEqual(try Data(contentsOf: file), saved)
            try expectNil(try reopened.pending())
            try expectEqual(try reopened.historyCheckpoint(for: run), original)

            active = true
            let staged = try await reopened.enqueueHistoryWindow(next, requireForeground: requireForeground) {
                readCount += 1
                return days
            }
            try expectEqual(readCount, 2)
            if days.isEmpty {
                try expectNil(staged)
            } else {
                let accepted = try require(staged)
                try expectEqual(accepted.dayCount, 1)
                try expectEqual(accepted.batch.sequence, 1)
                let body = try require(JSONSerialization.jsonObject(with: accepted.batch.body) as? [String: Any])
                let rows = try require(body["days"] as? [String: [String: Int]])
                try expectEqual(rows, [day: ["steps": 120]])
                try expectEqual(try reopened.pending(), accepted.batch)
                try expectEqual(try reopened.historyCheckpoint(for: run), original)
                // An in-flight request can receive its receipt after leaving the foreground.
                active = false
                try acknowledge(accepted.batch, in: reopened)
            }
            try expectNil(try reopened.pending())
            try expectEqual(try reopened.historyCheckpoint(for: run), next)
        }
    }

    func testHealthReadPoliciesDistinguishEmptyLockedCancelledAndFailedQueries() async throws {
        let absent: [Int]? = try await HealthTotals.optionalQuery(.history) { [] }
        try expectEqual(absent, [])
        let unavailableRecent: Int? = try await HealthTotals.optionalQuery(.recent) { throw HistoryFixtureError.temporaryReadFailure }
        try expectNil(unavailableRecent)
        do {
            let _: Int? = try await HealthTotals.optionalQuery(.history) { throw HKError(.errorAuthorizationNotDetermined) }
            throw TestFailure(line: #line)
        } catch let error as HKError where error.code == .errorAuthorizationNotDetermined { }
        for policy in [HealthTotals.ReadPolicy.recent, .history] {
            do {
                let _: Int? = try await HealthTotals.optionalQuery(policy) { throw HKError(.errorDatabaseInaccessible) }
                throw TestFailure(line: #line)
            } catch let error as HKError where error.code == .errorDatabaseInaccessible { }
            do {
                let _: Int? = try await HealthTotals.optionalQuery(policy) { throw CancellationError() }
                throw TestFailure(line: #line)
            } catch is CancellationError { }
        }
    }

    func testFinalHistoryReceiptIsScopedToItsRunAndReportingTimeZone() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let finalDate = try require(ISO8601DateFormatter().date(from: "2026-02-09T12:15:00Z"))
        let retiredRun = try queue.beginHistory(timeZone: "UTC")
        let final = HealthOutbox.HistoryCheckpoint(run: retiredRun, nextDate: finalDate, completed: true)
        try expectThrows(try queue.enqueue([:], timeZoneIdentifier: "Europe/Rome", history: final))
        let batch = try require(queue.enqueue(totals(120), timeZoneIdentifier: "UTC", history: final))
        try expectNil(try queue.historyCheckpoint(for: retiredRun))

        let replacementRun = try queue.beginHistory(timeZone: "UTC", restarting: true)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectNotEqual(replacementRun, retiredRun)
        try expectEqual(try reopened.beginHistory(timeZone: "UTC", migrating: finalDate), replacementRun)
        try expectEqual(try reopened.pending(), batch)
        try acknowledge(batch, in: reopened)
        try expectNil(try queue.historyCheckpoint(for: retiredRun))
        try expectNil(try queue.historyCheckpoint(for: replacementRun))
        try expectThrows(try queue.enqueue([:], timeZoneIdentifier: "UTC", history: final))
        let otherQueue = HealthOutbox(origin: origin, deviceID: String(repeating: "e", count: 22), directory: directory)
        try expectNil(try otherQueue.historyCheckpoint(for: replacementRun))

        let empty = HealthOutbox.HistoryCheckpoint(run: replacementRun, nextDate: finalDate, completed: false)
        try expectNil(try queue.enqueue([:], timeZoneIdentifier: "UTC", history: empty))
        try expectEqual(try queue.historyCheckpoint(for: replacementRun), empty)
        let completed = HealthOutbox.HistoryCheckpoint(run: replacementRun, nextDate: finalDate, completed: true)
        let end = try require(queue.enqueue(totals(200), timeZoneIdentifier: "UTC", history: completed))
        try expectEqual(end.sequence, 2)
        try acknowledge(end, in: queue)
        try expectEqual(try queue.historyCheckpoint(for: replacementRun), completed)
        let recent = try require(queue.enqueue(totals(240), timeZoneIdentifier: "UTC"))
        try expectEqual(recent.sequence, 3)
        try acknowledge(recent, in: queue)
        try expectEqual(try reopened.historyCheckpoint(for: replacementRun), completed)
        let changedZone = try reopened.beginHistory(timeZone: "Europe/Rome", migrating: finalDate)
        try expectNotEqual(changedZone, replacementRun)
        try expectNil(try reopened.historyCheckpoint(for: changedZone))
    }

    func testPendingBatchProtectsItsExactReportingTimeZoneAndAllowsIndependentScopes() throws {
        let directory = testDirectory()
        let first = try require(HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
            .enqueue(totals(120), timeZoneIdentifier: "UTC"))
        let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        let file = try require(files.first)
        let stored = try Data(contentsOf: file)
        let rotated = "h1_\(deviceID).\(String(repeating: "r", count: 43))"
        let reopened = HealthOutbox(origin: origin, deviceID: try require(HealthOutbox.deviceID(in: rotated)),
            directory: directory)
        for incompatible in ["Europe/Rome", "Etc/UTC"] {
            do {
                try reopened.validatePendingReportingTimeZone(incompatible)
                throw TestFailure(line: #line)
            } catch HealthOutboxError.pendingBatchTimeZone(let original) {
                try expectEqual(original, "UTC")
            }
        }
        try reopened.validatePendingReportingTimeZone("UTC")
        try expectEqual(try reopened.pending(), first)
        try expectEqual(try Data(contentsOf: file), stored)
        let otherDevice = HealthOutbox(origin: origin, deviceID: String(repeating: "e", count: 22), directory: directory)
        try otherDevice.validatePendingReportingTimeZone("Europe/Rome")
        let otherOrigin = URL(string: "https://independent.example.test")!
        try HealthOutbox(origin: otherOrigin, deviceID: deviceID, directory: directory)
            .validatePendingReportingTimeZone("Europe/Rome")

        try acknowledge(first, in: reopened)
        try reopened.validatePendingReportingTimeZone("Europe/Rome")
        let next = try require(reopened.enqueue(totals(140), timeZoneIdentifier: "Europe/Rome"))
        try expectEqual(next.sequence, first.sequence + 1)
        try expectNotEqual(next.idempotencyKey, first.idempotencyKey)
    }

    func testBatchOmitsEmptyDaysAndUnavailableMetricsButPreservesZeros() throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let empty = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: [:])
        try expectNil(try queue.enqueue([day: empty], timeZoneIdentifier: "UTC"))
        try expectNil(try queue.pending())

        let input = [
            day: DailyHealthTotal(steps: 0, sleepMinutes: nil,
                                  health: ["weightKg": .nan, "workoutMinutes": 0, "unknown": 20]),
            "2026-02-02": empty,
            "2026-02-03": DailyHealthTotal(steps: nil, sleepMinutes: 0, health: ["bmi": -4, "heartRateBpm": .infinity])
        ]
        let batch = try require(queue.enqueue(input, timeZoneIdentifier: "Asia/Kathmandu"))
        let body = try require(JSONSerialization.jsonObject(with: batch.body) as? [String: Any])
        try expectEqual(Set(body.keys), ["sequence", "timezone", "days"])
        try expectEqual(body["sequence"] as? Int, 1)
        try expectEqual(body["timezone"] as? String, "Asia/Kathmandu")
        let persisted = try require(body["days"] as? [String: [String: Any]])
        try expectEqual(Set(persisted.keys), [day, "2026-02-03"])
        try expectEqual(persisted[day]?["steps"] as? Int, 0)
        try expectNil(persisted[day]?["sleepMinutes"])
        try expectEqual(persisted[day]?["health"] as? [String: Double], ["workoutMinutes": 0])
        try expectEqual(persisted["2026-02-03"]?["sleepMinutes"] as? Int, 0)
        try expectNil(persisted["2026-02-03"]?["health"])
    }

    func testMicronutrientsKeepUnitsAndExactQueuedContents() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let olderDay = "2026-01-31"
        let nutrition = ["vitaminDUg": 50.1255, "vitaminB12Ug": 0, "ironMg": 4.1266, "calciumMg": 75.375,
                         "potassiumMg": 1234.5679, "magnesiumMg": 75.375, "zincMg": 0, "vitaminCMg": 28.4503]
        let data = [day: DailyHealthTotal(steps: nil, sleepMinutes: nil, health: nutrition),
                    olderDay: DailyHealthTotal(steps: 8, sleepMinutes: nil,
                        health: ["vitaminDUg": -0.5, "calciumMg": 100_001, "potassiumMg": 100_001,
                                 "magnesiumMg": -0.01, "zincMg": .infinity])]
        let first = try require(queue.enqueue(data, timeZoneIdentifier: "Europe/Rome"))
        let body = try require(JSONSerialization.jsonObject(with: first.body) as? [String: Any])
        let days = try require(body["days"] as? [String: [String: Any]])
        try expectEqual(days[day]?["health"] as? [String: Double], nutrition)
        try expectNil(days[olderDay]?["health"])
        try expectEqual(days[olderDay]?["steps"] as? Int, 8)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.pending(), first)
    }

    func testScopeIsolationAndCorruptStateFailsClosed() throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let otherOrigin = URL(string: "https://another.example.test")!
        let otherServer = HealthOutbox(origin: otherOrigin, deviceID: deviceID, directory: directory)
        let otherDevice = HealthOutbox(origin: origin, deviceID: String(repeating: "e", count: 22), directory: directory)
        _ = try require(queue.enqueue(totals(120), timeZoneIdentifier: "UTC"))
        try expectNil(try otherServer.pending())
        try expectNil(try otherDevice.pending())

        let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
        let stateFile = try require(files.first)
        var state = try require(JSONSerialization.jsonObject(with: Data(contentsOf: stateFile)) as? [String: Any])
        state["fingerprint"] = "invalid"
        let corrupted = try JSONSerialization.data(withJSONObject: state)
        try corrupted.write(to: stateFile, options: .atomic)
        try expectThrows(try queue.pending())
        try expectThrows(try queue.enqueue(totals(130), timeZoneIdentifier: "UTC"))
        try expectEqual(try Data(contentsOf: stateFile), corrupted)
        try expectNil(try otherServer.pending())
    }

    func testCalendarValidationDoesNotWriteInvalidDates() throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let invalid = DailyHealthTotal(steps: 0, sleepMinutes: nil, health: nil)
        try expectThrows(try queue.enqueue(["2026-02-29": invalid], timeZoneIdentifier: "UTC"))
        try expectThrows(try queue.enqueue(totals(0), timeZoneIdentifier: "Wrong/Zone"))
        try expectNil(try queue.pending())
        let valid = try require(queue.enqueue(["2024-02-29": invalid], timeZoneIdentifier: "UTC"))
        try expectEqual(valid.sequence, 1)
    }

    func testWeightEvidenceTracksOnlyAcknowledgedRowsAndNeverExportsNativeIDs() throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let id = UUID()
        let anchor = Data("first-checkpoint".utf8)
        let mass = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 75.0], weightSourceID: id)
        let legacy = try JSONEncoder().encode(mass)
        try expectEqual(String(decoding: legacy, as: UTF8.self).contains(id.uuidString), false)
        try expectNil(try JSONDecoder().decode(DailyHealthTotal.self, from: legacy).weightSourceID)
        try queue.startWeightTracking(timeZone: "UTC", anchor: anchor)
        let original = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let snapshot = try require(queue.enqueue([day: mass], timeZoneIdentifier: "UTC"))
        try expectEqual(snapshot.isWeightCorrection, false)
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), original)
        try expectEqual(String(decoding: snapshot.body, as: UTF8.self).contains(id.uuidString), false)
        try expectThrows(try queue.advanceWeightTracking(original, anchor: Data([2])))
        try acknowledge(snapshot, in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(checkpoint.tracking.sourceIDs, [day: id])
        try expectEqual(checkpoint.tracking.anchor, anchor)
        try expectNil(try queue.weightCheckpoint(timeZone: "Europe/Rome"))
    }

    func testAddedWeightEvidenceUsesCompletedDaysInTheReportingCalendar() throws {
        let dates = ISO8601DateFormatter()
        let zone = try require(TimeZone(identifier: "Europe/Rome"))
        let now = try require(dates.date(from: "2026-03-30T00:45:00Z"))
        let saturday = try weightSample(at: "2026-03-28T22:59:59Z")
        let sundayFirst = try weightSample(at: "2026-03-28T23:00:00Z")
        let sundayLast = try weightSample(at: "2026-03-29T21:59:59Z")
        let monday = try weightSample(at: "2026-03-29T22:00:00Z")
        let future = try weightSample(at: "2026-03-31T21:00:00Z")
        let page = HealthTotals.weightEvidencePage(anchor: Data([2]),
            addedSamples: [monday, sundayLast, saturday, future, sundayFirst], deletedIDs: [], timeZone: zone, now: now)
        try expectEqual(page.addedIDsByDay, ["2026-03-28": [saturday.uuid], "2026-03-29": [sundayFirst.uuid, sundayLast.uuid]])
        try expectEqual(page.reportingDay, "2026-03-30")
        try expectEqual(page.addedIDsToday, [monday.uuid])
    }

    private func weightSample(at timestamp: String, kilograms: Double = 72) throws -> HKQuantitySample {
        let date = try require(ISO8601DateFormatter().date(from: timestamp))
        return HKQuantitySample(type: HKQuantityType(.bodyMass),
            quantity: HKQuantity(unit: .gramUnit(with: .kilo), doubleValue: kilograms), start: date, end: date)
    }

    private enum WeightFixtureFailure: Error {
        case providerUnavailable
        case background
        case protectedDataUnavailable
    }

    @MainActor
    private func reviewEvidence(_ page: WeightEvidencePage, from checkpoint: WeightCheckpoint,
                                latestWeight: (String) async throws -> TrackedWeight?) async throws -> WeightReview? {
        try await checkpoint.evaluate(page, requireForeground: {}, latestWeight: latestWeight).review
    }

    @MainActor
    private func stageMatchingReview(_ review: WeightReview, in queue: HealthOutbox, confirmedRemovals: Bool,
                                     timeZone: String = "UTC")
        async throws -> HealthOutbox.Batch {
        try await queue.weightCorrectionForUpload(.review(review, confirmedRemovals: confirmedRemovals),
            timeZoneIdentifier: timeZone, requireForeground: {}) { day in
                review.changes.first { $0.day == day }?.replacement
            }
    }

    @MainActor
    func testOlderCorrectionReceiptRetainsTodayEvidenceForAnEmptyPageAfterRomeMidnight() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let timeZone = try require(TimeZone(identifier: "Europe/Rome"))
        let olderDay = "2026-03-28"
        let deferredDay = "2026-03-29"
        let olderOriginalID = UUID()
        let deferredOriginalID = UUID()
        let olderSample = try weightSample(at: "2026-03-28T19:00:00Z", kilograms: 74.4)
        let deferredSample = try weightSample(at: "2026-03-29T16:00:00Z", kilograms: 75.4)
        let olderWeight = TrackedWeight(id: olderSample.uuid, kilograms: 74.4)
        let deferredWeight = TrackedWeight(id: deferredSample.uuid, kilograms: 75.4)
        let firstAnchor = Data([1])
        let mixedAnchor = Data([2])
        let dates = ISO8601DateFormatter()
        let beforeMidnight = try require(dates.date(from: "2026-03-29T21:59:59Z"))
        let afterMidnight = try require(dates.date(from: "2026-03-29T22:00:01Z"))

        try queue.startWeightTracking(timeZone: timeZone.identifier, anchor: firstAnchor)
        let originalTotals = [
            olderDay: DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 75],
                                       weightSourceID: olderOriginalID),
            deferredDay: DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 76],
                                          weightSourceID: deferredOriginalID),
        ]
        let original = try require(queue.enqueue(originalTotals, timeZoneIdentifier: timeZone.identifier))
        try acknowledge(original, in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: timeZone.identifier))

        let mixed = HealthTotals.weightEvidencePage(anchor: mixedAnchor, addedSamples: [olderSample, deferredSample],
            deletedIDs: [], timeZone: timeZone, now: beforeMidnight)
        let result = try await checkpoint.evaluate(mixed, requireForeground: {}) { day in
            try expectEqual(day, olderDay)
            return olderWeight
        }
        try expectEqual(result.canAdvance, true)
        try expectEqual(result.waitsForDayEnd, true)
        try expectEqual(result.anchor, mixedAnchor)
        try expectEqual(result.deferredAdditions, [deferredDay: [deferredWeight.id]])
        let olderReview = try require(result.review)
        try expectEqual(olderReview.changes.map(\.day), [olderDay])
        try expectEqual(olderReview.needsRemovalConfirmation, false)

        let staged = try await stageMatchingReview(olderReview, in: queue, confirmedRemovals: false,
                                                   timeZone: timeZone.identifier)
        let envelope = try require(JSONSerialization.jsonObject(with: staged.body) as? [String: Any])
        let batchDays = try require(envelope["days"] as? [String: [String: [String: Double]]])
        try expectEqual(batchDays, [olderDay: ["health": ["weightKg": olderWeight.kilograms]]])
        try expectEqual(String(decoding: staged.body, as: UTF8.self).contains(deferredWeight.id.uuidString), false)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.weightCheckpoint(timeZone: timeZone.identifier), checkpoint)
        let replay = try await reopened.weightCorrectionForUpload(.retry(staged), timeZoneIdentifier: timeZone.identifier,
                                                                  requireForeground: {}) { _ in
            throw TestFailure(line: #line)
        }
        try expectEqual(replay, staged)
        try acknowledge(replay, in: reopened)

        let afterReceipt = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let saved = try require(afterReceipt.weightCheckpoint(timeZone: timeZone.identifier))
        try expectEqual(saved.tracking.anchor, mixedAnchor)
        try expectEqual(saved.tracking.sourceIDs, [olderDay: olderWeight.id, deferredDay: deferredOriginalID])
        try expectEqual(saved.tracking.deferredAdditions, [deferredDay: [deferredWeight.id]])
        let empty = HealthTotals.weightEvidencePage(anchor: mixedAnchor, addedSamples: [], deletedIDs: [],
                                                    timeZone: timeZone, now: afterMidnight)
        try expectEqual(empty.hasMore, false)
        try expectEqual(empty.reportingDay, "2026-03-30")
        do {
            _ = try await saved.evaluate(empty, requireForeground: {}) { day in
                try expectEqual(day, deferredDay)
                throw HealthTotals.WeightReadError.incompleteDay
            }
            throw TestFailure(line: #line)
        } catch HealthTotals.WeightReadError.incompleteDay {
            try expectNil(try afterReceipt.pending())
            try expectEqual(try afterReceipt.weightCheckpoint(timeZone: timeZone.identifier), saved)
        }

        let hidden = try await saved.evaluate(empty, requireForeground: {}) { day in
            try expectEqual(day, deferredDay)
            return TrackedWeight(id: deferredOriginalID, kilograms: 76)
        }
        try expectNil(hidden.review)
        try expectEqual(hidden.deferredAdditions, [deferredDay: [deferredWeight.id]])
        try expectNil(try afterReceipt.pending())
        try afterReceipt.advanceWeightTracking(saved, anchor: hidden.anchor, deferredAdditions: hidden.deferredAdditions)
        let regranted = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let retained = try require(regranted.weightCheckpoint(timeZone: timeZone.identifier))
        let next = try await retained.evaluate(empty, requireForeground: {}) { day in
            try expectEqual(day, deferredDay)
            return deferredWeight
        }
        try expectEqual(next.waitsForDayEnd, false)
        let deferredReview = try require(next.review)
        try expectEqual(deferredReview.changes.map(\.day), [deferredDay])
        try expectEqual(deferredReview.changes.first?.replacement, deferredWeight)
        try expectEqual(deferredReview.needsRemovalConfirmation, false)
        try expectNil(try regranted.pending())
        let deferredBatch = try await stageMatchingReview(deferredReview, in: regranted, confirmedRemovals: false,
                                                          timeZone: timeZone.identifier)
        try expectEqual(deferredBatch.sequence, staged.sequence + 1)
        try acknowledge(deferredBatch, in: regranted)
        let finished = try require(regranted.weightCheckpoint(timeZone: timeZone.identifier))
        try expectEqual(finished.tracking.sourceIDs, [olderDay: olderWeight.id, deferredDay: deferredWeight.id])
        try expectNil(finished.tracking.deferredAdditions)
    }

    @MainActor
    func testTooMuchCurrentDayWeightEvidenceKeepsTheOriginalAnchor() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let previous = UUID()
        let firstAnchor = Data([1])
        try queue.startWeightTracking(timeZone: "UTC", anchor: firstAnchor)
        let original = try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
            health: ["weightKg": 72], weightSourceID: previous)], timeZoneIdentifier: "UTC"))
        try acknowledge(original, in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let tooMany = Set((0...WeightTracking.maximumDeferredAdditions).map { _ in UUID() })
        let page = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [:], deletedIDs: [], hasMore: true,
                                      reportingDay: day, addedIDsToday: tooMany)
        let evaluated = try await checkpoint.evaluate(page, requireForeground: {}) { _ in
            throw TestFailure(line: #line)
        }
        try expectEqual(evaluated.waitsForDayEnd, true)
        try expectEqual(evaluated.canAdvance, false)
        try expectEqual(evaluated.anchor, firstAnchor)
        try expectNil(evaluated.review)
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        try expectNil(try queue.pending())

        let ordered = tooMany.sorted { $0.uuidString < $1.uuidString }
        try expectThrows(try queue.advanceWeightTracking(checkpoint, anchor: page.anchor,
                                                         deferredAdditions: [day: ordered]))
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        let limited = Array(ordered.prefix(WeightTracking.maximumDeferredAdditions))
        let atCapacity = WeightEvidencePage(anchor: page.anchor, addedIDsByDay: [:], deletedIDs: [], hasMore: true,
                                            reportingDay: day, addedIDsToday: Set(limited))
        let ready = try await checkpoint.evaluate(atCapacity, requireForeground: {}) { _ in
            throw TestFailure(line: #line)
        }
        try expectEqual(ready.canAdvance, true)
        try expectEqual(ready.anchor, page.anchor)
        try expectEqual(ready.deferredAdditions, [day: limited])
        try expectNil(ready.review)
        try queue.advanceWeightTracking(checkpoint, anchor: ready.anchor, deferredAdditions: ready.deferredAdditions)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let stored = try require(reopened.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(stored.tracking.anchor, page.anchor)
        try expectEqual(stored.tracking.deferredAdditions, [day: limited])
        try expectNil(try reopened.pending())
    }

    @MainActor
    func testAddedWeightMustBeTheCurrentReadingAndAdvancesOnlyOnItsReceipt() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let previous = TrackedWeight(id: UUID(), kilograms: 72.5)
        let replacement = TrackedWeight(id: UUID(), kilograms: 71.9)
        let unrelated = TrackedWeight(id: UUID(), kilograms: 73)
        let untracked = "2026-02-02"
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        try acknowledge(try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
            health: ["weightKg": previous.kilograms], weightSourceID: previous.id)], timeZoneIdentifier: "UTC")), in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let page = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [day: [replacement.id], untracked: [unrelated.id]],
                                      deletedIDs: [UUID()], hasMore: true)
        func review(_ visible: TrackedWeight?) async throws -> WeightReview? {
            try await reviewEvidence(page, from: checkpoint) { date in
                try expectEqual(date, day)
                return visible
            }
        }
        let unchanged = try await review(previous)
        try expectNil(unchanged)
        let missing = try await review(nil)
        try expectNil(missing)
        let unsupported = try await review(unrelated)
        try expectNil(unsupported)
        let contradictory = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [day: [replacement.id]],
                                                deletedIDs: [replacement.id], hasMore: true)
        do {
            _ = try await reviewEvidence(contradictory, from: checkpoint) { _ in replacement }
            throw TestFailure(line: #line)
        } catch HealthOutboxError.deletedWeightStillVisible {
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }
        do {
            _ = try await reviewEvidence(page, from: checkpoint) { _ in
                throw WeightFixtureFailure.providerUnavailable
            }
            throw TestFailure(line: #line)
        } catch WeightFixtureFailure.providerUnavailable {
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }
        let preview = try require(try await review(replacement))
        try expectEqual(preview.changes.map(\.day), [day])
        try expectEqual(preview.changes.first?.previousSourceID, previous.id)
        try expectEqual(preview.changes.first?.replacement, replacement)
        try expectEqual(preview.needsRemovalConfirmation, false)
        try expectNil(try queue.pending())
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        do {
            _ = try await queue.weightCorrectionForUpload(.review(preview, confirmedRemovals: false),
                timeZoneIdentifier: "UTC", requireForeground: {}) { _ in nil }
            throw TestFailure(line: #line)
        } catch HealthOutboxError.staleWeightReview {
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }
        let staged = try await stageMatchingReview(preview, in: queue, confirmedRemovals: false)
        let envelope = try require(JSONSerialization.jsonObject(with: staged.body) as? [String: Any])
        let days = try require(envelope["days"] as? [String: [String: [String: Double]]])
        try expectEqual(days, [day: ["health": ["weightKg": replacement.kilograms]]])
        try expectEqual(staged.weight?.removedDays, [])
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.pending(), staged)
        try expectEqual(try reopened.weightCheckpoint(timeZone: "UTC"), checkpoint)
        try acknowledge(staged, in: reopened)
        try expectNil(try reopened.pending())
        let accepted = try require(reopened.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(accepted.tracking.anchor, page.anchor)
        try expectEqual(accepted.tracking.sourceIDs, [day: replacement.id])
        let duplicate = try await reviewEvidence(page, from: accepted) { _ in replacement }
        try expectNil(duplicate)
    }

    @MainActor
    func testAddedWeightOnALaterPageRetainsItsReviewAndCheckpoint() async throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let previous = UUID()
        let older = UUID()
        let latest = TrackedWeight(id: UUID(), kilograms: 71.9)
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        try acknowledge(try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
            health: ["weightKg": 72.5], weightSourceID: previous)], timeZoneIdentifier: "UTC")), in: queue)
        let first = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let olderPage = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [day: [older]], deletedIDs: [], hasMore: true)
        let unrelated = try await reviewEvidence(olderPage, from: first) { _ in latest }
        try expectNil(unrelated)
        try queue.advanceWeightTracking(first, anchor: olderPage.anchor)

        let second = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(second.tracking.sourceIDs, [day: previous])
        let latestPage = WeightEvidencePage(anchor: Data([3]), addedIDsByDay: [day: [latest.id]], deletedIDs: [], hasMore: true)
        let current = try require(try await reviewEvidence(latestPage, from: second) { _ in latest })
        try expectEqual(current.changes.first?.replacement, latest)
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC")?.tracking.anchor, olderPage.anchor)
        let pending = try await stageMatchingReview(current, in: queue, confirmedRemovals: false)
        try acknowledge(pending, in: queue)
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC")?.tracking.anchor, latestPage.anchor)
    }

    @MainActor
    func testChangedWeightApprovalKeepsTheSavedCheckpointAndBytes() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let deleted = UUID()
        let anotherDeleted = UUID()
        let anotherDay = "2026-02-02"
        let replacement = TrackedWeight(id: UUID(), kilograms: 72.6)
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        let original = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 76], weightSourceID: deleted)
        let another = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 77], weightSourceID: anotherDeleted)
        try acknowledge(try require(queue.enqueue([day: original, anotherDay: another], timeZoneIdentifier: "UTC")), in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let bytes = try Data(contentsOf: file)
        let newValues: [(TrackedWeight?, TrackedWeight?)] = [
            (nil, replacement),
            (replacement, nil),
            (replacement, TrackedWeight(id: UUID(), kilograms: replacement.kilograms)),
            (replacement, TrackedWeight(id: replacement.id, kilograms: 73.1)),
        ]

        for (reviewed, visible) in newValues {
            let review = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
                changes: [WeightCorrection(day: day, previousSourceID: deleted, replacement: reviewed)])
            do {
                _ = try await queue.weightCorrectionForUpload(.review(review, confirmedRemovals: true),
                    timeZoneIdentifier: "UTC", requireForeground: {}) { date in
                        try expectEqual(date, day)
                        return visible
                    }
                throw TestFailure(line: #line)
            } catch HealthOutboxError.staleWeightReview {
                try expectEqual(try Data(contentsOf: file), bytes)
                try expectNil(try queue.pending())
                try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
            }
        }

        let review = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
            changes: [WeightCorrection(day: day, previousSourceID: deleted, replacement: replacement)])
        do {
            _ = try await queue.weightCorrectionForUpload(.review(review, confirmedRemovals: false),
                timeZoneIdentifier: "UTC", requireForeground: {}) { _ in throw WeightFixtureFailure.providerUnavailable }
            throw TestFailure(line: #line)
        } catch WeightFixtureFailure.providerUnavailable {
            try expectEqual(try Data(contentsOf: file), bytes)
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }

        let mixedReview = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]), changes: [
            WeightCorrection(day: day, previousSourceID: deleted, replacement: nil),
            WeightCorrection(day: anotherDay, previousSourceID: anotherDeleted, replacement: nil),
        ])
        var checkedDates: [String] = []
        do {
            _ = try await queue.weightCorrectionForUpload(.review(mixedReview, confirmedRemovals: true),
                timeZoneIdentifier: "UTC", requireForeground: {}) { date in
                    checkedDates.append(date)
                    return date == anotherDay ? replacement : nil
                }
            throw TestFailure(line: #line)
        } catch HealthOutboxError.staleWeightReview {
            try expectEqual(checkedDates, [day, anotherDay])
            try expectEqual(try Data(contentsOf: file), bytes)
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }
    }

    @MainActor
    func testWeightApprovalChecksForegroundAndProtectedDataAgainAfterProviderRead() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let deleted = UUID()
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        let original = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 76], weightSourceID: deleted)
        try acknowledge(try require(queue.enqueue([day: original], timeZoneIdentifier: "UTC")), in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let review = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
            changes: [WeightCorrection(day: day, previousSourceID: deleted, replacement: nil)])
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let bytes = try Data(contentsOf: file)

        for denied in [WeightFixtureFailure.background, .protectedDataUnavailable] {
            for duringRead in [false, true] {
                var currentFailure: WeightFixtureFailure? = duringRead ? nil : denied
                var readCount = 0
                do {
                    _ = try await queue.weightCorrectionForUpload(.review(review, confirmedRemovals: true),
                        timeZoneIdentifier: "UTC", requireForeground: {
                            if let currentFailure { throw currentFailure }
                        }) { _ in
                            readCount += 1
                            await Task.yield()
                            currentFailure = denied
                            return TrackedWeight(id: UUID(), kilograms: 72.6)
                        }
                    throw TestFailure(line: #line)
                } catch let error as WeightFixtureFailure where error == denied {
                    try expectEqual(readCount, duringRead ? 1 : 0)
                    try expectEqual(try Data(contentsOf: file), bytes)
                    try expectNil(try queue.pending())
                    try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
                }
            }
        }
    }

    @MainActor
    func testWeightApprovalKeepsTheSavedDateWhenHealthKitLimitsItDuringRead() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let deleted = UUID()
        let replacement = TrackedWeight(id: UUID(), kilograms: 74)
        let start = try require(ISO8601DateFormatter().date(from: "2026-02-01T00:00:00Z"))
        let cutoff = start.addingTimeInterval(12 * 3_600)
        let bodyMass = HKQuantityType(.bodyMass)
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        let original = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": 76], weightSourceID: deleted)
        try acknowledge(try require(queue.enqueue([day: original], timeZoneIdentifier: "UTC")), in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let removal = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
            changes: [WeightCorrection(day: day, previousSourceID: deleted, replacement: nil)])
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let persisted = try Data(contentsOf: file)

        for alreadyLimited in [false, true] {
            var earliest = alreadyLimited ? cutoff : start
            var events: [String] = []
            do {
                _ = try await queue.weightCorrectionForUpload(.review(removal, confirmedRemovals: true),
                    timeZoneIdentifier: "UTC", requireForeground: {}) { date in
                    try expectEqual(date, day)
                    return try await HealthTotals.readWeightInCoveredDay(start: start, readBoundaries: {
                        events.append("boundary")
                        return [bodyMass: earliest]
                    }) {
                        events.append("weight")
                        await Task.yield()
                        earliest = cutoff
                        let replacementEnd = start.addingTimeInterval(3_600)
                        return earliest <= replacementEnd ? replacement : nil
                    }
                }
                throw TestFailure(line: #line)
            } catch HealthTotals.WeightReadError.incompleteDay {
                try expectEqual(events, alreadyLimited ? ["boundary"] : ["boundary", "weight", "boundary"])
                try expectEqual(try Data(contentsOf: file), persisted)
                try expectNil(try queue.pending())
                try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
            }
        }

        let recovered = WeightReview(checkpoint: checkpoint, nextAnchor: Data([2]),
            changes: [WeightCorrection(day: day, previousSourceID: deleted, replacement: replacement)])
        let batch = try await queue.weightCorrectionForUpload(.review(recovered, confirmedRemovals: false),
            timeZoneIdentifier: "UTC", requireForeground: {}) { _ in
                try await HealthTotals.readWeightInCoveredDay(start: start, readBoundaries: { [bodyMass: start] }) {
                    replacement
                }
            }
        try expectEqual(batch.weight?.removedDays, [])
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        try queue.acknowledge(batch, receipt: receipt(String(batch.sequence), daysUpdated: "1"))
        let accepted = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(accepted.tracking.anchor, Data([2]))
        try expectEqual(accepted.tracking.sourceIDs, [day: replacement.id])
    }

    @MainActor
    func testConfirmedWeightRemovalIsExplicitAndCheckpointMovesOnlyOnExactReceipt() async throws {
        let directory = testDirectory()
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        let id = UUID()
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        let first = try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
            health: ["weightKg": 72], weightSourceID: id)], timeZoneIdentifier: "UTC"))
        try acknowledge(first, in: queue)
        let checkpoint = try require(queue.weightCheckpoint(timeZone: "UTC"))
        let added = TrackedWeight(id: UUID(), kilograms: 72)
        let page = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [day: [added.id]], deletedIDs: [id], hasMore: true)
        let replaced = try require(try await reviewEvidence(page, from: checkpoint) { _ in added })
        try expectEqual(replaced.changes.first?.replacement, added)
        try expectEqual(replaced.needsRemovalConfirmation, false)
        do {
            _ = try await reviewEvidence(page, from: checkpoint) { _ in TrackedWeight(id: id, kilograms: 72) }
            throw TestFailure(line: #line)
        } catch HealthOutboxError.deletedWeightStillVisible {
            try expectNil(try queue.pending())
            try expectEqual(try queue.weightCheckpoint(timeZone: "UTC"), checkpoint)
        }
        let review = try require(try await reviewEvidence(page, from: checkpoint) { _ in nil })
        try await expectAsyncThrows { try await self.stageMatchingReview(review, in: queue, confirmedRemovals: false) }
        try expectNil(try queue.pending())
        let staged = try await stageMatchingReview(review, in: queue, confirmedRemovals: true)
        let reopened = HealthOutbox(origin: origin, deviceID: deviceID, directory: directory)
        try expectEqual(try reopened.pending(), staged)
        let file = try require(FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first)
        let saved = try Data(contentsOf: file)
        for denied in [WeightFixtureFailure.background, .protectedDataUnavailable] {
            do {
                _ = try await reopened.weightCorrectionForUpload(.retry(staged), timeZoneIdentifier: "UTC",
                    requireForeground: { throw denied }) { _ in
                        preconditionFailure("Retry must not read Apple Health.")
                    }
                throw TestFailure(line: #line)
            } catch let error as WeightFixtureFailure where error == denied {
                try expectEqual(try Data(contentsOf: file), saved)
            }
        }
        let retry = try await reopened.weightCorrectionForUpload(.retry(staged), timeZoneIdentifier: "UTC",
            requireForeground: {}) { _ in
                preconditionFailure("An approved batch may already have reached the server.")
            }
        try expectEqual(retry, staged)
        try expectEqual(try Data(contentsOf: file), saved)
        try reopened.validatePendingReportingTimeZone("UTC")
        try expectThrows(try reopened.validatePendingReportingTimeZone("Europe/Rome"))
        try expectEqual(try reopened.pending(), staged)
        try expectEqual(staged.isWeightCorrection, true)
        try expectEqual(staged.weight?.removedDays, [day])
        try expectEqual(try reopened.weightCheckpoint(timeZone: "UTC"), checkpoint)
        let body = try require(JSONSerialization.jsonObject(with: staged.body) as? [String: Any])
        try expectEqual(Set(body.keys), ["sequence", "timezone", "days"])
        let rows = try require(body["days"] as? [String: [String: Any]])
        let health = try require(rows[day]?["health"] as? [String: Any])
        try expectEqual(health["weightKg"] is NSNull, true)
        try expectThrows(try acknowledge(first, in: reopened))
        try expectThrows(try reopened.acknowledge(staged, receipt: receipt(String(staged.sequence), daysUpdated: "2")))
        try expectEqual(try reopened.pending(), staged)
        try expectEqual(try reopened.weightCheckpoint(timeZone: "UTC"), checkpoint)
        try reopened.acknowledge(retry, receipt: receipt(String(staged.sequence), daysUpdated: "1"))
        let accepted = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try expectEqual(accepted.tracking.anchor, Data([2]))
        try expectEqual(accepted.tracking.sourceIDs, [:])
    }

    @MainActor
    func testWeightReplacementRequiresCurrentEvidenceAndDoesNotProduceNull() async throws {
        let queue = HealthOutbox(origin: origin, deviceID: deviceID, directory: testDirectory())
        let oldID = UUID()
        let currentID = UUID()
        let replacementID = UUID()
        try queue.startWeightTracking(timeZone: "UTC", anchor: Data([1]))
        func sendWeight(_ id: UUID) throws {
            let batch = try require(queue.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil,
                health: ["weightKg": 72], weightSourceID: id)], timeZoneIdentifier: "UTC"))
            try acknowledge(batch, in: queue)
        }
        try sendWeight(oldID)
        let old = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try sendWeight(currentID)
        let changed = WeightCorrection(day: day, previousSourceID: oldID, replacement: TrackedWeight(id: replacementID, kilograms: 71))
        try await expectAsyncThrows {
            try await self.stageMatchingReview(WeightReview(checkpoint: old, nextAnchor: Data([2]), changes: [changed]),
                in: queue, confirmedRemovals: false)
        }
        let current = try require(queue.weightCheckpoint(timeZone: "UTC"))
        try await expectAsyncThrows {
            try await self.stageMatchingReview(WeightReview(checkpoint: current, nextAnchor: Data([2]), changes: [changed]),
                in: queue, confirmedRemovals: false)
        }
        let visible = WeightCorrection(day: day, previousSourceID: currentID, replacement: TrackedWeight(id: replacementID, kilograms: 71))
        let accepted = try await stageMatchingReview(WeightReview(checkpoint: current, nextAnchor: Data([2]), changes: [visible]),
            in: queue, confirmedRemovals: false)
        try expectEqual(accepted.weight?.removedDays, [])
        try expectEqual(String(decoding: accepted.body, as: UTF8.self).contains("\"weightKg\":71"), true)
        try acknowledge(accepted, in: queue)
        try expectEqual(try queue.weightCheckpoint(timeZone: "UTC")?.tracking.sourceIDs, [day: replacementID])
    }
}

private struct TestFailure: LocalizedError {
    let line: UInt

    var errorDescription: String? { "Health outbox check failed at line \(line)." }
}

private func expectEqual<T: Equatable>(_ actual: T, _ expected: T, line: UInt = #line) throws {
    guard actual == expected else { throw TestFailure(line: line) }
}

private func expectNotEqual<T: Equatable>(_ actual: T, _ unexpected: T, line: UInt = #line) throws {
    guard actual != unexpected else { throw TestFailure(line: line) }
}

private func expectNil<T>(_ actual: T?, line: UInt = #line) throws {
    guard actual == nil else { throw TestFailure(line: line) }
}

private func expectThrows<T>(_ attempt: @autoclosure () throws -> T, line: UInt = #line) throws {
    do {
        _ = try attempt()
    } catch {
        return
    }
    throw TestFailure(line: line)
}

@MainActor
private func expectAsyncThrows<T>(_ attempt: () async throws -> T, line: UInt = #line) async throws {
    do {
        _ = try await attempt()
    } catch {
        return
    }
    throw TestFailure(line: line)
}

private func require<T>(_ value: T?, line: UInt = #line) throws -> T {
    guard let value else { throw TestFailure(line: line) }
    return value
}

@main
struct HealthOutboxCheck {
    @MainActor
    static func main() async throws {
        let tests = HealthOutboxTests()
        defer { try? FileManager.default.removeItem(at: tests.scratch) }
        try tests.testRecognizesOnlyAnExactDeviceBearer()
        try tests.testExactReplayAndSequenceAdvanceAfterAcknowledgement()
        try tests.testTimeZoneRecoveryRequiresExactRejectionAndKeepsDatesAndSequenceAcrossRestart()
        try tests.testTimeZoneRecoveryRejectsStalePendingAfterLostReceiptIsAcknowledged()
        try await tests.testTimeZoneRecoveryNeverReusesAWeightRemovalApprovalInTheNewZone()
        try tests.testSparseHistoryAdvancesItsQueriedEndOnlyWithItsReceipt()
        try tests.testFreshWorkoutTotalsPreserveExactPreFixReplayAndItsHistoryCheckpoint()
        try tests.testMalformedReceiptsPreserveSparseHistoryWithItsExactQueuedBytes()
        try tests.testLegacyReceiptsAcceptCanonicalAndValidOlderTimestampsWithoutDeviceSequence()
        try await tests.testFailedHistoryCategoryKeepsItsWindowAndRetryStagesAllReadings()
        try await tests.testExplicitNoDataCanAdvanceAnEmptyHistoryWindow()
        try await tests.testLeavingForegroundDuringHistoryReadKeepsAnEmptyOrNonemptyWindowForResume()
        try await tests.testHealthReadPoliciesDistinguishEmptyLockedCancelledAndFailedQueries()
        try tests.testFinalHistoryReceiptIsScopedToItsRunAndReportingTimeZone()
        try tests.testPendingBatchProtectsItsExactReportingTimeZoneAndAllowsIndependentScopes()
        try tests.testBatchOmitsEmptyDaysAndUnavailableMetricsButPreservesZeros()
        try tests.testMicronutrientsKeepUnitsAndExactQueuedContents()
        try tests.testScopeIsolationAndCorruptStateFailsClosed()
        try tests.testCalendarValidationDoesNotWriteInvalidDates()
        try tests.testWeightEvidenceTracksOnlyAcknowledgedRowsAndNeverExportsNativeIDs()
        try tests.testAddedWeightEvidenceUsesCompletedDaysInTheReportingCalendar()
        try await tests.testOlderCorrectionReceiptRetainsTodayEvidenceForAnEmptyPageAfterRomeMidnight()
        try await tests.testTooMuchCurrentDayWeightEvidenceKeepsTheOriginalAnchor()
        try await tests.testAddedWeightMustBeTheCurrentReadingAndAdvancesOnlyOnItsReceipt()
        try await tests.testAddedWeightOnALaterPageRetainsItsReviewAndCheckpoint()
        try await tests.testChangedWeightApprovalKeepsTheSavedCheckpointAndBytes()
        try await tests.testWeightApprovalChecksForegroundAndProtectedDataAgainAfterProviderRead()
        try await tests.testWeightApprovalKeepsTheSavedDateWhenHealthKitLimitsItDuringRead()
        try await tests.testConfirmedWeightRemovalIsExplicitAndCheckpointMovesOnlyOnExactReceipt()
        try await tests.testWeightReplacementRequiresCurrentEvidenceAndDoesNotProduceNull()
        print("Thirty synthetic Health outbox, receipt, timezone recovery, history-read and approval checks passed.")
    }
}
