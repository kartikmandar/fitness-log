import Foundation

@MainActor
final class HealthBackgroundRegistration<Route: Hashable> {
    private var registered: Set<Route> = []
    private var pending: Task<Void, Never>?
    private var stopping: Task<Void, Never>?
    private var generation = 0

    func registerMissing(_ routes: [Route], enable: @escaping @MainActor (Route) async -> Bool) async -> Bool? {
        guard stopping == nil else { return nil }
        let currentGeneration = generation
        if pending == nil {
            let missing = routes.filter { !registered.contains($0) }
            guard !missing.isEmpty else { return true }
            pending = Task { [weak self] in
                guard let self else { return }
                defer { self.pending = nil }
                for route in missing {
                    guard !Task.isCancelled else { return }
                    if await enable(route), !Task.isCancelled { self.registered.insert(route) }
                }
            }
        }
        await pending?.value
        guard currentGeneration == generation else { return nil }
        return registered.isSuperset(of: routes)
    }

    func stop(
        _ routes: [Route],
        disable: @escaping @MainActor (Route) async -> Bool,
        didFinish: @escaping @MainActor (Bool) -> Void
    ) async {
        guard stopping == nil else { return }
        generation &+= 1
        pending?.cancel()
        stopping = Task { [weak self] in
            guard let self else { return }
            // HealthKit may still finish an enable already submitted to the OS.
            await self.pending?.value
            var allDisabled = true
            for route in routes {
                if !(await disable(route)) { allDisabled = false }
            }
            self.registered.removeAll()
            didFinish(allDisabled)
            self.stopping = nil
        }
        await waitForStop()
    }

    func waitForStop() async {
        await stopping?.value
    }
}
