import Foundation
import HealthKit

@main
struct HealthAccessRequestCheck {
    static func main() throws {
        verifiesBackgroundRoutesUseExistingReadTypes()
        verifiesPreflightUsesOnlyTheWaitingAttempt()
        verifiesLateConsent()
        verifiesSupersededAttemptCannotResolveRetry()
        verifiesOnlyMatchingWaitingRequestCanTimeOut()
        verifiesConnectionChangeInvalidatesLateAttempt()
        try verifiesInterruptedRequestsKeepTheSavedHistory()
        try verifiesCompletedAccessWaitsForTheSavedReceipt(choicesAlreadySet: false)
        try verifiesCompletedAccessWaitsForTheSavedReceipt(choicesAlreadySet: true)
        try verifiesLegacyRestartIsScoped()
        print("Ten checks passed for HealthKit background routes, permission requests, and history retention.")
    }

    private static func verifiesBackgroundRoutesUseExistingReadTypes() {
        let expected: Set<HKSampleType> = [HKQuantityType(.stepCount), HKCategoryType(.sleepAnalysis),
                                           HKWorkoutType.workoutType(), HKQuantityType(.bodyMass)]
        let routes = HealthTotals.observerTypes
        precondition(routes.count == expected.count && Set(routes) == expected)
        precondition(Set(HealthTotals.sampleTypes).isSuperset(of: expected))
    }

    private static func verifiesPreflightUsesOnlyTheWaitingAttempt() {
        var state = HealthAccessRequest.idle
        let attempt = state.begin()!
        precondition(state.nextStep(for: attempt, status: .shouldRequest, lookupFailed: false) == .requestAuthorization)
        precondition(state.nextStep(for: attempt, status: .unknown, lookupFailed: false) == .requestAuthorization)
        precondition(state.nextStep(for: attempt, status: .unnecessary, lookupFailed: true) == .requestAuthorization)
        precondition(state.nextStep(for: attempt, status: .unnecessary, lookupFailed: false) == .manageExistingChoices)
        precondition(state.waitingAttempt == attempt)

        precondition(state.timeOut(attempt))
        precondition(state.nextStep(for: attempt, status: .shouldRequest, lookupFailed: false) == nil)
        precondition(state.nextStep(for: attempt, status: .unnecessary, lookupFailed: false) == nil)
        let retry = state.begin()!
        precondition(state.nextStep(for: attempt, status: .unknown, lookupFailed: true) == nil)
        precondition(state.nextStep(for: retry, status: .shouldRequest, lookupFailed: false) == .requestAuthorization)
    }

    private static func verifiesLateConsent() {
        var state = HealthAccessRequest.idle
        let attempt = state.begin()!
        precondition(state.begin() == nil)
        precondition(state.timeOut(attempt))
        precondition(state.waitingAttempt == nil)
        var completions = 0
        precondition(state.finish(attempt, result: .success(true)) { completions += 1 } == .afterTimeout)
        precondition(state == .idle)
        precondition(state.finish(attempt, result: .success(true)) { completions += 1 } == nil)
        precondition(completions == 1)
        precondition(state.begin() != nil)
    }

    private static func verifiesSupersededAttemptCannotResolveRetry() {
        var state = HealthAccessRequest.idle
        let previous = state.begin()!
        precondition(state.timeOut(previous))
        let retry = state.begin()!
        precondition(previous != retry)
        precondition(state.finish(previous, result: .success(true)) { preconditionFailure("Stale consent") } == nil)
        precondition(state.waitingAttempt == retry)
        precondition(state.finish(retry, result: .success(false)) { preconditionFailure("Unexpected completion") } == .waiting)
        precondition(state == .idle)
        precondition(state.finish(retry, result: .success(true)) { preconditionFailure("Repeated completion") } == nil)
        precondition(state.begin() != nil)
    }

    private static func verifiesOnlyMatchingWaitingRequestCanTimeOut() {
        var state = HealthAccessRequest.idle
        let attempt = state.begin()!
        precondition(!state.timeOut(UUID()))
        precondition(state.waitingAttempt == attempt)
        precondition(state.timeOut(attempt))
        precondition(!state.timeOut(attempt))
        precondition(state.finish(attempt, result: .success(false)) { preconditionFailure("Unexpected completion") } == .afterTimeout)
    }

    private static func verifiesConnectionChangeInvalidatesLateAttempt() {
        var state = HealthAccessRequest.idle
        let attempt = state.begin()!
        precondition(state.timeOut(attempt))
        state = .idle
        precondition(state.finish(attempt, result: .success(true)) { preconditionFailure("Old connection") } == nil)
        precondition(state == .idle)
    }

    private static let origin = URL(string: "https://fitness.example.org")!
    private static let deviceID = String(repeating: "d", count: 22)
    private static let nextDate = ISO8601DateFormatter().date(from: "2026-03-02T00:00:00Z")!
    private static let scope = HealthHistoryAccess.Scope(origin: origin, timeZone: "UTC", deviceID: deviceID)
    private static let receipt = Data(#"{"sequence":1,"lastSync":"2026-03-02T01:00:00Z","daysUpdated":1}"#.utf8)

    private static func withHistory(_ test: (HealthHistoryAccess, UserDefaults, HealthOutbox) throws -> Void) throws {
        let suite = "FitnessHostPermissionTest.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer {
            defaults.removePersistentDomain(forName: suite)
            try? FileManager.default.removeItem(at: directory)
        }
        try test(HealthHistoryAccess(defaults: defaults), defaults,
                 HealthOutbox(origin: origin, deviceID: deviceID, directory: directory))
    }

    private static func stage(_ outbox: HealthOutbox) throws -> (HealthOutbox.HistoryCheckpoint, HealthOutbox.Batch) {
        let start = nextDate.addingTimeInterval(-86_400)
        let run = try outbox.beginHistory(timeZone: "UTC", migrating: start)
        let saved = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: nextDate, completed: false)
        let batch = try outbox.enqueue(["2026-03-01": DailyHealthTotal(steps: 3_000, sleepMinutes: nil, health: nil)],
                                       timeZoneIdentifier: "UTC", history: next)!
        return (saved, batch)
    }

    private static func verifiesInterruptedRequestsKeepTheSavedHistory() throws {
        enum ProviderError: Error { case unavailable }
        let responses: [Result<Bool, Error>?] = [.success(false), .failure(ProviderError.unavailable), nil, .success(false)]
        for (index, response) in responses.enumerated() {
            try withHistory { access, defaults, outbox in
                let (saved, batch) = try stage(outbox)
                defaults.set(saved.nextDate, forKey: HealthHistoryAccess.legacyCursorKey)
                var request = HealthAccessRequest.idle
                let attempt = request.begin()!
                if index >= 2 { precondition(request.timeOut(attempt)) }
                if let response {
                    _ = request.finish(attempt, result: response) { access.requestRestart(for: scope) }
                }

                let checkpoint = try outbox.historyCheckpoint(for: saved.run)
                let pending = try outbox.pending()
                precondition(checkpoint == saved && pending == batch)
                precondition(defaults.object(forKey: HealthHistoryAccess.legacyCursorKey) as? Date == saved.nextDate)
                try outbox.acknowledge(batch, receipt: receipt)
                let resumed = try access.begin(for: scope, outbox: outbox)
                let accepted = try outbox.historyCheckpoint(for: saved.run)
                precondition(resumed.run == saved.run && accepted == batch.history)
            }
        }
    }

    private static func verifiesCompletedAccessWaitsForTheSavedReceipt(choicesAlreadySet: Bool) throws {
        try withHistory { access, defaults, outbox in
            let (saved, batch) = try stage(outbox)
            defaults.set(saved.nextDate, forKey: HealthHistoryAccess.legacyCursorKey)
            var request = HealthAccessRequest.idle
            let attempt = request.begin()!
            let completion: HealthAccessRequest.Completion
            if choicesAlreadySet {
                precondition(request.nextStep(for: attempt, status: .unnecessary, lookupFailed: false) == .manageExistingChoices)
                completion = .waiting
            } else {
                precondition(request.timeOut(attempt))
                completion = .afterTimeout
            }
            precondition(request.finish(attempt, result: .success(true)) { access.requestRestart(for: scope) } == completion)

            // Recreate the settings adapter before entering history to exercise persisted restart intent.
            let reopened = HealthHistoryAccess(defaults: defaults)
            do {
                _ = try reopened.begin(for: scope, outbox: outbox)
                preconditionFailure("A reviewed permission change must wait for the pending upload.")
            } catch HealthOutboxError.pendingBatch {
                let checkpoint = try outbox.historyCheckpoint(for: saved.run)
                let pending = try outbox.pending()
                precondition(checkpoint == saved && pending == batch)
            }
            try outbox.acknowledge(batch, receipt: receipt)
            let accepted = try outbox.historyCheckpoint(for: saved.run)
            precondition(accepted == batch.history)
            let restarted = try reopened.begin(for: scope, outbox: outbox)
            precondition(restarted.run != nil && restarted.run != saved.run && restarted.legacyCursor == nil)
            let checkpoint = try outbox.historyCheckpoint(for: restarted.run!)
            let existing = try reopened.begin(for: scope, outbox: outbox)
            precondition(checkpoint == nil && existing.run == restarted.run && existing.legacyCursor == nil)
        }
    }

    private static func verifiesLegacyRestartIsScoped() throws {
        try withHistory { access, defaults, _ in
            defaults.set(nextDate, forKey: HealthHistoryAccess.legacyCursorKey)
            let legacy = HealthHistoryAccess.Scope(origin: origin, timeZone: "UTC", deviceID: nil)
            var request = HealthAccessRequest.idle
            let attempt = request.begin()!
            precondition(request.finish(attempt, result: .success(true)) { access.requestRestart(for: legacy) } == .waiting)
            let otherOrigin = URL(string: "https://other.example.org")!
            let unrelated = [scope, HealthHistoryAccess.Scope(origin: otherOrigin, timeZone: "UTC", deviceID: nil),
                             HealthHistoryAccess.Scope(origin: origin, timeZone: "Europe/Rome", deviceID: nil)]
            for other in unrelated {
                let history = try access.begin(for: other, outbox: nil)
                precondition(history.legacyCursor == nextDate)
            }
            let restarted = try access.begin(for: legacy, outbox: nil)
            precondition(restarted.run == nil && restarted.legacyCursor == nil)
            precondition(defaults.object(forKey: HealthHistoryAccess.legacyCursorKey) == nil)

            defaults.set(nextDate, forKey: HealthHistoryAccess.legacyCursorKey)
            access.requestRestart(for: legacy)
            access.clearRestart()
            let disconnected = try access.begin(for: legacy, outbox: nil)
            precondition(disconnected.legacyCursor == nextDate)
        }
    }
}
