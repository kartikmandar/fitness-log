import Foundation

@main
struct BodyMassFixtureManifestCheck {
    static func main() throws {
        let now = ISO8601DateFormatter().date(from: "2026-03-30T06:00:00Z")!
        let run = "9d10f6b4-8e9a-46d4-b153-65f9b8de4108"
        let baseline = #"{"identifier":"baseline","date":"2026-03-28T23:59:59Z","kilograms":72.6}"#
        let replacement = #"{"identifier":"replacement","date":"2026-03-29T21:59:59Z","kilograms":71.9}"#

        func payload(_ rows: String, sequence: Int, action: String = "write",
                     timeZone: String = "Europe/Rome", runID: String = "9d10f6b4-8e9a-46d4-b153-65f9b8de4108",
                     scenario: String? = nil) -> String {
            let scenarioField = scenario.map { "\"scenario\":\"\($0)\"," } ?? ""
            return """
            {"version":1,"fixtureRunId":"\(runID)","seedBeforeSequence":\(sequence),"reportingTimeZone":"\(timeZone)",
             \(scenarioField)"action":"\(action)","samples":[\(rows)]}
            """
        }
        func parse(_ json: String) throws -> BodyMassFixtureManifest {
            try BodyMassFixtureManifest.parse(Data(json.utf8), now: now)
        }
        func rejects(_ json: String) {
            precondition((try? parse(json)) == nil)
        }

        let baselineData = payload(baseline, sequence: 1)
        let first = try parse(baselineData)
        let second = try parse(payload(replacement, sequence: 2))
        let third = try parse(payload("\(baseline),\(replacement)", sequence: 3, action: "remove"))
        precondition(first.action == .write && second.action == .write && third.action == .remove)
        precondition(first.samples[0].kilograms == 72.6 && second.samples[0].kilograms == 71.9)
        precondition(first.cleanupTag == third.cleanupTag)
        precondition([first.syncIdentifier(for: first.samples[0]), second.syncIdentifier(for: second.samples[0])]
                     == third.samples.map(third.syncIdentifier(for:)))
        let otherRun = try parse(payload(baseline, sequence: 1, runID: "a55f2ec0-b967-425e-a62b-4bdb05cb2aa0"))
        precondition(otherRun.cleanupTag != first.cleanupTag)
        let otherMass = try parse(payload(baseline.replacingOccurrences(of: "72.6", with: "72.61"), sequence: 1))
        precondition(first.syncIdentifier(for: first.samples[0]) != otherMass.syncIdentifier(for: otherMass.samples[0]))
        let otherDate = try parse(payload(baseline.replacingOccurrences(of: "23:59:59", with: "23:59:58"), sequence: 1))
        precondition(first.syncIdentifier(for: first.samples[0]) != otherDate.syncIdentifier(for: otherDate.samples[0]))

        rejects(payload(baseline, sequence: 2))
        rejects(payload(replacement, sequence: 1))
        rejects(payload("\(baseline),\(replacement)", sequence: 3))
        rejects(payload("\(replacement),\(baseline)", sequence: 3, action: "remove"))
        rejects(payload("\(baseline),\(baseline)", sequence: 3, action: "remove"))
        rejects(payload("\(baseline),\(replacement)", sequence: 3, action: "remove", timeZone: "UTC"))
        let earlierReplacement = replacement.replacingOccurrences(of: "2026-03-29T21:59:59", with: "2026-03-28T23:59:58")
        rejects(payload("\(baseline),\(earlierReplacement)", sequence: 3, action: "remove"))
        rejects(payload("\(baseline),\(replacement.replacingOccurrences(of: "71.9", with: "72.6"))", sequence: 3, action: "remove"))
        rejects(payload(replacement.replacingOccurrences(of: "21:59:59", with: "22:00:00"), sequence: 2))
        rejects(payload(baseline.replacingOccurrences(of: "2026-03", with: "2024-03"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "59Z", with: "59+00:00"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "72.6", with: "72.601"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "72.6", with: "-10"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "72.6", with: "301"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "72.6", with: "true"), sequence: 1))
        rejects(payload(baseline.replacingOccurrences(of: "72.6", with: #""72.6""#), sequence: 1))
        rejects(payload(baseline, sequence: 1, timeZone: "Invalid/Zone"))
        rejects(payload(baseline, sequence: 1, runID: run.uppercased()))
        rejects(baselineData.replacingOccurrences(of: #""version":1"#, with: #""version":1,"password":"fixture""#))
        rejects(baselineData.replacingOccurrences(of: #""kilograms":72.6"#, with: #""kilograms":72.6,"source":"Other""#))
        rejects(baselineData + String(repeating: " ", count: BodyMassFixtureManifest.maximumFileBytes))

        let lifecycle = "automatic-lifecycle"
        let background = #"{"identifier":"background","date":"2026-03-29T05:59:59Z","kilograms":70.5}"#
        let manual = #"{"identifier":"manual","date":"2026-03-29T08:59:59Z","kilograms":71}"#
        let recovery = #"{"identifier":"recovery","date":"2026-03-29T11:59:59Z","kilograms":71.5}"#
        let lifecycleRows = [baseline, background, manual, recovery]
        let lifecycleWrites = try lifecycleRows.enumerated().map { index, row in
            try parse(payload(row, sequence: index + 1, scenario: lifecycle))
        }
        let cleanup = try parse(payload(lifecycleRows.joined(separator: ","), sequence: 5, action: "remove", scenario: lifecycle))
        precondition(cleanup.scenario == .automaticLifecycle && cleanup.action == .remove)
        precondition(cleanup.cleanupTag != first.cleanupTag)
        precondition(lifecycleWrites.flatMap { manifest in manifest.samples.map(manifest.syncIdentifier(for:)) }
                     == cleanup.samples.map(cleanup.syncIdentifier(for:)))
        rejects(payload(lifecycleRows.joined(separator: ","), sequence: 5, action: "remove"))
        rejects(payload(lifecycleRows.reversed().joined(separator: ","), sequence: 5, action: "remove", scenario: lifecycle))
        let duplicateValue = recovery.replacingOccurrences(of: "71.5", with: "71")
        rejects(payload([baseline, background, manual, duplicateValue].joined(separator: ","), sequence: 5, action: "remove", scenario: lifecycle))
        rejects(payload(recovery, sequence: 4))
        rejects(payload(recovery, sequence: 2, scenario: lifecycle))
        rejects(payload(replacement, sequence: 2, scenario: lifecycle))
        rejects(payload(baseline, sequence: 1, scenario: "unknown"))
        rejects(baselineData.replacingOccurrences(of: #""version":1"#, with: #""version":1,"scenario":null"#))
        print("Body Mass writer verified completed reporting days, exact cleanup, and isolated correction and lifecycle fixtures.")
    }
}
