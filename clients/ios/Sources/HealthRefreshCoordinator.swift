import Foundation

enum HealthRefreshReason {
    case manual, foreground, unlock, observer

    fileprivate var requiresFreshRead: Bool { self == .observer || self == .unlock }

    fileprivate func wantsFreshRead(lastSync: Date?, now: Date) -> Bool {
        self != .foreground || lastSync.map { now.timeIntervalSince($0) >= 300 } != false
    }
}

@MainActor
final class HealthRefreshAttempt {
    private(set) var wantsFreshRead: Bool
    private var readingStarted = false

    fileprivate init(wantsFreshRead: Bool) {
        self.wantsFreshRead = wantsFreshRead
    }

    fileprivate func requireFreshRead() -> Bool {
        guard !readingStarted else { return false }
        wantsFreshRead = true
        return true
    }

    func beginFreshRead() {
        readingStarted = true
    }
}

@MainActor
final class HealthRefreshCoordinator {
    typealias Operation = @MainActor (HealthRefreshAttempt) async -> Void

    private struct Scheduled {
        let attempt: HealthRefreshAttempt
        let task: Task<Void, Never>
    }

    private var running: Scheduled?
    private var next: Scheduled?

    var isBusy: Bool { running != nil }

    func request(reason: HealthRefreshReason, lastSync: Date?, now: Date = .now,
                 run: @escaping Operation) -> Task<Void, Never> {
        if let running {
            guard reason.requiresFreshRead else { return running.task }
            if running.attempt.requireFreshRead() { return running.task }
            // The current HealthKit read may have taken its snapshot before this notification.
            if let next { return next.task }
            let followUp = schedule(wantsFreshRead: true, after: running.task, run: run)
            next = followUp
            return followUp.task
        }

        let scheduled = schedule(wantsFreshRead: reason.wantsFreshRead(lastSync: lastSync, now: now),
                                 after: nil, run: run)
        running = scheduled
        return scheduled.task
    }

    func waitForScheduledWork() async {
        await (next ?? running)?.task.value
    }

    func cancel() {
        next?.task.cancel()
        running?.task.cancel()
    }

    private func schedule(wantsFreshRead: Bool, after previous: Task<Void, Never>?,
                          run: @escaping Operation) -> Scheduled {
        let attempt = HealthRefreshAttempt(wantsFreshRead: wantsFreshRead)
        let task = Task { [weak self] in
            await previous?.value
            defer { self?.finish(attempt) }
            guard !Task.isCancelled else { return }
            await run(attempt)
        }
        return Scheduled(attempt: attempt, task: task)
    }

    private func finish(_ attempt: HealthRefreshAttempt) {
        guard running?.attempt === attempt else { return }
        running = next
        next = nil
    }
}
