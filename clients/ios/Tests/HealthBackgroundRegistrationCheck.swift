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
struct HealthBackgroundRegistrationCheck {
    private static let routes = ["steps", "sleep", "workouts"]

    static func main() async {
        DispatchQueue.global().asyncAfter(deadline: .now() + 30) {
            fatalError("Health background registration regression did not finish")
        }
        await duplicateActivationsShareOneRegistrationPass()
        await subsequentActivationRetriesOnlyUnconfirmedRoutes()
        await relaunchReassertsSelectedRoutes()
        await turningOffWinsAfterOutstandingEnableCompletes()
        await failedStopCanBeRetried()
        print("Five Health background registration checks passed.")
    }

    private static func duplicateActivationsShareOneRegistrationPass() async {
        let registration = HealthBackgroundRegistration<String>()
        let enteredEnable = Gate()
        let finishEnable = Gate()
        let enteredDuplicate = Gate()
        var enabled: [String] = []
        let first = Task {
            await registration.registerMissing(routes) { route in
                enabled.append(route)
                if route == "steps" {
                    enteredEnable.open()
                    await finishEnable.wait()
                }
                return true
            }
        }
        await enteredEnable.wait()
        let second = Task {
            enteredDuplicate.open()
            return await registration.registerMissing(routes) { _ in
                preconditionFailure("An overlapping lifecycle event should share the outstanding registration")
            }
        }
        await enteredDuplicate.wait()
        finishEnable.open()
        let results = await [first.value, second.value]
        precondition(results == [true, true])
        precondition(enabled == routes)
    }

    private static func subsequentActivationRetriesOnlyUnconfirmedRoutes() async {
        let registration = HealthBackgroundRegistration<String>()
        let first = await registration.registerMissing(routes) { $0 != "sleep" }
        precondition(first == false)
        var retried: [String] = []
        let second = await registration.registerMissing(routes) { route in
            retried.append(route)
            return true
        }
        precondition(second == true && retried == ["sleep"])
        let subsequent = await registration.registerMissing(routes) { _ in
            preconditionFailure("Already confirmed delivery should not be registered again")
        }
        precondition(subsequent == true)
    }

    private static func relaunchReassertsSelectedRoutes() async {
        // The saved automatic choice is retained across app processes; prior SDK callbacks are not.
        let firstProcess = HealthBackgroundRegistration<String>()
        let first = await firstProcess.registerMissing(routes) { $0 != "workouts" }
        precondition(first == false)
        let relaunched = HealthBackgroundRegistration<String>()
        var enabled: [String] = []
        let second = await relaunched.registerMissing(routes) { route in
            enabled.append(route)
            return true
        }
        precondition(second == true && enabled == routes)
    }

    private static func turningOffWinsAfterOutstandingEnableCompletes() async {
        let registration = HealthBackgroundRegistration<String>()
        let enteredEnable = Gate()
        let finishEnable = Gate()
        let enteredStop = Gate()
        var events: [String] = []
        let enabling = Task {
            await registration.registerMissing(routes) { route in
                events.append("enable \(route)")
                enteredEnable.open()
                await finishEnable.wait()
                events.append("finished \(route)")
                return true
            }
        }
        await enteredEnable.wait()
        let disabling = Task {
            enteredStop.open()
            await registration.stop(routes, disable: { route in
                events.append("disable \(route)")
                return true
            }, didFinish: { stopped in
                precondition(stopped)
                events.append("stopped")
            })
        }
        await enteredStop.wait()
        let duringOptOut = await registration.registerMissing(routes) { _ in
            preconditionFailure("A foreground event during opt-out must not register delivery")
        }
        precondition(duringOptOut == nil && events == ["enable steps"])
        await registration.stop(routes, disable: { _ in
            preconditionFailure("A second lifecycle event must not start a parallel stop")
        }, didFinish: { _ in
            preconditionFailure("Only the first stop owns its result")
        })
        let reenabled = Task {
            await registration.waitForStop()
            return await registration.registerMissing(routes) { route in
                events.append("enable \(route)")
                return true
            }
        }
        finishEnable.open()
        let cancelled = await enabling.value
        await disabling.value
        let enabledAgain = await reenabled.value
        precondition(cancelled == nil)
        precondition(enabledAgain == true)
        precondition(events == ["enable steps", "finished steps", "disable steps", "disable sleep", "disable workouts", "stopped"]
                     + routes.map { "enable \($0)" })
    }

    private static func failedStopCanBeRetried() async {
        let registration = HealthBackgroundRegistration<String>()
        var attempted: [String] = []
        var outcomes: [Bool] = []
        await registration.stop(routes, disable: { route in
            attempted.append(route)
            return route != "sleep"
        }, didFinish: { outcomes.append($0) })
        precondition(attempted == routes && outcomes == [false])

        // A later lifecycle event can clear the persisted cleanup request after every route confirms.
        await registration.stop(routes, disable: { route in
            attempted.append(route)
            return true
        }, didFinish: { outcomes.append($0) })
        precondition(attempted == routes + routes && outcomes == [false, true])
    }
}
