import Foundation

struct SleepFixtureManifest {
    enum Writer: String, Decodable {
        case a = "A"
        case b = "B"
    }

    enum Category: String, Decodable {
        case inBed, asleepCore, asleepDeep, awake, asleepREM, asleepUnspecified
    }

    struct Sample: Hashable {
        let category: Category
        let start: Date
        let end: Date
    }

    private struct Input: Decodable {
        struct Row: Decodable {
            let category: Category
            let start: String
            let end: String
        }

        let version: Int
        let fixtureRunId: UUID
        let writer: Writer
        let seedBeforeSequence: Int
        let samples: [Row]
    }

    enum LoadError: LocalizedError {
        case invalidFile, wrongWriter, invalidSamples

        var errorDescription: String? {
            switch self {
            case .invalidFile: "Choose a version 1 sleep writer manifest from the fixture."
            case .wrongWriter: "Open the app for the writer named in this manifest."
            case .invalidSamples: "The manifest does not describe a supported synthetic sleep batch."
            }
        }
    }

    static let maximumFileBytes = 8_192
    let runID: UUID
    let writer: Writer
    let seedBeforeSequence: Int
    let samples: [Sample]

    var cleanupTag: String { "fitness-log-sleep-qa/\(runID.uuidString.lowercased())/\(writer.rawValue)" }

    func syncIdentifier(for sample: Sample) -> String {
        let start = Int64(sample.start.timeIntervalSince1970)
        let end = Int64(sample.end.timeIntervalSince1970)
        return "\(cleanupTag)/\(seedBeforeSequence)/\(sample.category.rawValue)/\(start)/\(end)"
    }

    static func parse(_ data: Data, for writer: Writer, now: Date = .now) throws -> Self {
        guard data.count <= maximumFileBytes,
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              Set(object.keys) == ["version", "fixtureRunId", "writer", "seedBeforeSequence", "samples"],
              let rows = object["samples"] as? [[String: Any]],
              rows.allSatisfy({ Set($0.keys) == ["category", "start", "end"] }),
              let input = try? JSONDecoder().decode(Input.self, from: data), input.version == 1 else {
            throw LoadError.invalidFile
        }
        guard input.writer == writer else { throw LoadError.wrongWriter }
        guard (1...8).contains(rows.count), input.seedBeforeSequence == 1 ||
            (input.seedBeforeSequence == 3 && writer == .a) else {
            throw LoadError.invalidSamples
        }

        let formatter = ISO8601DateFormatter()
        let oldest = now.addingTimeInterval(-366 * 86_400)
        let samples = try input.samples.map { row in
            guard let start = utcDate(row.start, formatter: formatter),
                  let end = utcDate(row.end, formatter: formatter),
                  start >= oldest, end <= now,
                  (60...8 * 3_600).contains(end.timeIntervalSince(start)) else {
                throw LoadError.invalidSamples
            }
            return Sample(category: row.category, start: start, end: end)
        }
        guard Set(samples).count == samples.count,
              let earliest = samples.map(\.start).min(), let latest = samples.map(\.end).max(),
              latest.timeIntervalSince(earliest) <= 12 * 3_600 else {
            throw LoadError.invalidSamples
        }
        return Self(runID: input.fixtureRunId, writer: writer,
                    seedBeforeSequence: input.seedBeforeSequence, samples: samples)
    }

    private static func utcDate(_ value: String, formatter: ISO8601DateFormatter) -> Date? {
        let canonical = value.hasSuffix("+00:00") ? String(value.dropLast(6)) + "Z" : value
        guard canonical.utf8.count == 20, let date = formatter.date(from: canonical),
              formatter.string(from: date) == canonical else { return nil }
        return date
    }
}
