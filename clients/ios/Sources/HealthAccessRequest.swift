import CryptoKit
import Foundation
import HealthKit

enum HealthAccessRequest: Equatable {
    enum NextStep: Equatable {
        case requestAuthorization, manageExistingChoices
    }

    enum Completion: Equatable {
        case waiting, afterTimeout
    }

    case idle
    case waiting(UUID)
    case timedOut(UUID)

    var waitingAttempt: UUID? {
        guard case .waiting(let attempt) = self else { return nil }
        return attempt
    }

    mutating func begin() -> UUID? {
        guard waitingAttempt == nil else { return nil }
        let attempt = UUID()
        self = .waiting(attempt)
        return attempt
    }

    mutating func timeOut(_ attempt: UUID) -> Bool {
        guard self == .waiting(attempt) else { return false }
        self = .timedOut(attempt)
        return true
    }

    func nextStep(for attempt: UUID, status: HKAuthorizationRequestStatus, lookupFailed: Bool) -> NextStep? {
        // A delayed status lookup must never start a permission sheet for an expired attempt.
        guard waitingAttempt == attempt else { return nil }
        return status == .unnecessary && !lookupFailed ? .manageExistingChoices : .requestAuthorization
    }

    mutating func finish(_ attempt: UUID, result: Result<Bool, Error>, whenCompleted: () -> Void) -> Completion? {
        let completion: Completion
        switch self {
        case .waiting(attempt):
            completion = .waiting
        case .timedOut(attempt):
            completion = .afterTimeout
        default:
            return nil
        }
        self = .idle
        if case .success(true) = result { whenCompleted() }
        return completion
    }
}

/// A completed permission request can expose older dates. Restart the scan at its next safe entry point.
struct HealthHistoryAccess {
    struct Scope: Sendable {
        let timeZone: String
        fileprivate let identifier: Data

        init(origin: URL, timeZone: String, deviceID: String?) {
            self.timeZone = timeZone
            let identity = "\(origin.absoluteString)\n\(timeZone)\n\(deviceID ?? "")"
            identifier = Data(SHA256.hash(data: Data(identity.utf8)))
        }
    }

    static let legacyCursorKey = "nextHealthHistoryDay"
    private static let restartKey = "healthHistoryRestartAfterAccessRequest"
    private let defaults: UserDefaults

    init(defaults: UserDefaults) {
        self.defaults = defaults
    }

    func requestRestart(for scope: Scope) {
        defaults.set(scope.identifier, forKey: Self.restartKey)
    }

    func clearRestart() {
        defaults.removeObject(forKey: Self.restartKey)
    }

    func begin(for scope: Scope, outbox: HealthOutbox?) throws -> (run: HealthOutbox.HistoryRun?, legacyCursor: Date?) {
        let restarting = defaults.data(forKey: Self.restartKey) == scope.identifier
        let cursor = restarting ? nil : defaults.object(forKey: Self.legacyCursorKey) as? Date
        if restarting, let outbox, try outbox.pending() != nil {
            throw HealthOutboxError.pendingBatch
        }
        let run = try outbox?.beginHistory(timeZone: scope.timeZone, migrating: cursor, restarting: restarting)
        if restarting {
            defaults.removeObject(forKey: Self.legacyCursorKey)
            clearRestart()
        }
        return (run, cursor)
    }
}
