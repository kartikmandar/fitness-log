import Foundation

struct BodyMassFixtureManifest {
    enum Action: String, Decodable {
        case write, remove
    }

    enum Scenario: String, Decodable {
        case automaticLifecycle = "automatic-lifecycle"
    }

    enum SampleID: String, Decodable {
        case baseline, replacement, background, manual, recovery

        var title: String {
            switch self {
            case .baseline: "Baseline"
            case .replacement: "Later reading"
            case .background: "Background reading"
            case .manual: "Manual sync reading"
            case .recovery: "Recovery reading"
            }
        }
    }

    struct Sample {
        let identifier: SampleID
        let date: Date
        let centikilograms: Int

        var kilograms: Double { Double(centikilograms) / 100 }
    }

    private struct Input: Decodable {
        struct Row: Decodable {
            let identifier: SampleID
            let date: String
            let kilograms: Decimal
        }

        let version: Int
        let fixtureRunId: String
        let seedBeforeSequence: Int
        let reportingTimeZone: String
        let scenario: Scenario?
        let action: Action
        let samples: [Row]
    }

    enum LoadError: LocalizedError {
        case invalidFile, invalidSamples

        var errorDescription: String? {
            switch self {
            case .invalidFile: "Choose a version 1 Body Mass manifest from the disposable Fitness Log fixture."
            case .invalidSamples: "The manifest does not describe the expected Body Mass samples for a completed reporting day."
            }
        }
    }

    static let maximumFileBytes = 8_192
    let runID: UUID
    let sequence: Int
    let timeZone: TimeZone
    let scenario: Scenario?
    let action: Action
    let samples: [Sample]

    var cleanupTag: String {
        let run = runID.uuidString.lowercased()
        if let scenario { return "fitness-log-body-mass-qa/\(scenario.rawValue)/\(run)" }
        return "fitness-log-body-mass-qa/\(run)"
    }

    func syncIdentifier(for sample: Sample) -> String {
        let seconds = Int64(sample.date.timeIntervalSince1970)
        return "\(cleanupTag)/\(sample.identifier.rawValue)/\(seconds)/\(sample.centikilograms)"
    }

    static func parse(_ data: Data, now: Date = .now) throws -> Self {
        let correctionKeys: Set<String> = ["version", "fixtureRunId", "seedBeforeSequence", "reportingTimeZone", "action", "samples"]
        guard data.count <= maximumFileBytes,
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let rows = object["samples"] as? [[String: Any]],
              rows.allSatisfy({ Set($0.keys) == ["identifier", "date", "kilograms"] }),
              let input = try? JSONDecoder().decode(Input.self, from: data), input.version == 1,
              let runID = UUID(uuidString: input.fixtureRunId), runID.uuidString.lowercased() == input.fixtureRunId,
              let timeZone = TimeZone(identifier: input.reportingTimeZone) else { throw LoadError.invalidFile }
        let expectedKeys = input.scenario == nil ? correctionKeys : correctionKeys.union(["scenario"])
        guard Set(object.keys) == expectedKeys else { throw LoadError.invalidFile }

        let requiredIDs: [SampleID]
        switch (input.scenario, input.seedBeforeSequence, input.action) {
        case (nil, 1, .write), (.automaticLifecycle, 1, .write): requiredIDs = [.baseline]
        case (nil, 2, .write): requiredIDs = [.replacement]
        case (nil, 3, .remove): requiredIDs = [.baseline, .replacement]
        case (.automaticLifecycle, 2, .write): requiredIDs = [.background]
        case (.automaticLifecycle, 3, .write): requiredIDs = [.manual]
        case (.automaticLifecycle, 4, .write): requiredIDs = [.recovery]
        case (.automaticLifecycle, 5, .remove): requiredIDs = [.baseline, .background, .manual, .recovery]
        default: throw LoadError.invalidSamples
        }
        guard input.samples.map(\.identifier) == requiredIDs else { throw LoadError.invalidSamples }

        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        let today = calendar.startOfDay(for: now)
        guard let oldest = calendar.date(byAdding: .day, value: -366, to: today) else { throw LoadError.invalidSamples }
        let formatter = ISO8601DateFormatter()
        let samples = try input.samples.map { row in
            let centikilograms = row.kilograms * 100
            let number = NSDecimalNumber(decimal: centikilograms)
            guard row.date.utf8.count == 20, let date = formatter.date(from: row.date),
                  formatter.string(from: date) == row.date, date >= oldest, date < today,
                  (100...30_000).contains(centikilograms), Decimal(number.intValue) == centikilograms else {
                throw LoadError.invalidSamples
            }
            return Sample(identifier: row.identifier, date: date, centikilograms: number.intValue)
        }
        if input.action == .remove {
            let chronological = zip(samples, samples.dropFirst()).allSatisfy { earlier, later in
                earlier.date < later.date && calendar.isDate(earlier.date, inSameDayAs: later.date)
            }
            guard chronological, Set(samples.map(\.centikilograms)).count == samples.count else {
                throw LoadError.invalidSamples
            }
        }
        return Self(runID: runID, sequence: input.seedBeforeSequence, timeZone: timeZone,
                    scenario: input.scenario, action: input.action, samples: samples)
    }
}
