import Foundation

enum FitnessLogExportFilename {
    private enum Format: CaseIterable {
        case json, csv

        var fallbackFilename: String {
            switch self {
            case .json: return "fitness-log-backup.json"
            case .csv: return "fitness-log-workouts.csv"
            }
        }

        func recognizes(_ filename: String) -> Bool {
            let pattern: String
            switch self {
            case .json:
                pattern = #"\A(?:fitness-log|fitness-log-routine-plan|fitness-log-routine-plan-draft)-[0-9]{4}-[0-9]{2}-[0-9]{2}\.json\z"#
            case .csv:
                pattern = #"\Afitness-log-workouts-[0-9]{4}-[0-9]{2}-[0-9]{2}\.csv\z"#
            }
            return filename == fallbackFilename || filename.range(of: pattern, options: .regularExpression) != nil
        }
    }

    static func resolve(suggestedFilename: String, mimeType: String?) -> String? {
        let mediaType = mimeType?.split(separator: ";", maxSplits: 1, omittingEmptySubsequences: false).first?
            .trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        // Check the whole suggestion, so separators and double extensions cannot reach the share sheet.
        let namedFormat = suggestedFilename.utf8.allSatisfy { $0 < 128 }
            ? Format.allCases.first { $0.recognizes(suggestedFilename.lowercased()) }
            : nil
        let format: Format
        switch mediaType {
        case "application/json": format = .json
        case "text/csv": format = .csv
        case nil, "", "application/octet-stream":
            return namedFormat.map { _ in suggestedFilename }
        default:
            return nil
        }
        return format == namedFormat ? suggestedFilename : format.fallbackFilename
    }
}
