import Foundation

@MainActor
private final class Gate {
    private var opened = false
    private var waiter: CheckedContinuation<Void, Never>?

    func wait() async {
        guard !opened else { return }
        await withCheckedContinuation { waiter = $0 }
    }

    func open() {
        opened = true
        waiter?.resume()
        waiter = nil
    }
}

@main
@MainActor
struct HealthRefreshCheck {
    private static let now = Date(timeIntervalSince1970: 60_000)
    private static let recentSync = now.addingTimeInterval(-30)

    static func main() async {
        DispatchQueue.global().asyncAfter(deadline: .now() + 30) {
            fatalError("Health refresh regression did not finish")
        }
        await foregroundThrottleAndImportantReasons()
        await coalesceBeforeRead()
        await followUpAfterReadStarts()
        await cancellationStopsQueuedAttempt()
        print("Four Health refresh scheduling checks passed.")
    }

    private static func foregroundThrottleAndImportantReasons() async {
        let coordinator = HealthRefreshCoordinator()
        let cases: [(HealthRefreshReason, Date?, Bool)] = [
            (.foreground, recentSync, false),
            (.foreground, now.addingTimeInterval(-300), true),
            (.foreground, nil, true),
            (.manual, recentSync, true),
            (.observer, recentSync, true),
            (.unlock, recentSync, true),
        ]
        for (reason, previous, shouldRead) in cases {
            await coordinator.request(reason: reason, lastSync: previous, now: now) { attempt in
                precondition(attempt.wantsFreshRead == shouldRead)
            }.value
            precondition(!coordinator.isBusy)
        }
    }

    private static func coalesceBeforeRead() async {
        let coordinator = HealthRefreshCoordinator()
        let entered = Gate()
        let allowRead = Gate()
        var readings = 0
        let foreground = coordinator.request(reason: .foreground, lastSync: recentSync, now: now) { attempt in
            precondition(!attempt.wantsFreshRead)
            entered.open()
            await allowRead.wait()
            precondition(attempt.wantsFreshRead)
            attempt.beginFreshRead()
            readings += 1
        }
        await entered.wait()
        let observer = coordinator.request(reason: .observer, lastSync: recentSync, now: now) { _ in
            preconditionFailure("An observer before the read should share the scheduled attempt")
        }
        let unlock = coordinator.request(reason: .unlock, lastSync: recentSync, now: now) { _ in
            preconditionFailure("Unlock should also share the upcoming read")
        }
        allowRead.open()
        await observer.value
        await unlock.value
        await foreground.value
        precondition(readings == 1 && !coordinator.isBusy)
    }

    private static func followUpAfterReadStarts() async {
        let coordinator = HealthRefreshCoordinator()
        let firstReadStarted = Gate()
        let finishFirstRead = Gate()
        let followUpStarted = Gate()
        let finishFollowUp = Gate()
        var readings = 0
        let first = coordinator.request(reason: .manual, lastSync: recentSync, now: now) { attempt in
            attempt.beginFreshRead()
            readings += 1
            firstReadStarted.open()
            await finishFirstRead.wait()
        }
        await firstReadStarted.wait()
        let observer = coordinator.request(reason: .observer, lastSync: recentSync, now: now) { attempt in
            precondition(attempt.wantsFreshRead)
            attempt.beginFreshRead()
            readings += 1
            followUpStarted.open()
            await finishFollowUp.wait()
        }
        let anotherObserver = coordinator.request(reason: .observer, lastSync: recentSync, now: now) { _ in
            preconditionFailure("Multiple observers should share one pending follow-up")
        }
        let unlock = coordinator.request(reason: .unlock, lastSync: recentSync, now: now) { _ in
            preconditionFailure("Unlock should share the pending follow-up")
        }
        let foreground = coordinator.request(reason: .foreground, lastSync: recentSync, now: now) { _ in
            preconditionFailure("Foreground activation should share the existing work")
        }
        var completedCallbacks = 0
        let waiters = [observer, anotherObserver, unlock].map { scheduled in
            Task {
                await scheduled.value
                completedCallbacks += 1
            }
        }
        finishFirstRead.open()
        await foreground.value
        await first.value
        await followUpStarted.wait()
        precondition(readings == 2 && completedCallbacks == 0)
        finishFollowUp.open()
        for waiter in waiters { await waiter.value }
        precondition(completedCallbacks == 3 && !coordinator.isBusy)
    }

    private static func cancellationStopsQueuedAttempt() async {
        let coordinator = HealthRefreshCoordinator()
        let started = Gate()
        let finish = Gate()
        let first = coordinator.request(reason: .observer, lastSync: recentSync, now: now) { attempt in
            attempt.beginFreshRead()
            started.open()
            await finish.wait()
            precondition(Task.isCancelled)
        }
        await started.wait()
        let pending = coordinator.request(reason: .observer, lastSync: recentSync, now: now) { _ in
            preconditionFailure("The follow-up must not read after sync is turned off")
        }
        coordinator.cancel()
        finish.open()
        await pending.value
        await first.value
        precondition(!coordinator.isBusy)
    }
}
