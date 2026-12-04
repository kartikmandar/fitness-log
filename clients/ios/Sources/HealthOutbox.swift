import CoreFoundation
import CryptoKit
import Foundation

enum HealthOutboxError: LocalizedError {
    case pendingBatch
    case pendingBatchTimeZone(String)
    case invalidBatch
    case invalidReceipt
    case invalidState
    case sequenceExhausted
    case storageUnavailable
    case staleWeightReview
    case staleTimeZoneReview
    case deletedWeightStillVisible

    var errorDescription: String? {
        switch self {
        case .pendingBatch: "Send the pending Health batch before adding another."
        case .pendingBatchTimeZone(let timeZone):
            "Finish the saved Health upload for \(timeZone) before changing this device’s reporting timezone."
        case .invalidBatch: "The Health summaries could not be prepared for upload."
        case .invalidReceipt: "Fitness Log returned an invalid Health upload receipt. Try syncing again."
        case .invalidState: "The Health queue could not be verified. Keep its file and check the device pairing."
        case .sequenceExhausted: "This device has no Health sequence numbers left. Pair a new device."
        case .storageUnavailable: "The protected Health queue is unavailable. Unlock your iPhone and try again."
        case .staleWeightReview: "This weight correction is no longer current. Review weight corrections again before sending."
        case .staleTimeZoneReview: "The reporting timezone review changed. Open Server connection and review it again."
        case .deletedWeightStillVisible:
            "Apple Health still shows a reading it reported as removed. Check again later. Saved weights are kept."
        }
    }
}

enum HealthReportingTimeZone {
    // The IANA database still ships these unqualified compatibility keys.
    private static let unqualified: Set<String> = [
        "CET", "CST6CDT", "Cuba", "EET", "EST", "EST5EDT", "Egypt", "Eire", "Factory", "GB", "GB-Eire",
        "GMT", "GMT+0", "GMT-0", "GMT0", "Greenwich", "HST", "Hongkong", "Iceland", "Iran", "Israel",
        "Jamaica", "Japan", "Kwajalein", "Libya", "MET", "MST", "MST7MDT", "NZ", "NZ-CHAT", "Navajo",
        "PRC", "PST8PDT", "Poland", "Portugal", "ROC", "ROK", "Singapore", "Turkey", "UCT", "UTC",
        "Universal", "W-SU", "WET", "Zulu"
    ]

    static func isValid(_ value: String) -> Bool {
        guard (1...128).contains(value.utf8.count),
              value.range(of: #"\A[A-Za-z0-9._+-]+(?:/[A-Za-z0-9._+-]+)*\z"#,
                          options: .regularExpression) != nil,
              !value.split(separator: "/").contains(where: { $0 == "." || $0 == ".." }),
              TimeZone(identifier: value) != nil else { return false }
        return value.contains("/") || unqualified.contains(value)
    }
}

struct HealthTimeZoneRejection: LocalizedError, Equatable {
    let timeZone: String
    private let expectedSequence: Int
    private let request: HealthOutbox.Batch

    var errorDescription: String? {
        "The server rejected the saved Health upload because its reporting timezone is now \(timeZone). Review the timezone in Server connection."
    }

    static func confirm(response: HTTPURLResponse, body: Data, endpoint: URL,
                        batch: HealthOutbox.Batch) -> Self? {
        guard response.statusCode == 400, response.url == endpoint, body.count <= 4_096,
              response.mimeType == "application/json",
              let value = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
              Set(value.keys) == ["error", "code", "reportingTimezone", "expectedSequence"],
              let message = value["error"] as? String, !message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              value["code"] as? String == "health_reporting_timezone_changed",
              let timeZone = value["reportingTimezone"] as? String, HealthReportingTimeZone.isValid(timeZone),
              let oldTimeZone = batch.reportingTimeZone, oldTimeZone != timeZone,
              let number = value["expectedSequence"] as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              ["q", "i", "s", "c", "Q", "I", "S", "C"].contains(String(cString: number.objCType)),
              let sequence = value["expectedSequence"] as? Int, sequence == batch.sequence,
              (1...((1 << 53) - 1)).contains(sequence) else { return nil }
        return Self(timeZone: timeZone, expectedSequence: sequence, request: batch)
    }

    func authorizes(_ batch: HealthOutbox.Batch, timeZone: String, sequence: Int) -> Bool {
        request == batch && self.timeZone == timeZone && expectedSequence == sequence
    }
}

struct WeightTracking: Codable, Equatable, Sendable {
    static let maximumDeferredAdditions = 400

    let timeZone: String
    var anchor: Data
    var sourceIDs: [String: UUID] = [:]
    var deferredAdditions: [String: [UUID]]? = nil

    mutating func pruneDeferredAdditions() {
        guard let deferredAdditions else { return }
        var retained: [String: [UUID]] = [:]
        for (day, ids) in deferredAdditions {
            guard let source = sourceIDs[day] else { continue }
            let remaining = ids.filter { $0 != source }
            if !remaining.isEmpty { retained[day] = remaining }
        }
        self.deferredAdditions = retained.isEmpty ? nil : retained
    }
}

struct WeightCheckpoint: Equatable, Sendable {
    let sequence: Int
    let tracking: WeightTracking

    @MainActor
    func evaluate(_ page: WeightEvidencePage, requireForeground: () throws -> Void,
                  latestWeight: (String) async throws -> TrackedWeight?) async throws -> WeightEvidenceResult {
        var changes: [WeightCorrection] = []
        var deferred = tracking.deferredAdditions?.mapValues { Set($0).subtracting(page.deletedIDs) } ?? [:]
        for (day, previousID) in tracking.sourceIDs.sorted(by: { $0.key < $1.key }) {
            let wasDeleted = page.deletedIDs.contains(previousID)
            var addedIDs = page.addedIDsByDay[day, default: []]
            let isComplete = page.reportingDay.map { day < $0 } ?? true
            if isComplete { addedIDs.formUnion(deferred[day, default: []]) }
            guard wasDeleted || addedIDs.contains(where: { $0 != previousID }) else { continue }
            try requireForeground()
            let latest = try await latestWeight(day)
            try requireForeground()
            if let latest, page.deletedIDs.contains(latest.id) {
                throw HealthOutboxError.deletedWeightStillVisible
            }
            // Partial visibility can still return a different sample. Keep the saved evidence until it matches.
            if isComplete, let latest, deferred[day]?.contains(latest.id) == true {
                deferred.removeValue(forKey: day)
            }
            if !wasDeleted {
                // A new sample changes the summary only if the current read still selects it.
                guard let latest, latest.id != previousID, addedIDs.contains(latest.id) else { continue }
            }
            changes.append(WeightCorrection(day: day, previousSourceID: previousID, replacement: latest))
        }

        var canAdvance = true
        var waitsForDayEnd = false
        if let day = page.reportingDay, let previousID = tracking.sourceIDs[day] {
            let candidates = page.addedIDsToday.subtracting(page.deletedIDs).subtracting([previousID])
            let known = deferred[day, default: []]
            let combined = known.union(candidates)
            let count = deferred.values.reduce(combined.count - known.count) { $0 + $1.count }
            // If the local cache fills, leave this page readable and consume it after the reporting day closes.
            canAdvance = count <= WeightTracking.maximumDeferredAdditions
            if canAdvance { deferred[day] = combined }
            waitsForDayEnd = !combined.isEmpty
        }
        let nextAnchor = canAdvance ? page.anchor : tracking.anchor
        let ordered = deferred.filter { !$0.value.isEmpty }.mapValues { ids in
            ids.sorted { $0.uuidString < $1.uuidString }
        }
        let retained = ordered.isEmpty ? nil : ordered
        let review = changes.isEmpty ? nil : WeightReview(checkpoint: self, nextAnchor: nextAnchor,
                                                         changes: changes, deferredAdditions: retained)
        return WeightEvidenceResult(review: review, anchor: nextAnchor, deferredAdditions: retained,
                                    waitsForDayEnd: waitsForDayEnd, canAdvance: canAdvance)
    }
}

struct WeightEvidenceResult: Sendable {
    let review: WeightReview?
    let anchor: Data
    let deferredAdditions: [String: [UUID]]?
    let waitsForDayEnd: Bool
    let canAdvance: Bool
}

struct WeightCorrection: Sendable {
    let day: String
    let previousSourceID: UUID
    let replacement: TrackedWeight?
}

struct WeightReview: Sendable {
    let checkpoint: WeightCheckpoint
    let nextAnchor: Data
    let changes: [WeightCorrection]
    var deferredAdditions: [String: [UUID]]? = nil

    var needsRemovalConfirmation: Bool { changes.contains { $0.replacement == nil } }
}

/// A persistent single-batch queue. The controller serializes uploader access.
/// Scope follows the server origin and device identity across key rotation.
struct HealthOutbox {
    struct HistoryRun: Codable, Equatable, Sendable {
        let id: UUID
        let timeZone: String
    }

    struct HistoryCheckpoint: Codable, Equatable, Sendable {
        let run: HistoryRun
        let nextDate: Date
        let completed: Bool
    }

    struct WeightBatch: Codable, Equatable, Sendable {
        let timeZone: String
        let updatedDays: [String]
        let sourceIDs: [String: UUID]
        let nextAnchor: Data?
        let removedDays: [String]
        var deferredAdditions: [String: [UUID]]? = nil
    }

    struct Batch: Codable, Equatable, Sendable {
        let sequence: Int
        let idempotencyKey: String
        let body: Data
        var weight: WeightBatch? = nil
        var history: HistoryCheckpoint? = nil

        var isWeightCorrection: Bool { weight?.nextAnchor != nil }
        var reportingTimeZone: String? {
            struct ReportingTimeZone: Decodable { let timezone: String }
            return (try? JSONDecoder().decode(ReportingTimeZone.self, from: body))?.timezone
        }
    }

    struct TimeZoneRecoveryHistory: Codable, Equatable {
        let oldTimeZone: String
        let nextDate: Date?
        var savedHistoryDays: [String]? = nil
        var savedWindowEnd: Date? = nil
        var hadPendingWeightCorrection: Bool
        var needsHistoryBackfill: Bool
    }

    struct TimeZoneReviewSnapshot: Equatable {
        fileprivate let scope: String
        fileprivate let generation: String
        fileprivate let baseTimeZone: String
        let timeZone: String
        let expectedSequence: Int
        let pending: Batch?
        let history: TimeZoneRecoveryHistory
    }

    private struct TimeZoneRecovery: Codable {
        let generation: String
        let baseTimeZone: String
        let newTimeZone: String
        var history: TimeZoneRecoveryHistory
    }

    enum WeightCorrectionApproval {
        case review(WeightReview, confirmedRemovals: Bool)
        case retry(Batch)
    }

    private struct Envelope: Encodable {
        let sequence: Int
        let timezone: String
        let days: [String: WireDay]
    }

    private struct WireDay: Encodable {
        let steps: Int?
        let sleepMinutes: Int?
        let health: [String: Double?]?

        init(_ value: DailyHealthTotal, removingWeight: Bool) {
            steps = value.steps
            sleepMinutes = value.sleepMinutes
            var metrics = value.health?.mapValues(Optional.some) ?? [:]
            if removingWeight { metrics.updateValue(nil, forKey: "weightKg") }
            health = metrics.isEmpty ? nil : metrics
        }
    }

    private struct State: Codable {
        let version: Int
        let scope: String
        var acknowledgedSequence: Int
        var pending: Batch?
        var fingerprint: String?
        var weightTracking: WeightTracking?
        var historyRun: HistoryRun?
        var historyCheckpoint: HistoryCheckpoint?
        var timeZoneRecovery: TimeZoneRecovery?
    }

    // The corresponding server limits live in app/shared_server.py and app/health_store.py.
    private static let maximumSequence = (1 << 53) - 1
    private static let maximumDays = 90
    private static let maximumBodySize = 256 * 1024
    private static let metricLimits: [String: Double] = [
        "activeEnergyKcal": 100_000, "restingEnergyKcal": 100_000, "exerciseMinutes": 3_000, "standMinutes": 3_000,
        "flightsClimbed": 100_000, "walkRunKm": 20_000, "cyclingKm": 20_000, "swimmingKm": 20_000,
        "workoutMinutes": 3_000, "workoutCount": 10_000, "heartRateBpm": 1_000, "restingHeartRateBpm": 1_000,
        "walkingHeartRateBpm": 1_000, "heartRateVariabilityMs": 100_000, "respiratoryRate": 1_000,
        "bloodOxygenPct": 100, "cardioFitness": 1_000, "systolicMmHg": 1_000, "diastolicMmHg": 1_000,
        "bloodGlucoseMgDl": 10_000, "bodyTempC": 100, "wristTempC": 100, "weightKg": 2_000, "bmi": 1_000,
        "bodyFatPct": 100, "leanMassKg": 2_000, "waistCm": 2_000, "waterMl": 1_000_000,
        "dietaryEnergyKcal": 100_000, "carbohydrateG": 100_000, "proteinG": 100_000, "fatG": 100_000,
        "fiberG": 100_000, "sugarG": 100_000, "sodiumMg": 1_000_000, "caffeineMg": 100_000,
        "vitaminDUg": 100_000_000, "vitaminB12Ug": 100_000_000, "ironMg": 100_000, "calciumMg": 100_000,
        "potassiumMg": 100_000, "magnesiumMg": 100_000, "zincMg": 100_000, "vitaminCMg": 100_000,
        "mindfulMinutes": 3_000, "environmentalAudioDb": 300, "headphoneAudioDb": 300,
        "sleepLightMinutes": 1_500, "sleepDeepMinutes": 1_500, "sleepRemMinutes": 1_500, "sleepAwakeMinutes": 1_500
    ]

    private let scope: String
    private let directory: URL?

    init(origin: URL, deviceID: String, directory: URL? = nil) {
        self.scope = Self.digest(Data("\(origin.absoluteString)\n\(deviceID)".utf8))
        self.directory = directory
    }

    static func deviceID(in token: String) -> String? {
        guard token.range(of: #"\Ah1_[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\z"#, options: .regularExpression) != nil else {
            return nil
        }
        return String(token.dropFirst(3).prefix(22))
    }

    func pending() throws -> Batch? {
        try state(at: stateURL()).pending
    }

    func validatePendingReportingTimeZone(_ timeZone: String) throws {
        guard let batch = try pending() else { return }
        guard let saved = batch.reportingTimeZone, Self.validTimeZone(saved) else {
            throw HealthOutboxError.invalidState
        }
        guard timeZone == saved else { throw HealthOutboxError.pendingBatchTimeZone(saved) }
    }

    func effectiveReportingTimeZone(generation: String, baseTimeZone: String) throws
        -> (timeZone: String, history: TimeZoneRecoveryHistory?) {
        let current = try state(at: stateURL())
        guard let recovery = current.timeZoneRecovery else { return (baseTimeZone, nil) }
        guard recovery.generation == generation else { return (baseTimeZone, recovery.history) }
        guard recovery.baseTimeZone == baseTimeZone else { throw HealthOutboxError.invalidState }
        return (recovery.newTimeZone, recovery.history)
    }

    func timeZoneReviewSnapshot(generation: String, baseTimeZone: String, legacyCursor: Date?) throws
        -> TimeZoneReviewSnapshot {
        try timeZoneReviewSnapshot(state(at: stateURL()), generation: generation,
                                   baseTimeZone: baseTimeZone, legacyCursor: legacyCursor)
    }

    private func timeZoneReviewSnapshot(_ state: State, generation: String, baseTimeZone: String,
                                        legacyCursor: Date?) throws -> TimeZoneReviewSnapshot {
        guard state.acknowledgedSequence < Self.maximumSequence else { throw HealthOutboxError.sequenceExhausted }
        let previous = state.timeZoneRecovery
        let timeZone: String
        if let previous, previous.generation == generation {
            guard previous.baseTimeZone == baseTimeZone else { throw HealthOutboxError.invalidState }
            timeZone = previous.newTimeZone
        } else {
            timeZone = baseTimeZone
        }
        if let batch = state.pending, batch.reportingTimeZone != timeZone {
            throw HealthOutboxError.invalidState
        }
        let date = [state.historyCheckpoint?.nextDate, state.pending?.history?.nextDate, legacyCursor,
                    previous?.history.needsHistoryBackfill == true ? previous?.history.nextDate : nil]
            .compactMap { $0 }.filter { $0.timeIntervalSinceReferenceDate.isFinite }.first
        let pendingWindow = state.pending?.history
        var savedDays: [String]?
        if pendingWindow != nil, let pending = state.pending {
            struct SavedDays: Decodable { let days: [String: WireDayKeys] }
            struct WireDayKeys: Decodable {}
            let decoded = try JSONDecoder().decode(SavedDays.self, from: pending.body)
            savedDays = decoded.days.keys.sorted()
        }
        let history = TimeZoneRecoveryHistory(oldTimeZone: timeZone, nextDate: date,
            savedHistoryDays: savedDays ?? previous?.history.savedHistoryDays,
            savedWindowEnd: pendingWindow?.nextDate ?? previous?.history.savedWindowEnd,
            hadPendingWeightCorrection: state.pending?.isWeightCorrection == true ||
                previous?.history.hadPendingWeightCorrection == true, needsHistoryBackfill: true)
        return TimeZoneReviewSnapshot(scope: scope, generation: generation, baseTimeZone: baseTimeZone,
            timeZone: timeZone, expectedSequence: state.acknowledgedSequence + 1,
            pending: state.pending, history: history)
    }

    // The replacement, sequence, and effective timezone share one protected atomic write.
    func recoverReportingTimeZone(_ review: TimeZoneReviewSnapshot, generation: String, baseTimeZone: String,
                                  legacyCursor: Date?, newTimeZone: String,
                                  rejection: HealthTimeZoneRejection?) throws -> TimeZoneRecoveryHistory {
        let path = try stateURL()
        var state = try state(at: path)
        let current = try timeZoneReviewSnapshot(state, generation: generation,
                                               baseTimeZone: baseTimeZone, legacyCursor: legacyCursor)
        guard current == review, newTimeZone != current.timeZone,
              HealthReportingTimeZone.isValid(newTimeZone) else { throw HealthOutboxError.staleTimeZoneReview }
        if let batch = current.pending {
            guard rejection?.authorizes(batch, timeZone: newTimeZone, sequence: current.expectedSequence) == true else {
                throw HealthOutboxError.staleTimeZoneReview
            }
        } else if rejection != nil {
            throw HealthOutboxError.staleTimeZoneReview
        }
        state.pending = nil
        state.fingerprint = nil
        state.weightTracking = nil
        state.historyRun = HistoryRun(id: UUID(), timeZone: newTimeZone)
        state.historyCheckpoint = nil
        state.timeZoneRecovery = TimeZoneRecovery(generation: generation, baseTimeZone: baseTimeZone,
                                                   newTimeZone: newTimeZone, history: current.history)
        try write(state, to: path)
        return current.history
    }

    func resolveTimeZoneRecoveryHistory(timeZone: String, fullHistory: Bool) throws -> TimeZoneRecoveryHistory? {
        let path = try stateURL()
        var state = try state(at: path)
        guard var recovery = state.timeZoneRecovery else { return nil }
        // A later explicit edit may change the zone, so never complete the earlier recovery in its old zone.
        guard recovery.newTimeZone == timeZone else { return recovery.history }
        if fullHistory {
            guard recovery.history.needsHistoryBackfill else { return recovery.history }
            recovery.history.needsHistoryBackfill = false
        } else {
            guard recovery.history.hadPendingWeightCorrection else { return recovery.history }
            recovery.history.hadPendingWeightCorrection = false
        }
        state.timeZoneRecovery = recovery
        try write(state, to: path)
        return recovery.history
    }

    func weightCheckpoint(timeZone: String) throws -> WeightCheckpoint? {
        let state = try state(at: stateURL())
        guard let tracking = state.weightTracking, tracking.timeZone == timeZone else { return nil }
        return WeightCheckpoint(sequence: state.acknowledgedSequence, tracking: tracking)
    }

    func startWeightTracking(timeZone: String, anchor: Data) throws {
        let path = try stateURL()
        var state = try state(at: path)
        guard state.pending == nil else { throw HealthOutboxError.pendingBatch }
        let tracking = WeightTracking(timeZone: timeZone, anchor: anchor)
        guard Self.validTracking(tracking) else { throw HealthOutboxError.invalidBatch }
        state.weightTracking = tracking
        try write(state, to: path)
    }

    @discardableResult
    func advanceWeightTracking(_ checkpoint: WeightCheckpoint, anchor: Data,
                               deferredAdditions: [String: [UUID]]? = nil) throws -> WeightCheckpoint {
        let path = try stateURL()
        var state = try state(at: path)
        guard state.pending == nil, state.acknowledgedSequence == checkpoint.sequence,
              state.weightTracking == checkpoint.tracking else { throw HealthOutboxError.staleWeightReview }
        var updated = checkpoint.tracking
        updated.anchor = anchor
        updated.deferredAdditions = deferredAdditions
        guard Self.validTracking(updated) else { throw HealthOutboxError.invalidBatch }
        state.weightTracking = updated
        try write(state, to: path)
        return WeightCheckpoint(sequence: checkpoint.sequence, tracking: updated)
    }

    @discardableResult
    func beginHistory(timeZone: String, migrating cursor: Date? = nil, restarting: Bool = false) throws -> HistoryRun {
        guard Self.validTimeZone(timeZone) else { throw HealthOutboxError.invalidBatch }
        let path = try stateURL()
        var state = try state(at: path)
        if !restarting, let existing = state.historyRun, existing.timeZone == timeZone { return existing }
        let run = HistoryRun(id: UUID(), timeZone: timeZone)
        if state.historyRun == nil, !restarting, let cursor, cursor.timeIntervalSinceReferenceDate.isFinite {
            state.historyCheckpoint = HistoryCheckpoint(run: run, nextDate: cursor, completed: false)
        } else {
            state.historyCheckpoint = nil
        }
        state.historyRun = run
        try write(state, to: path)
        return run
    }

    func historyCheckpoint(for run: HistoryRun) throws -> HistoryCheckpoint? {
        let state = try state(at: stateURL())
        return state.historyRun == run ? state.historyCheckpoint : nil
    }

    @MainActor
    func enqueueHistoryWindow(_ checkpoint: HistoryCheckpoint, requireForeground: () throws -> Void,
                              read: () async throws -> [String: DailyHealthTotal])
        async throws -> (batch: Batch, dayCount: Int)? {
        try Task.checkCancellation()
        try requireForeground()
        let totals = try await read()
        try Task.checkCancellation()
        try requireForeground()
        guard let batch = try enqueue(totals, timeZoneIdentifier: checkpoint.run.timeZone, history: checkpoint) else {
            return nil
        }
        return (batch, totals.count)
    }

    func enqueue(_ totals: [String: DailyHealthTotal], timeZoneIdentifier: String,
                 history: HistoryCheckpoint? = nil) throws -> Batch? {
        try enqueue(totals, timeZoneIdentifier: timeZoneIdentifier, review: nil, history: history)
    }

    @MainActor
    func weightCorrectionForUpload(
        _ approval: WeightCorrectionApproval, timeZoneIdentifier: String,
        requireForeground: () throws -> Void, latestWeight: (String) async throws -> TrackedWeight?
    ) async throws -> Batch {
        try requireForeground()
        switch approval {
        case .retry(let batch):
            // A saved correction might have reached the server already. Retry its exact approved payload.
            guard batch.isWeightCorrection, batch.weight?.timeZone == timeZoneIdentifier,
                  try pending() == batch else { throw HealthOutboxError.staleWeightReview }
            return batch
        case .review(let review, let confirmedRemovals):
            guard review.checkpoint.tracking.timeZone == timeZoneIdentifier else {
                throw HealthOutboxError.staleWeightReview
            }
            guard !review.changes.isEmpty, !review.needsRemovalConfirmation || confirmedRemovals,
                  Set(review.changes.map(\.day)).count == review.changes.count else {
                throw HealthOutboxError.invalidBatch
            }
            var days: [String: DailyHealthTotal] = [:]
            for change in review.changes {
                guard review.checkpoint.tracking.sourceIDs[change.day] == change.previousSourceID else {
                    throw HealthOutboxError.staleWeightReview
                }
                let current = try await latestWeight(change.day)
                try requireForeground()
                guard current == change.replacement else {
                    throw HealthOutboxError.staleWeightReview
                }
                if let replacement = change.replacement {
                    guard replacement.id != change.previousSourceID, (0...2_000).contains(replacement.kilograms) else {
                        throw HealthOutboxError.invalidBatch
                    }
                    days[change.day] = DailyHealthTotal(steps: nil, sleepMinutes: nil,
                        health: ["weightKg": replacement.kilograms], weightSourceID: replacement.id)
                }
            }
            guard let batch = try enqueue(days, timeZoneIdentifier: timeZoneIdentifier, review: review, history: nil) else {
                throw HealthOutboxError.invalidBatch
            }
            return batch
        }
    }

    private func enqueue(_ totals: [String: DailyHealthTotal], timeZoneIdentifier: String, review: WeightReview?,
                         history: HistoryCheckpoint?) throws -> Batch? {
        let path = try stateURL()
        var state = try state(at: path)
        guard state.pending == nil else { throw HealthOutboxError.pendingBatch }
        if let review {
            guard state.acknowledgedSequence == review.checkpoint.sequence, state.weightTracking == review.checkpoint.tracking else {
                throw HealthOutboxError.staleWeightReview
            }
            guard Self.validAnchor(review.nextAnchor),
                  Self.validDeferredAdditions(review.deferredAdditions, for: review.checkpoint.tracking.sourceIDs) else {
                throw HealthOutboxError.invalidBatch
            }
        }
        var days = try usableDays(totals)
        let removed = Set(review?.changes.filter { $0.replacement == nil }.map(\.day) ?? [])
        for day in removed {
            guard Self.validDay(day) else { throw HealthOutboxError.invalidBatch }
            days[day] = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: nil)
        }
        if let history {
            guard Self.validHistoryCheckpoint(history), history.run.timeZone == timeZoneIdentifier,
                  state.historyRun == history.run else {
                throw HealthOutboxError.invalidBatch
            }
        }
        guard !days.isEmpty else {
            if let history {
                state.historyCheckpoint = history
                try write(state, to: path)
            }
            return nil
        }
        guard days.count <= Self.maximumDays, Self.validTimeZone(timeZoneIdentifier) else {
            throw HealthOutboxError.invalidBatch
        }
        guard state.acknowledgedSequence < Self.maximumSequence else { throw HealthOutboxError.sequenceExhausted }

        let sequence = state.acknowledgedSequence + 1
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let payload = days.reduce(into: [String: WireDay]()) { result, item in
            result[item.key] = WireDay(item.value, removingWeight: removed.contains(item.key))
        }
        let body = try encoder.encode(Envelope(sequence: sequence, timezone: timeZoneIdentifier, days: payload))
        guard body.count <= Self.maximumBodySize else { throw HealthOutboxError.invalidBatch }
        if state.weightTracking?.timeZone != timeZoneIdentifier { state.weightTracking = nil }
        let updated = days.keys.filter { removed.contains($0) || days[$0]?.health?["weightKg"] != nil }.sorted()
        let sourceIDs = updated.reduce(into: [String: UUID]()) { result, day in
            if let id = days[day]?.weightSourceID { result[day] = id }
        }
        let weight = state.weightTracking != nil && !updated.isEmpty
            ? WeightBatch(timeZone: timeZoneIdentifier, updatedDays: updated, sourceIDs: sourceIDs,
                nextAnchor: review?.nextAnchor, removedDays: removed.sorted(), deferredAdditions: review?.deferredAdditions) : nil
        let batch = Batch(sequence: sequence, idempotencyKey: UUID().uuidString.lowercased(), body: body,
                          weight: weight, history: history)
        state.pending = batch
        state.fingerprint = Self.fingerprint(batch)
        try write(state, to: path)
        return batch
    }

    func acknowledge(_ batch: Batch, receipt: Data) throws {
        try HealthUploadReceipt.validate(receipt, for: batch.body, sequence: batch.sequence)
        let path = try stateURL()
        var state = try state(at: path)
        guard state.pending == batch else { throw HealthOutboxError.invalidState }
        state.acknowledgedSequence = batch.sequence
        if let history = batch.history, state.historyRun == history.run { state.historyCheckpoint = history }
        if let change = batch.weight, var tracking = state.weightTracking, tracking.timeZone == change.timeZone {
            for day in change.updatedDays { tracking.sourceIDs.removeValue(forKey: day) }
            tracking.sourceIDs.merge(change.sourceIDs) { _, latest in latest }
            if let anchor = change.nextAnchor {
                tracking.anchor = anchor
                tracking.deferredAdditions = change.deferredAdditions
            }
            if tracking.sourceIDs.count > Self.maximumDays {
                let keep = Set(tracking.sourceIDs.keys.sorted().suffix(Self.maximumDays))
                tracking.sourceIDs = tracking.sourceIDs.filter { keep.contains($0.key) }
            }
            tracking.pruneDeferredAdditions()
            state.weightTracking = tracking
        }
        state.pending = nil
        state.fingerprint = nil
        try write(state, to: path)
    }

    private func usableDays(_ totals: [String: DailyHealthTotal]) throws -> [String: DailyHealthTotal] {
        var days: [String: DailyHealthTotal] = [:]
        for (day, value) in totals {
            let steps = value.steps.flatMap { (0...200_000).contains($0) ? $0 : nil }
            let sleep = value.sleepMinutes.flatMap { (0...1_440).contains($0) ? $0 : nil }
            let metrics = value.health?.filter { name, measurement in
                guard let ceiling = Self.metricLimits[name] else { return false }
                let floor: Double = name == "wristTempC" ? -100 : 0
                return measurement.isFinite && (floor...ceiling).contains(measurement)
            } ?? [:]
            guard steps != nil || sleep != nil || !metrics.isEmpty else { continue }
            guard Self.validDay(day) else {
                throw HealthOutboxError.invalidBatch
            }
            days[day] = DailyHealthTotal(steps: steps, sleepMinutes: sleep, health: metrics.isEmpty ? nil : metrics,
                weightSourceID: metrics["weightKg"] == nil ? nil : value.weightSourceID)
        }
        return days
    }

    private func stateURL() throws -> URL {
        if let directory { return directory.appendingPathComponent("\(scope).json") }
        do {
            let support = try FileManager.default.url(
                for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: false
            )
            return support.appendingPathComponent("HealthOutbox", isDirectory: true)
                .appendingPathComponent("\(scope).json")
        } catch {
            throw HealthOutboxError.storageUnavailable
        }
    }

    private func state(at path: URL) throws -> State {
        let data: Data
        do {
            data = try Data(contentsOf: path)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
            return State(version: 1, scope: scope, acknowledgedSequence: 0)
        } catch {
            throw HealthOutboxError.storageUnavailable
        }
        guard let state = try? JSONDecoder().decode(State.self, from: data),
              state.version == 1, state.scope == scope,
              (0...Self.maximumSequence).contains(state.acknowledgedSequence),
              state.timeZoneRecovery.map({
                  ($0.generation == "legacy" || UUID(uuidString: $0.generation) != nil) &&
                      Self.validTimeZone($0.baseTimeZone) && HealthReportingTimeZone.isValid($0.newTimeZone) &&
                      Self.validTimeZone($0.history.oldTimeZone) &&
                      $0.history.nextDate.map { $0.timeIntervalSinceReferenceDate.isFinite } != false &&
                      $0.history.savedWindowEnd.map { $0.timeIntervalSinceReferenceDate.isFinite } != false &&
                      $0.history.savedHistoryDays.map {
                          $0.count <= Self.maximumDays && $0.allSatisfy(Self.validDay)
                      } != false
              }) != false,
              state.weightTracking.map(Self.validTracking) != false,
              state.historyRun.map({ Self.validTimeZone($0.timeZone) }) != false,
              state.historyCheckpoint.map({ $0.run == state.historyRun && Self.validHistoryCheckpoint($0) }) != false else {
            throw HealthOutboxError.invalidState
        }
        if let pending = state.pending {
            guard state.acknowledgedSequence < Self.maximumSequence,
                  pending.sequence == state.acknowledgedSequence + 1,
                  UUID(uuidString: pending.idempotencyKey) != nil,
                  (1...Self.maximumBodySize).contains(pending.body.count), state.fingerprint == Self.fingerprint(pending),
                  pending.history.map(Self.validHistoryCheckpoint) != false,
                  Self.validBatchMetadata(pending, tracking: state.weightTracking) else {
                throw HealthOutboxError.invalidState
            }
        } else if state.fingerprint != nil {
            throw HealthOutboxError.invalidState
        }
        return state
    }

    private func write(_ state: State, to path: URL) throws {
        do {
            var folder = path.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [
                .posixPermissions: 0o700,
                .protectionKey: FileProtectionType.complete
            ])
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try folder.setResourceValues(values)
            let data = try JSONEncoder().encode(state)
            try data.write(to: path, options: [.atomic, .completeFileProtection])
        } catch {
            throw HealthOutboxError.storageUnavailable
        }
    }

    private static func fingerprint(_ batch: Batch) -> String {
        var bytes = Data("\(batch.sequence)\n\(batch.idempotencyKey)\n".utf8)
        bytes.append(batch.body)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        if let weight = batch.weight, let metadata = try? encoder.encode(weight) { bytes.append(metadata) }
        if let history = batch.history, let metadata = try? encoder.encode(history) {
            bytes.append(Data("\nhistory\n".utf8))
            bytes.append(metadata)
        }
        return digest(bytes)
    }

    private static func validHistoryCheckpoint(_ checkpoint: HistoryCheckpoint) -> Bool {
        checkpoint.nextDate.timeIntervalSinceReferenceDate.isFinite && validTimeZone(checkpoint.run.timeZone)
    }

    private static func validTimeZone(_ identifier: String) -> Bool {
        identifier.utf8.count <= 128 && TimeZone(identifier: identifier) != nil
    }

    private static func validAnchor(_ anchor: Data) -> Bool { (1...16_384).contains(anchor.count) }

    private static func validDay(_ day: String) -> Bool {
        guard day >= "1901-01-01", day.utf8.count == 10 else { return false }
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withFullDate]
        guard let parsed = formatter.date(from: day) else { return false }
        return formatter.string(from: parsed) == day
    }

    private static func validTracking(_ tracking: WeightTracking) -> Bool {
        validTimeZone(tracking.timeZone) &&
            validAnchor(tracking.anchor) && tracking.sourceIDs.count <= maximumDays &&
            tracking.sourceIDs.keys.allSatisfy(validDay) && validDeferredAdditions(tracking.deferredAdditions, for: tracking.sourceIDs)
    }

    private static func validDeferredAdditions(_ additions: [String: [UUID]]?, for tracked: [String: UUID]) -> Bool {
        guard let additions else { return true }
        return !additions.isEmpty && additions.values.reduce(0) { $0 + $1.count } <= WeightTracking.maximumDeferredAdditions &&
            additions.allSatisfy { day, ids in
                guard let prior = tracked[day], !ids.isEmpty, !ids.contains(prior), Set(ids).count == ids.count else { return false }
                return ids.elementsEqual(ids.sorted { $0.uuidString < $1.uuidString })
            }
    }

    private static func validBatchMetadata(_ batch: Batch, tracking: WeightTracking?) -> Bool {
        guard let root = (try? JSONSerialization.jsonObject(with: batch.body)) as? [String: Any],
              let days = root["days"] as? [String: [String: Any]] else { return false }
        if let history = batch.history, batch.isWeightCorrection || root["timezone"] as? String != history.run.timeZone {
            return false
        }
        var touched = Set<String>()
        var removed = Set<String>()
        for (day, payload) in days {
            guard let health = payload["health"] as? [String: Any], let weight = health["weightKg"] else { continue }
            touched.insert(day)
            if weight is NSNull { removed.insert(day) }
        }
        guard let weight = batch.weight else { return removed.isEmpty }
        guard let tracking, tracking.timeZone == weight.timeZone else { return false }
        return root["timezone"] as? String == weight.timeZone &&
            touched.count <= maximumDays && touched.allSatisfy(validDay) && weight.updatedDays == touched.sorted() &&
            weight.removedDays == removed.sorted() && Set(weight.sourceIDs.keys).isSubset(of: touched.subtracting(removed)) &&
            ((removed.isEmpty && weight.deferredAdditions == nil) || weight.nextAnchor != nil) &&
            weight.nextAnchor.map(validAnchor) != false && validDeferredAdditions(weight.deferredAdditions, for: tracking.sourceIDs)
    }

    private static func digest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}

enum HealthUploadReceipt {
    private static let maximumResponseBytes = 4_096

    static func validate(_ response: Data, for request: Data, sequence: Int? = nil) throws {
        guard response.count <= maximumResponseBytes,
              let receipt = (try? JSONSerialization.jsonObject(with: response)) as? [String: Any],
              let request = (try? JSONSerialization.jsonObject(with: request)) as? [String: Any],
              let sent = request["days"] as? [String: [String: Any]], !sent.isEmpty,
              let updated = integer(receipt["daysUpdated"]), (0...sent.count).contains(updated),
              let timestamp = receipt["lastSync"] as? String, validTimestamp(timestamp) else {
            throw HealthOutboxError.invalidReceipt
        }

        if let sequence {
            guard integer(receipt["sequence"]) == sequence else { throw HealthOutboxError.invalidReceipt }
        } else if let value = receipt["sequence"], !(value is NSNull), integer(value) == nil {
            throw HealthOutboxError.invalidReceipt
        }
    }

    private static func integer(_ value: Any?) -> Int? {
        guard let number = value as? NSNumber, CFGetTypeID(number) == CFNumberGetTypeID() else { return nil }
        // JSONDecoder can coerce integral floating-point values such as 1.0 or 1e0 to Int.
        let kind = String(cString: number.objCType)
        guard kind != "d", kind != "f" else { return nil }
        return Int(number.stringValue)
    }

    private static func validTimestamp(_ value: String) -> Bool {
        // Foundation's ISO parsers can normalize invalid dates and ignore a trailing suffix.
        let dateAndClock = #"\A[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt](?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"#
        let fractionAndZone = #"(?:\.[0-9]{1,9})?(?:[Zz]|[+-](?:(?:0[0-9]|1[0-7]):[0-5][0-9]|18:00))\z"#
        guard value.range(of: dateAndClock + fractionAndZone, options: .regularExpression) != nil else { return false }
        let date = value.prefix(10).split(separator: "-")
        guard let year = Int(date[0]), year > 0,
              let month = Int(date[1]), (1...12).contains(month), let day = Int(date[2]) else { return false }
        // ISO 8601 uses Gregorian dates even before the historical Gregorian calendar switch.
        let leapYear = year.isMultiple(of: 4) && (!year.isMultiple(of: 100) || year.isMultiple(of: 400))
        let monthLengths = [31, leapYear ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        return (1...monthLengths[month - 1]).contains(day)
    }
}
