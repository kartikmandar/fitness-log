import Foundation

private struct FixtureSeed: Decodable {
    let origin: URL
    let deviceID: String
    let day: String
    let timezone: String
    let weightKg: Double
}

@main
struct SeedPendingCorrection {
    @MainActor
    static func main() async throws {
        guard CommandLine.arguments.count == 3 else { throw Failure.invalidInputs }
        let manifest = URL(fileURLWithPath: CommandLine.arguments[1])
        let destination = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        let seed = try JSONDecoder().decode(FixtureSeed.self, from: Data(contentsOf: manifest))
        guard seed.origin.scheme == "https", seed.origin.host == "127.0.0.1", seed.origin.port != nil,
              seed.origin.path.isEmpty, seed.origin.query == nil, seed.origin.fragment == nil,
              seed.origin.user == nil, seed.origin.password == nil, seed.timezone == "UTC",
              seed.deviceID.range(of: #"\A[A-Za-z0-9_-]{22}\z"#, options: .regularExpression) != nil,
              seed.weightKg.isFinite, seed.weightKg > 0,
              !FileManager.default.fileExists(atPath: destination.path) else { throw Failure.invalidInputs }

        let queue = HealthOutbox(origin: seed.origin, deviceID: seed.deviceID, directory: destination)
        let syntheticSource = UUID()
        let baseline = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["weightKg": seed.weightKg],
                                        weightSourceID: syntheticSource)
        try queue.startWeightTracking(timeZone: seed.timezone, anchor: Data([1]))
        guard let initial = try queue.enqueue([seed.day: baseline], timeZoneIdentifier: seed.timezone),
              initial.sequence == 1 else { throw Failure.invalidState }
        let receipt = Data("{\"sequence\":\(initial.sequence),\"lastSync\":\"2026-02-01T10:00:00.000Z\",\"daysUpdated\":1}".utf8)
        try queue.acknowledge(initial, receipt: receipt)
        let next = WeightEvidencePage(anchor: Data([2]), addedIDsByDay: [:], deletedIDs: [syntheticSource], hasMore: true)
        guard let checkpoint = try queue.weightCheckpoint(timeZone: seed.timezone),
              let review = try await checkpoint.evaluate(next, requireForeground: {}, latestWeight: { _ in nil }).review,
              review.changes.map(\.day) == [seed.day] else { throw Failure.invalidState }
        let approved = try await queue.weightCorrectionForUpload(.review(review, confirmedRemovals: true),
            timeZoneIdentifier: seed.timezone, requireForeground: {}) { _ in nil }
        guard approved.sequence == 2, approved.isWeightCorrection,
              try queue.pending() == approved else { throw Failure.invalidState }
        print("Prepared a synthetic approved correction at sequence 2 using the production outbox writer.")
    }

    private enum Failure: Error {
        case invalidInputs
        case invalidState
    }
}
