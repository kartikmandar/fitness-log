import Foundation
import UniformTypeIdentifiers

@main
struct FitnessLogExportFilenameCheck {
    static func main() {
        let workouts = "fitness-log-workouts-2026-12-04.csv"
        let backup = "fitness-log-2026-12-04.json"
        let savedPlan = "fitness-log-routine-plan-2026-12-04.json"
        let draft = "fitness-log-routine-plan-draft-2026-12-04.json"
        check(workouts, "text/csv; charset=utf-8", workouts)
        check(workouts.uppercased(), " TEXT/CSV;CHARSET=UTF-8 ", workouts.uppercased())
        for jsonName in [backup, savedPlan, draft] {
            check(jsonName, "application/json", jsonName)
            check(jsonName, nil, jsonName)
        }
        check(workouts, "application/octet-stream", workouts)
        check("fitness-log-backup.json", "application/octet-stream", "fitness-log-backup.json")
        check(workouts, "application/json", "fitness-log-backup.json")
        check(backup, "text/csv", "fitness-log-workouts.csv")
        check("Unknown", "application/json", "fitness-log-backup.json")
        check("Unknown", "text/csv", "fitness-log-workouts.csv")
        for filename in ["../\(workouts)", "folder\\\(workouts)", "\(workouts).exe", "file.exe.csv", "\(workouts)\n"] {
            check(filename, "text/csv", "fitness-log-workouts.csv")
            check(filename, "application/octet-stream", nil)
        }
        check(workouts, "text/html", nil)
        check("fitness-log.pdf", "application/pdf", nil)
        check("Unknown", nil, nil)

        precondition(UTType(filenameExtension: "csv") == .commaSeparatedText)
        precondition(UTType(filenameExtension: "json") == .json)
        print("Native workout CSV and JSON share filename checks passed.")
    }

    private static func check(_ suggestion: String, _ mimeType: String?, _ expected: String?) {
        let resolved = FitnessLogExportFilename.resolve(suggestedFilename: suggestion, mimeType: mimeType)
        precondition(resolved == expected, "Unexpected export name for \(suggestion.debugDescription) with \(mimeType ?? "no MIME type")")
    }
}
