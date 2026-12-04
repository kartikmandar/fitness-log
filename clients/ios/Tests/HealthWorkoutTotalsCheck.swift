import Foundation
import HealthKit

@main
struct HealthWorkoutTotalsCheck {
    static func main() {
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "Europe/Rome")!)
        let overnight = workout("2026-12-01T23:40:00+01:00", "2026-12-02T00:40:00+01:00", minutes: 60)
        let noon = workout("2026-12-02T12:00:00+01:00", "2026-12-02T12:30:00+01:00", minutes: 30)
        let window = interval("2026-12-01T00:00:00+01:00", "2026-12-03T00:00:00+01:00")
        let withDaytime = HealthTotals.summarizeWorkouts([overnight, noon], window: window, calendar: calendar)
        precondition(withDaytime == [
            "2026-12-01": ["workoutMinutes": 20, "workoutCount": 1],
            "2026-12-02": ["workoutMinutes": 70, "workoutCount": 1]
        ])

        let partial = interval("2026-12-02T00:00:00+01:00", "2026-12-02T00:25:00+01:00")
        precondition(HealthTotals.summarizeWorkouts([overnight, noon], window: partial, calendar: calendar) == [
            "2026-12-02": ["workoutMinutes": 25]
        ])

        var paused = workout("2026-12-01T23:40:00+01:00", "2026-12-02T00:40:00+01:00", minutes: 45)
        paused.transitions = [
            event(.motionResumed, at: "2026-12-02T00:05:00+01:00")!,
            event(.motionPaused, at: "2026-12-01T23:50:00+01:00")!,
            event(.pause, at: "2026-12-01T23:58:00+01:00")!
        ]
        precondition(event(.pauseOrResumeRequest, at: "2026-12-01T23:40:00+01:00") == nil)
        precondition(HealthTotals.summarizeWorkouts([paused], window: window, calendar: calendar) == [
            "2026-12-01": ["workoutMinutes": 10, "workoutCount": 1],
            "2026-12-02": ["workoutMinutes": 35]
        ])
        let unlocatedPause = workout("2026-12-01T23:40:00+01:00", "2026-12-02T00:40:00+01:00", minutes: 30)
        precondition(HealthTotals.summarizeWorkouts([unlocatedPause], window: window, calendar: calendar) == [
            "2026-12-01": ["workoutMinutes": 10, "workoutCount": 1],
            "2026-12-02": ["workoutMinutes": 20]
        ])

        let upperBoundary = workout("2026-12-03T00:00:00+01:00", "2026-12-03T01:00:00+01:00", minutes: 60)
        let lowerBoundary = workout("2026-11-30T23:00:00+01:00", "2026-12-01T00:00:00+01:00", minutes: 60)
        let invalid = workout("2026-12-02T10:00:00+01:00", "2026-12-02T10:15:00+01:00", minutes: .nan)
        precondition(HealthTotals.summarizeWorkouts([upperBoundary, lowerBoundary, invalid],
                                                   window: window, calendar: calendar).isEmpty)

        // São Paulo skipped midnight in 2018. The next day's start must still be midnight, rather than 01:00.
        let brazil = HealthTotals.calendar(in: TimeZone(identifier: "America/Sao_Paulo")!)
        let brazilWindow = interval("2018-11-04T01:00:00-02:00", "2018-11-06T00:00:00-02:00")
        let first = workout("2018-11-04T23:40:00-02:00", "2018-11-05T00:20:00-02:00", minutes: 40)
        precondition(HealthTotals.summarizeWorkouts([first], window: brazilWindow, calendar: brazil) == [
            "2018-11-04": ["workoutMinutes": 20, "workoutCount": 1],
            "2018-11-05": ["workoutMinutes": 20]
        ])
        checkIdentifiedCopies(in: window, calendar: calendar)
        print("Native Apple Health workout totals passed for linked copies, midnight splits, pauses, and bounded reporting dates.")
    }

    private static func checkIdentifiedCopies(in window: DateInterval, calendar: Calendar) {
        let external = UUID().uuidString
        let start = "2026-12-01T23:40:00+01:00"
        let end = "2026-12-02T00:40:00+01:00"
        let original = workout(start, end, minutes: 60, externalID: external)
        let copy = workout(start, end, minutes: 60, externalID: external.lowercased())
        let single = ["2026-12-01": ["workoutMinutes": 20.0, "workoutCount": 1], "2026-12-02": ["workoutMinutes": 40.0]]
        let doubled = ["2026-12-01": ["workoutMinutes": 40.0, "workoutCount": 2], "2026-12-02": ["workoutMinutes": 80.0]]
        precondition(HealthTotals.summarizeWorkouts([original, copy], window: window, calendar: calendar) == single)
        for separate in [workout(start, end, minutes: 60), workout(start, end, minutes: 60, externalID: UUID().uuidString),
                         workout(start, end, minutes: 60, externalID: external, activity: .walking)] {
            precondition(HealthTotals.summarizeWorkouts([copy, separate, original], window: window, calendar: calendar) == doubled)
        }
        let malformed = workout(start, end, minutes: 60, externalID: "provider-local-label")
        precondition(HealthTotals.summarizeWorkouts([malformed, malformed], window: window, calendar: calendar) == doubled)
        let moved = workout("2026-12-01T23:41:00+01:00", "2026-12-02T00:41:00+01:00", minutes: 60, externalID: external)
        precondition(HealthTotals.summarizeWorkouts([original, moved], window: window, calendar: calendar) == [
            "2026-12-01": ["workoutMinutes": 39, "workoutCount": 2], "2026-12-02": ["workoutMinutes": 81]
        ])

        let durationOnly = workout(start, end, minutes: 45, externalID: external)
        precondition(HealthTotals.summarizeWorkouts([original, durationOnly], window: window, calendar: calendar) == [
            "2026-12-01": ["workoutMinutes": 35, "workoutCount": 2], "2026-12-02": ["workoutMinutes": 70]
        ])
        var timed = durationOnly
        timed.transitions = [event(.pause, at: "2026-12-01T23:50:00+01:00")!,
                             event(.resume, at: "2026-12-02T00:05:00+01:00")!]
        let secondDay = interval("2026-12-02T00:00:00+01:00", "2026-12-03T00:00:00+01:00")
        for order in [[timed, durationOnly], [durationOnly, timed]] {
            precondition(HealthTotals.summarizeWorkouts(order, window: window, calendar: calendar) == [
                "2026-12-01": ["workoutMinutes": 10, "workoutCount": 1], "2026-12-02": ["workoutMinutes": 35]
            ])
            precondition(HealthTotals.summarizeWorkouts(order, window: secondDay, calendar: calendar) == [
                "2026-12-02": ["workoutMinutes": 35]
            ])
        }
        var contradictory = durationOnly
        contradictory.transitions = [event(.pause, at: "2026-12-02T00:10:00+01:00")!,
                                      event(.resume, at: "2026-12-02T00:25:00+01:00")!]
        precondition(HealthTotals.summarizeWorkouts([contradictory, timed], window: window, calendar: calendar) == [
            "2026-12-01": ["workoutMinutes": 30, "workoutCount": 2], "2026-12-02": ["workoutMinutes": 60]
        ])
    }

    private static let formatter = ISO8601DateFormatter()

    private static func interval(_ start: String, _ end: String) -> DateInterval {
        DateInterval(start: formatter.date(from: start)!, end: formatter.date(from: end)!)
    }

    private static func workout(_ start: String, _ end: String, minutes: Double, externalID: String? = nil,
                                activity: HKWorkoutActivityType = .running) -> HealthTotals.WorkoutReading {
        .init(interval: interval(start, end), activeSeconds: minutes * 60,
              identity: externalID.flatMap { HealthTotals.WorkoutIdentity(metadata: [HKMetadataKeyExternalUUID: $0], activity: activity) })
    }

    private static func event(_ type: HKWorkoutEventType, at time: String) -> HealthTotals.WorkoutTransition? {
        HealthTotals.WorkoutTransition(HKWorkoutEvent(type: type, dateInterval: interval(time, time), metadata: nil))
    }
}
