import Foundation

@main
struct SleepFixtureManifestCheck {
    static func main() throws {
        let now = ISO8601DateFormatter().date(from: "2026-12-03T08:00:00Z")!
        let standard = """
        {"version":1,"fixtureRunId":"9D10F6B4-8E9A-46D4-B153-65F9B8DE4108","writer":"A","seedBeforeSequence":1,
         "samples":[{"category":"asleepCore","start":"2026-08-03T22:00:00+00:00","end":"2026-08-04T00:00:00+00:00"}]}
        """
        func parse(_ json: String, as writer: SleepFixtureManifest.Writer = .a) throws -> SleepFixtureManifest {
            try SleepFixtureManifest.parse(Data(json.utf8), for: writer, now: now)
        }
        func rejects(_ json: String, as writer: SleepFixtureManifest.Writer = .a) {
            precondition((try? parse(json, as: writer)) == nil)
        }

        let accepted = try parse(standard)
        precondition(accepted.samples.count == 1 && accepted.seedBeforeSequence == 1)
        let alternative = try parse(standard.replacingOccurrences(of: "+00:00", with: "Z"))
        let originalID = accepted.syncIdentifier(for: accepted.samples[0])
        precondition(originalID == alternative.syncIdentifier(for: alternative.samples[0]))
        let next = try parse(standard.replacingOccurrences(of: "Sequence\":1", with: "Sequence\":3"))
        precondition(accepted.cleanupTag == next.cleanupTag)
        precondition(originalID != next.syncIdentifier(for: next.samples[0]))
        let writerB = standard.replacingOccurrences(of: "writer\":\"A", with: "writer\":\"B")
        let isolated = try parse(writerB, as: .b)
        precondition(accepted.cleanupTag != isolated.cleanupTag)
        rejects(writerB)
        rejects(writerB.replacingOccurrences(of: "Sequence\":1", with: "Sequence\":3"), as: .b)
        rejects(standard.replacingOccurrences(of: "\"version\":1", with: "\"version\":1,\"ownerPassword\":\"fixture-only\""))
        rejects(standard.replacingOccurrences(of: "asleepCore", with: "other"))
        rejects(standard.replacingOccurrences(of: "+00:00", with: "+01:00"))
        rejects(standard.replacingOccurrences(of: "2026-08-03T22:00", with: "2026-08-04T22:00"))
        rejects(standard.replacingOccurrences(of: "2026-08-03T22:00", with: "2026-08-03T15:00"))
        rejects(standard.replacingOccurrences(of: "2026-08", with: "2024-08"))
        rejects(standard.replacingOccurrences(of: "2026-08", with: "2026-12"))
        let row = "{\"category\":\"asleepCore\",\"start\":\"2026-08-03T22:00:00+00:00\",\"end\":\"2026-08-04T00:00:00+00:00\"}"
        rejects(standard.replacingOccurrences(of: row, with: "\(row),\(row)"))
        rejects(standard + String(repeating: " ", count: 8_192))
        print("Sleep writer verified exact manifest scope, stable sync IDs, and input rejection.")
    }
}
