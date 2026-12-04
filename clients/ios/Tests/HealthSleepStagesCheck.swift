import Foundation
import HealthKit

private let origin = URL(string: "https://fitness.example.org:8443")!
private let device = String(repeating: "d", count: 22)
private let endpoint = origin.appending(path: "api/v1/health/capabilities")
private let deviceKeyChallenge = #"{"error":"Health sync needs a valid device bearer."}"#
private let agentChallenge = #"{"error":"A valid Fitness Log agent token is required."}"#

private func token(_ fixture: Character) -> String {
    "h1_\(device)." + String(repeating: fixture, count: 43)
}

@main
struct HealthSleepStagesCheck {
    static func main() async throws {
        checkHealthKitCategories()
        checkSleepStageResolution()
        checkRoundingShortIntervals()
        checkReportingWindowsAcrossDaylightSavingTime()
        try await checkBodyMassTransportBounds()
        try await checkBloodPressurePairs()
        try checkLegacyBloodPressureQueue()
        try await checkLimitedAuthorizationWindows()
        try await checkHistoryResumesAfterAuthorizationBoundaryFailure()
        checkMicronutrientConversions()
        try await checkExpandedMicronutrientDaysAreSparse()
        try checkOutbox()
        try await checkTransport()
        checkOnlyExactNativeDeviceChallengeConfirmsKeyRejection()
        try await checkDeviceKeyPauseKeepsExactQueuedUpload()
        try await checkHistoryResumesAfterCapabilityFailure()
        print("Native Apple Health authorization windows, sleep stages, body mass, blood pressure pairs, micronutrients, server capabilities, and device key recovery passed.")
    }

    private static func checkHealthKitCategories() {
        let recognized: [(HKCategoryValueSleepAnalysis, HealthTotals.SleepStage?)] = [
            (.asleepCore, .light), (.asleepDeep, .deep), (.asleepREM, .rem), (.awake, .awake),
            (.inBed, nil), (.asleepUnspecified, nil)
        ]
        for (nativeStage, stage) in recognized {
            precondition(HealthTotals.SleepStage(categoryValue: nativeStage.rawValue) == stage)
        }
        precondition(HealthTotals.SleepStage(categoryValue: Int.max) == nil)
    }

    private static func checkBloodPressurePairs() async throws {
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "Europe/Rome")!)
        let midnight = calendar.date(from: DateComponents(year: 2026, month: 8, day: 1))!
        let cutoff = midnight.addingTimeInterval(2 * 86_400 + 60)
        let days = HealthTotals.reportingDays(start: midnight, end: cutoff, calendar: calendar)
        let systolicType = HKQuantityType(.bloodPressureSystolic)
        let diastolicType = HKQuantityType(.bloodPressureDiastolic)
        let unit = HKUnit.millimeterOfMercury()
        precondition(HealthTotals.sampleTypes.contains(systolicType) && HealthTotals.sampleTypes.contains(diastolicType))
        precondition(!HealthTotals.sampleTypes.contains(HKCorrelationType(.bloodPressure)))
        precondition(Set(HealthTotals.selectedMetrics(includeMicronutrients: true, includeExpandedMicronutrients: true).map(\.type))
            .isDisjoint(with: [systolicType, diastolicType]))

        func at(_ seconds: TimeInterval) -> Date { midnight.addingTimeInterval(seconds) }
        func readingID(_ suffix: Int) -> UUID {
            UUID(uuidString: String(format: "00000000-0000-0000-0000-%012d", suffix))!
        }
        func sample(_ type: HKQuantityType, _ value: Double, _ start: TimeInterval, _ end: TimeInterval) -> HKQuantitySample {
            HKQuantitySample(type: type, quantity: HKQuantity(unit: unit, doubleValue: value), start: at(start), end: at(end))
        }
        let systolic = sample(systolicType, 118.125, 350, 352)
        let diastolic = sample(diastolicType, 77.254, 349, 351)
        let actualCorrelation = HKCorrelation(type: HKCorrelationType(.bloodPressure), start: at(348), end: at(355),
                                              objects: [systolic, diastolic])
        let complete = HealthTotals.bloodPressureReading(id: readingID(1), start: actualCorrelation.startDate,
                                                         end: actualCorrelation.endDate, objects: actualCorrelation.objects)!
        let incomplete: [Set<HKSample>] = [[systolic], [diastolic], [systolic, sample(systolicType, 119, 350, 352)],
                                          [systolic, diastolic, sample(diastolicType, 78, 349, 351)]]
        for missingOrDuplicated in incomplete {
            precondition(HealthTotals.bloodPressureReading(id: readingID(2), start: at(348), end: at(355),
                                                           objects: missingOrDuplicated) == nil)
        }

        func reading(_ id: Int, _ start: TimeInterval, _ end: TimeInterval, _ systolic: Double, _ diastolic: Double,
                     systolicInterval: (TimeInterval, TimeInterval)? = nil,
                     diastolicInterval: (TimeInterval, TimeInterval)? = nil) -> HealthTotals.BloodPressureReading {
            let sys = systolicInterval ?? (start, end)
            let dia = diastolicInterval ?? (start, end)
            return .init(id: readingID(id), start: at(start), end: at(end),
                         systolic: .init(start: at(sys.0), end: at(sys.1), millimetersOfMercury: systolic),
                         diastolic: .init(start: at(dia.0), end: at(dia.1), millimetersOfMercury: diastolic))
        }
        let first = days[0].key, next = days[1].key, today = days[2].key
        let readings = [
            reading(3, 10, 10, 101, 61),
            reading(4, 600, 602, 121, 71),
            reading(5, 600, 602, 122, 72),
            reading(6, 601, 602, 123, 73),
            reading(7, 601, 602, 124.123, 74),
            reading(8, 602, 601, 145, 90),
            reading(9, 603, 604, 145, .nan),
            reading(10, 605, 606, .infinity, 90),
            reading(11, 607, 608, 1000.0001, 90),
            reading(12, 609, 610, 145, 0),
            reading(13, 610, 611, -1, 90),
            reading(14, 611, 613, 145, 0.0001),
            reading(15, 613, 615, 145, 90, diastolicInterval: (-1, 613)),
            reading(16, 615, 617, 145, 90, systolicInterval: (616, 86_400)),
            reading(17, 617, 619, 145, 90, systolicInterval: (619, 618)),
            reading(18, 86_399, 86_400, 150, 88),
            reading(19, 86_400, 86_400, 100, 102),
            reading(20, 2 * 86_400 + 20, 2 * 86_400 + 20, 1000, 1000),
            reading(21, 2 * 86_400 + 59, 2 * 86_400 + 61, 150, 99),
            reading(22, 2 * 86_400 + 60, 2 * 86_400 + 60, 151, 99),
            reading(23, 2 * 86_400 + 58, 2 * 86_400 + 60, 152, 99),
            reading(24, 2 * 86_400 + 55, 2 * 86_400 + 56, 153, 99,
                    systolicInterval: (2 * 86_400 + 55, 2 * 86_400 + 60)),
        ]
        let summarized = HealthTotals.summarizeBloodPressures([complete] + readings, days: days, through: cutoff, calendar: calendar)
        let expected: [String: HealthTotals.BloodPressurePair] = [
            first: .init(systolic: 124.12, diastolic: 74),
            next: .init(systolic: 100, diastolic: 102),
            today: .init(systolic: 1000, diastolic: 1000),
        ]
        precondition(summarized == expected)
        let reversed = HealthTotals.summarizeBloodPressures(Array(readings.reversed()) + [complete],
                                                            days: days, through: cutoff, calendar: calendar)
        precondition(reversed == expected)
        let actual = HealthTotals.summarizeBloodPressures([complete], days: days, through: cutoff, calendar: calendar)
        precondition(actual == [first: .init(systolic: 118.13, diastolic: 77.25)])
        let distinctTimestamps = HKCorrelation(type: HKCorrelationType(.bloodPressure), start: at(350), end: at(351),
                                                objects: [systolic, diastolic])
        let distinct = HealthTotals.bloodPressureReading(id: readingID(25), start: distinctTimestamps.startDate,
                                                         end: distinctTimestamps.endDate, objects: distinctTimestamps.objects)!
        precondition(HealthTotals.summarizeBloodPressures([distinct], days: days, through: cutoff, calendar: calendar)
            == [first: .init(systolic: 118.13, diastolic: 77.25)])
        let overlapping = HealthTotals.summarizeBloodPressures(
            [reading(1, 200, 201, 111, 71), reading(2, 198, 202, 112, 72)],
            days: days, through: cutoff, calendar: calendar
        )
        precondition(overlapping == [first: .init(systolic: 112, diastolic: 72)])

        let steps = HealthTotals.QuantityMetric("steps", .stepCount, .count(), .sum)
        var permissionCalls = 0
        let totals = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps], readBoundaries: {
            permissionCalls += 1
            return permissionCalls == 1 ? [systolicType: days[1].civil.start]
                : [diastolicType: days[1].civil.start.addingTimeInterval(1)]
        }) {
            HealthTotals.DailyObservations(quantities: [[first: 8]], bloodPressures: summarized)
        }
        precondition(permissionCalls == 2 && totals[first]?.steps == 8 && totals[first]?.health == nil)
        precondition(totals[next] == nil)
        precondition(totals[today]?.health == ["systolicMmHg": 1000, "diastolicMmHg": 1000])
    }

    private static func checkLegacyBloodPressureQueue() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let day = "2026-02-01"
        let queue = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let legacy = DailyHealthTotal(steps: nil, sleepMinutes: nil, health: ["systolicMmHg": 120])
        let batch = try queue.enqueue([day: legacy], timeZoneIdentifier: "UTC")!
        let reopened = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let pending = try reopened.pending()
        precondition(pending == batch)
        let receipt = Data(#"{"sequence":1,"lastSync":"2026-02-01T12:05:45.000Z","daysUpdated":1}"#.utf8)
        try reopened.acknowledge(batch, receipt: receipt)
        let pair = ["systolicMmHg": 118.13, "diastolicMmHg": 77.25]
        let replacement = try reopened.enqueue([day: DailyHealthTotal(steps: nil, sleepMinutes: nil, health: pair)],
                                               timeZoneIdentifier: "UTC")!
        let body = try JSONSerialization.jsonObject(with: replacement.body) as! [String: Any]
        let days = body["days"] as! [String: [String: Any]]
        precondition(days[day]?["health"] as? [String: Double] == pair && replacement.sequence == 2)
    }

    private static func checkMicronutrientConversions() {
        typealias Check = (String, HKQuantityTypeIdentifier, Double, Double)
        let expected: [Check] = [
            ("vitaminDUg", .dietaryVitaminD, 0.0000501255, 50.1255),
            ("vitaminB12Ug", .dietaryVitaminB12, 0.00000245027, 2.4503),
            ("ironMg", .dietaryIron, 0.0041266, 4.1266),
            ("calciumMg", .dietaryCalcium, 0.075375, 75.375),
        ]
        let expanded: [Check] = [
            ("potassiumMg", .dietaryPotassium, 1.23456789, 1234.5679),
            ("magnesiumMg", .dietaryMagnesium, 0.075375, 75.375),
            ("zincMg", .dietaryZinc, 0.0041266, 4.1266),
            ("vitaminCMg", .dietaryVitaminC, 0.02845027, 28.4503),
        ]
        let definedMetrics = HealthTotals.micronutrientMetrics + HealthTotals.expandedMicronutrientMetrics
        precondition(definedMetrics.count == expected.count + expanded.count)
        for (metric, row) in zip(definedMetrics, expected + expanded) {
            precondition(metric.key == row.0 && metric.identifier == row.1)
            precondition(metric.rule.options == .cumulativeSum)
            precondition(HealthTotals.sampleTypes.contains(metric.type))
            precondition(metric.measurement(HKQuantity(unit: .gram(), doubleValue: row.2)) == row.3)
            precondition(metric.measurement(HKQuantity(unit: .gram(), doubleValue: 0)) == 0)
            precondition(metric.measurement(HKQuantity(unit: .gram(), doubleValue: -0.01)) == nil)
            precondition(metric.measurement(HKQuantity(unit: .gram(), doubleValue: 101)) == nil)
        }

        for originalEnabled in [false, true] {
            for expansionEnabled in [false, true] {
                let enabled: [Check] = (originalEnabled ? expected : []) + (expansionEnabled ? expanded : [])
                let enabledTypes = Set<HKSampleType>(enabled.map { HKQuantityType($0.1) })
                let disabledTypes = Set<HKSampleType>(definedMetrics.map(\.type)).subtracting(enabledTypes)
                let types = Set(HealthTotals.sampleTypes(includeMicronutrients: originalEnabled,
                                                         includeExpandedMicronutrients: expansionEnabled))
                precondition(types.isSuperset(of: enabledTypes) && types.isDisjoint(with: disabledTypes))
            }
        }
    }

    private static func checkExpandedMicronutrientDaysAreSparse() async throws {
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "UTC")!)
        let start = calendar.date(from: DateComponents(year: 2026, month: 3, day: 1))!
        let end = calendar.date(byAdding: .day, value: 3, to: start)!
        let days = HealthTotals.reportingDays(start: start, end: end, calendar: calendar)
        let restricted = HKQuantityType(.dietaryZinc)
        let values = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: HealthTotals.expandedMicronutrientMetrics,
            readBoundaries: { [restricted: days[1].civil.start] }) {
            HealthTotals.DailyObservations(quantities: [
                [days[0].key: 0],
                [days[0].key: 75.375],
                [days[0].key: 4.1266, days[1].key: 4.1266],
                [days[1].key: 28.4503],
            ])
        }
        precondition(values[days[0].key]?.health == ["potassiumMg": 0, "magnesiumMg": 75.375])
        precondition(values[days[1].key]?.health == ["zincMg": 4.1266, "vitaminCMg": 28.4503])
        precondition(values[days[2].key] == nil)
    }

    private static func checkSleepStageResolution() {
        let start = Date(timeIntervalSinceReferenceDate: 0)
        let day = DateInterval(start: start, duration: 8 * 60 * 60)
        func reading(_ stage: HealthTotals.SleepStage, _ from: Int, _ to: Int,
                     source: String = "watch-a") -> HealthTotals.SleepReading {
            HealthTotals.SleepReading(stage: stage, interval: minuteInterval(start, from, to), source: source)
        }

        let readings = [reading(.light, 0, 90), reading(.light, 30, 120), reading(.deep, 105, 160),
                        reading(.awake, 170, 182), reading(.rem, 190, 245),
                        reading(.deep, 0, 135, source: "watch-b"), reading(.awake, 140, 205, source: "watch-b")]
        let expected = stages(light: 105, deep: 40, rem: 55, awake: 12)
        precondition(HealthTotals.sleepStages(in: day, from: readings) == expected)
        precondition(HealthTotals.sleepStages(in: day, from: Array(readings.reversed())) == expected)

        let tied = [reading(.rem, 0, 75, source: "watch-b"), reading(.light, 0, 75)]
        precondition(HealthTotals.sleepStages(in: day, from: tied) == stages(light: 75))
        precondition(HealthTotals.sleepStages(in: day, from: []) == nil)
        precondition(HealthTotals.sleepStages(in: day, from: [reading(.awake, 15, 20)]) == nil)
        precondition(HealthTotals.sleepStages(in: day, from: [reading(.deep, -60, 0)]) == nil)
        precondition(HealthTotals.sleepStages(in: day, from: [reading(.deep, 25, 30), reading(.light, 25, 30)]) == nil)
    }

    private static func checkRoundingShortIntervals() {
        let start = Date(timeIntervalSinceReferenceDate: 0)
        let day = DateInterval(start: start, duration: 8 * 60 * 60)
        func reading(_ stage: HealthTotals.SleepStage, _ from: Int, _ to: Int) -> HealthTotals.SleepReading {
            let interval = DateInterval(start: start.addingTimeInterval(Double(from)), duration: Double(to - from))
            return HealthTotals.SleepReading(stage: stage, interval: interval, source: "watch")
        }

        let short = reading(.light, 0, 20)
        precondition(HealthTotals.sleepStages(in: day, from: [short]) == stages())
        precondition(HealthTotals.sleepStages(in: day, from: [short, reading(.awake, 20, 44)]) == stages(awake: 1))
        let tied = [reading(.light, 0, 90), reading(.deep, 90, 180), reading(.rem, 180, 270)]
        precondition(HealthTotals.sleepStages(in: day, from: tied) == stages(light: 2, deep: 2, rem: 1))
    }

    private static func checkReportingWindowsAcrossDaylightSavingTime() {
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "Europe/Rome")!)
        func noon(month: Int, day: Int) -> Date {
            calendar.date(from: DateComponents(year: 2026, month: month, day: day, hour: 12))!
        }

        let springDay = DateInterval(start: noon(month: 3, day: 28), end: noon(month: 3, day: 29))
        let fallDay = DateInterval(start: noon(month: 10, day: 24), end: noon(month: 10, day: 25))
        precondition(springDay.duration == 23 * 60 * 60)
        precondition(fallDay.duration == 25 * 60 * 60)
        let fullFallDay = HealthTotals.SleepReading(stage: .deep, interval: fallDay, source: "watch")
        precondition(HealthTotals.sleepStages(in: fallDay, from: [fullFallDay]) == stages(deep: 1_500))

        for day in [springDay, fallDay] {
            let acrossNoon = HealthTotals.SleepReading(stage: .deep, interval: minuteInterval(day.end, -10, 30), source: "watch")
            let nextNoon = calendar.date(byAdding: .day, value: 1, to: day.end)!
            let nextDay = DateInterval(start: day.end, end: nextNoon)
            precondition(HealthTotals.sleepStages(in: day, from: [acrossNoon]) == stages(deep: 10))
            precondition(HealthTotals.sleepStages(in: nextDay, from: [acrossNoon]) == stages(deep: 30))
        }

        let beforeSpringJump = calendar.date(from: DateComponents(year: 2026, month: 3, day: 29, hour: 1, minute: 30))!
        let afterSpringJump = calendar.date(from: DateComponents(year: 2026, month: 3, day: 29, hour: 3, minute: 30))!
        let light = HealthTotals.SleepReading(stage: .light,
            interval: DateInterval(start: beforeSpringJump, end: afterSpringJump), source: "watch")
        precondition(HealthTotals.sleepStages(in: springDay, from: [light]) == stages(light: 60))
    }

    private static func checkBodyMassTransportBounds() async throws {
        let weight = HealthTotals.weightMetric
        func reading(_ kilograms: Double) -> Double? {
            weight.measurement(HKQuantity(unit: .gramUnit(with: .kilo), doubleValue: kilograms))
        }
        precondition(reading(0) == 0)
        precondition(reading(2_000) == 2_000)
        precondition(reading(76.424) == 76.42)
        precondition(reading(2_000.001) == nil)
        precondition(reading(-0.001) == nil)

        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "UTC")!)
        let start = calendar.date(from: DateComponents(year: 2026, month: 3, day: 1))!
        let end = calendar.date(byAdding: .day, value: 3, to: start)!
        let days = HealthTotals.reportingDays(start: start, end: end, calendar: calendar)
        let withSteps = days[0].key
        let invalidOnly = days[1].key
        let withValidWeight = days[2].key
        let steps = HealthTotals.QuantityMetric("steps", .stepCount, .count(), .sum)
        let actual = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps, weight], readBoundaries: nil) {
            var weights: [String: Double] = [:]
            weights[withSteps] = reading(2_001)
            weights[invalidOnly] = reading(2_001)
            weights[withValidWeight] = reading(76.424)
            return HealthTotals.DailyObservations(quantities: [[withSteps: 4_123], weights])
        }
        precondition(actual[withSteps]?.steps == 4_123 && actual[withSteps]?.health == nil)
        precondition(actual[invalidOnly] == nil)
        precondition(actual[withValidWeight]?.health == ["weightKg": 76.42])
        precondition(actual[withValidWeight]?.weightSourceID == nil)
    }

    private static func checkLimitedAuthorizationWindows() async throws {
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "Europe/Rome")!)
        let start = calendar.date(from: DateComponents(year: 2026, month: 3, day: 28))!
        let end = calendar.date(byAdding: .day, value: 3, to: start)!
        let days = HealthTotals.reportingDays(start: start, end: end, calendar: calendar)
        precondition(days.map(\.key) == ["2026-03-28", "2026-03-29", "2026-03-30"])
        let (earlier, boundary, later) = (days[0], days[1], days[2])
        precondition(boundary.sleep.duration == 23 * 60 * 60)
        let steps = HealthTotals.QuantityMetric("steps", .stepCount, .count(), .sum)
        let energy = HealthTotals.QuantityMetric("activeEnergyKcal", .activeEnergyBurned, .kilocalorie(), .sum)
        let weight = HealthTotals.weightMetric
        let sleep = HKCategoryType(.sleepAnalysis)
        let workout = HKWorkoutType.workoutType()
        let mindful = HKCategoryType(.mindfulSession)
        let weightReading = TrackedWeight(id: UUID(), kilograms: 76)
        let conflictingCutoff = boundary.civil.start.addingTimeInterval(60)
        let sleepReadings = days.map {
            HealthTotals.SleepReading(stage: .deep, interval: minuteInterval($0.civil.start, 0, 60), source: "watch")
        }
        let workoutSummary = ["workoutCount": 1.0, "workoutMinutes": 20.0]
        let observations = HealthTotals.DailyObservations(
            quantities: [[earlier.key: 100, boundary.key: 2_000, later.key: 0], [boundary.key: 125]],
            trackedWeights: [boundary.key: weightReading, later.key: weightReading],
            sleep: HealthTotals.SleepSamples(asleep: sleepReadings.map(\.interval), staged: sleepReadings),
            mindful: [minuteInterval(boundary.civil.start, 240, 260)],
            workouts: [boundary.key: workoutSummary, later.key: workoutSummary]
        )
        var events: [String] = []
        let actual = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps, energy], readBoundaries: {
            events.append("boundary")
            if events.count == 1 {
                return [steps.type: boundary.civil.start, sleep: boundary.civil.start,
                        weight.type: conflictingCutoff, mindful: boundary.civil.start]
            }
            return [steps.type: conflictingCutoff, workout: conflictingCutoff]
        }) {
            events.append("records")
            return observations
        }
        precondition(events == ["boundary", "records", "boundary"])
        precondition(actual[earlier.key] == nil)
        precondition(actual[boundary.key]?.steps == nil && actual[boundary.key]?.sleepMinutes == nil)
        precondition(actual[boundary.key]?.health == ["activeEnergyKcal": 125, "mindfulMinutes": 20])
        precondition(actual[boundary.key]?.weightSourceID == nil)
        precondition(actual[later.key]?.steps == 0 && actual[later.key]?.sleepMinutes == 60)
        let laterHealth = stages(deep: 60).merging(workoutSummary) { _, value in value }
        precondition(actual[later.key]?.health == laterHealth.merging(["weightKg": 76]) { _, value in value })
        precondition(actual[later.key]?.weightSourceID == weightReading.id)

        let exactSleepBoundary = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps, energy],
                                                                       readBoundaries: { [sleep: boundary.sleep.start] }) {
            observations
        }
        precondition(exactSleepBoundary[earlier.key]?.sleepMinutes == nil)
        precondition(exactSleepBoundary[boundary.key]?.sleepMinutes == 60)
        precondition(exactSleepBoundary[boundary.key]?.health?["sleepDeepMinutes"] == 60)

        // An older SDK has no reader. A supported OS with no positive boundary is equally non-inferential.
        let unsupported = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps, energy], readBoundaries: nil) {
            observations
        }
        let noPositiveBoundary = try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps, energy],
                                                                       readBoundaries: { [:] }) {
            observations
        }
        for result in [unsupported, noPositiveBoundary] {
            precondition(result[boundary.key]?.steps == 2_000 && result[boundary.key]?.sleepMinutes == 60)
            precondition(result[boundary.key]?.weightSourceID == weightReading.id)
        }
    }

    private static func checkHistoryResumesAfterAuthorizationBoundaryFailure() async throws {
        enum ProviderError: Error { case unavailable }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let queue = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let calendar = HealthTotals.calendar(in: TimeZone(identifier: "UTC")!)
        let start = calendar.date(from: DateComponents(year: 2026, month: 3, day: 1))!
        let end = calendar.date(byAdding: .day, value: 1, to: start)!
        let days = HealthTotals.reportingDays(start: start, end: end, calendar: calendar)
        let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let previous = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        let steps = HealthTotals.QuantityMetric("steps", .stepCount, .count(), .sum)

        func prepare(failAt lookupToFail: Int?) async throws -> HealthOutbox.Batch? {
            var lookups = 0
            return try await queue.enqueueHistoryWindow(next, requireForeground: {}) {
                try await HealthTotals.readDailyTotals(days: days, quantityMetrics: [steps], readBoundaries: {
                    lookups += 1
                    if lookups == lookupToFail { throw ProviderError.unavailable }
                    return [:]
                }) {
                    precondition(lookups == 1)
                    return HealthTotals.DailyObservations(quantities: [[days[0].key: 0]])
                }
            }?.batch
        }

        for lookup in [1, 2] {
            do {
                _ = try await prepare(failAt: lookup)
                preconditionFailure("A failed authorization lookup must never stage data or advance history.")
            } catch ProviderError.unavailable {
                let pending = try queue.pending()
                let checkpoint = try queue.historyCheckpoint(for: run)
                precondition(pending == nil && checkpoint == previous)
            }
        }
        let batch = try await prepare(failAt: nil)!
        let reopened = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let pending = try reopened.pending()
        let checkpoint = try reopened.historyCheckpoint(for: run)
        precondition(batch.sequence == 1 && pending == batch && checkpoint == previous)
        let body = try JSONSerialization.jsonObject(with: batch.body) as! [String: Any]
        precondition((body["days"] as? [String: [String: Int]]) == [days[0].key: ["steps": 0]])
        let receipt = Data(#"{"sequence":1,"lastSync":"2026-03-02T01:00:00.000Z","daysUpdated":1}"#.utf8)
        try reopened.acknowledge(batch, receipt: receipt)
        let accepted = try reopened.historyCheckpoint(for: run)
        precondition(accepted == next)
    }

    private static func checkOutbox() throws {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: directory) }
        let outbox = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let day = "2026-01-02"
        let group = stages(light: 180, deep: 60, rem: 90)
        let totals = DailyHealthTotal(steps: 3_000, sleepMinutes: 350, health: group)
        let batch = try outbox.enqueue([day: totals], timeZoneIdentifier: "Europe/Rome")!
        let body = try JSONSerialization.jsonObject(with: batch.body) as! [String: Any]
        let days = body["days"] as! [String: [String: Any]]
        precondition(days[day]?["sleepMinutes"] as? Int == 350)
        precondition(days[day]?["health"] as? [String: Double] == group)
    }

    private static func checkTransport() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [CapabilitiesResponseFixture.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }

        let supported = try await HealthCapabilities.read(origin: origin, token: token("a"), session: session)
        precondition(supported.capabilities == HealthCapabilities(sleepStages: true, micronutrients: false))
        precondition(supported.confirmsDeviceKey)
        let both = try await HealthCapabilities.read(origin: origin, token: token("k"), session: session).capabilities
        precondition(both == HealthCapabilities(sleepStages: true, micronutrients: true))
        let nutrients = try await HealthCapabilities.read(origin: origin, token: token("l"), session: session).capabilities
        precondition(nutrients == HealthCapabilities(sleepStages: false, micronutrients: true))
        let all = try await HealthCapabilities.read(origin: origin, token: token("6"), session: session).capabilities
        precondition(all == HealthCapabilities(sleepStages: true, micronutrients: true, expandedMicronutrients: true))
        let expansionOnly = try await HealthCapabilities.read(origin: origin, token: token("7"), session: session)
        precondition(expansionOnly.capabilities == HealthCapabilities(sleepStages: false, micronutrients: false, expandedMicronutrients: true))
        precondition(expansionOnly.confirmsDeviceKey)
        let noExpansion = try await HealthCapabilities.read(origin: origin, token: token("8"), session: session)
        precondition(noExpansion.capabilities == .unavailable && noExpansion.confirmsDeviceKey)
        let timeZoneOnly = try await HealthCapabilities.read(origin: origin, token: token("B"), session: session)
        precondition(timeZoneOnly.capabilities == HealthCapabilities(sleepStages: false, micronutrients: false,
                                                                     reportingTimeZone: "Europe/Rome"))
        precondition(timeZoneOnly.confirmsDeviceKey)
        let timeZoneAlias = try await HealthCapabilities.read(origin: origin, token: token("C"), session: session)
        precondition(timeZoneAlias.capabilities == HealthCapabilities(sleepStages: true, micronutrients: false,
                                                                      reportingTimeZone: "US/Eastern"))
        precondition(timeZoneAlias.confirmsDeviceKey)
        for identifier in ["UTC", "GMT", "GB", "CET", "Etc/GMT+1", "Asia/Calcutta", "America/Argentina/Buenos_Aires"] {
            precondition(HealthReportingTimeZone.isValid(identifier), "Rejected timezone \(identifier)")
        }
        for identifier in ["", " Europe/Rome", "Europe/Rome\n", "/Europe/Rome", "Europe//Rome", "Europe/Rome/",
                           "Europe/./Rome", "Europe/../Rome", "Europe\\Rome", "Europe/Nowhere", "PST", "GMT+0500", "UTC+02:00"] {
            precondition(!HealthReportingTimeZone.isValid(identifier), "Accepted invalid timezone \(identifier.debugDescription)")
        }
        for fixture: Character in ["b", "c", "d", "n", "o"] {
            let result = try await HealthCapabilities.read(origin: origin, token: token(fixture), session: session)
            precondition(result.capabilities == .unavailable, "Unexpected Health capability for fixture \(fixture)")
            precondition(result.confirmsDeviceKey == (fixture == "c"), "Unexpected keyed response for fixture \(fixture)")
        }
        let failures: [(HealthCapabilities.LookupError, [Character])] = [
            (.invalidResponse, ["e", "f", "g", "h", "j", "m", "r", "s", "t", "u", "z", "9", "A", "D", "E", "F", "G"]),
            (.temporarilyUnavailable, ["i", "p", "q", "1", "2"]),
            (.authorizationRequired, ["w", "x", "3", "4", "5"]),
        ]
        for (expected, fixtures) in failures {
            for fixture in fixtures {
                do {
                    _ = try await HealthCapabilities.read(origin: origin, token: token(fixture), session: session)
                    preconditionFailure("An uncertain discovery response was accepted for fixture \(fixture).")
                } catch let error as HealthCapabilities.LookupError {
                    precondition(error == expected, "Unexpected discovery error for fixture \(fixture).")
                }
            }
        }
        let legacy = try await HealthCapabilities.read(
            origin: origin, token: String(repeating: "x", count: 43), session: session)
        precondition(legacy.capabilities == .unavailable && !legacy.confirmsDeviceKey)

        do {
            _ = try await Task {
                withUnsafeCurrentTask { $0?.cancel() }
                return try await HealthCapabilities.read(origin: origin, token: token("a"), session: session)
            }.value
            preconditionFailure("Capability probing swallowed cancellation.")
        } catch is CancellationError {}
    }

    private static func checkOnlyExactNativeDeviceChallengeConfirmsKeyRejection() {
        let versioned = token("v")
        let validBody = Data(deviceKeyChallenge.utf8)
        let exactHeaders = ["Content-Type": "application/json; charset=utf-8", "WWW-Authenticate": "Bearer"]
        let batchEndpoint = origin.appending(path: "api/v1/health/batches")
        let anotherOrigin = URL(string: "https://fitness.example.org:9443")!
        func response(_ url: URL = endpoint, status: Int = 401, headers: [String: String]? = nil) -> HTTPURLResponse {
            HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers ?? exactHeaders)!
        }

        let digest = HealthDeviceKeyRejected.fingerprint(origin: origin, token: versioned)!
        precondition(digest.count == 64 && digest.allSatisfy { "0123456789abcdef".contains($0) })
        for route in [endpoint, batchEndpoint] {
            let rejection = HealthDeviceKeyRejected.confirmed(response: response(route), body: validBody,
                                                               origin: origin, token: versioned)
            precondition(rejection?.digest == digest)
        }
        var oversizedHeaders = exactHeaders
        oversizedHeaders["Content-Length"] = "8192"
        let invalid: [(response: HTTPURLResponse, body: Data, token: String)] = [
            (response(status: 403), validBody, versioned),
            (response(status: 503), validBody, versioned),
            (response(origin.appending(path: "api/health-sync")), validBody, versioned),
            (response(anotherOrigin.appending(path: "api/v1/health/batches")), validBody, versioned),
            (response(headers: ["Content-Type": "application/json"]), validBody, versioned),
            (response(headers: ["Content-Type": "application/json", "WWW-Authenticate": "Basic"]), validBody, versioned),
            (response(headers: ["Content-Type": "text/html", "WWW-Authenticate": "Bearer"]), validBody, versioned),
            (response(headers: oversizedHeaders), validBody, versioned),
            (response(), Data((deviceKeyChallenge + String(repeating: " ", count: 8192)).utf8), versioned),
            (response(), Data(#"{"error":"Health sync needs a valid device bearer."#.utf8), versioned),
            (response(), Data(#"{"error":"Health sync needs a valid device bearer.","more":"detail"}"#.utf8), versioned),
            (response(), Data(agentChallenge.utf8), versioned),
            (response(), validBody, String(repeating: "x", count: 43)),
        ]
        for (index, fixture) in invalid.enumerated() {
            let rejection = HealthDeviceKeyRejected.confirmed(response: fixture.response, body: fixture.body,
                                                               origin: origin, token: fixture.token)
            precondition(rejection == nil, "An unrelated response was accepted as device key rejection at fixture \(index).")
        }
    }

    @MainActor
    private static func checkDeviceKeyPauseKeepsExactQueuedUpload() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [CapabilitiesResponseFixture.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let suite = "org.example.fitnesslog.device-key-fixture.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let rejectedKey = token("v")
        let replacementKey = token("a")
        let anotherOrigin = URL(string: "https://fitness.example.org:9443")!
        let pause = HealthDeviceKeyPause(defaults: defaults)
        let queue = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let totals = DailyHealthTotal(steps: 3_000, sleepMinutes: 350, health: nil)
        let batch = try queue.enqueue(["2026-01-02": totals], timeZoneIdentifier: "Europe/Rome")!
        let stateFile = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first!
        let originalState = try Data(contentsOf: stateFile)
        precondition(!pause.needsCheck && !pause.blocksAutomatic(origin: origin, token: rejectedKey))

        let rejection: HealthDeviceKeyRejected
        do {
            _ = try await HealthCapabilities.read(origin: origin, token: rejectedKey, session: session)
            preconditionFailure("The native device key rejection was accepted as a capabilities response.")
        } catch let confirmed as HealthDeviceKeyRejected {
            rejection = confirmed
        }
        pause.record(rejection)
        let stored = defaults.persistentDomain(forName: suite) ?? [:]
        precondition(stored.values.compactMap { $0 as? String } == [rejection.digest])
        precondition(!rejection.digest.contains(rejectedKey) && !rejection.digest.contains(origin.absoluteString))

        let reopenedPause = HealthDeviceKeyPause(defaults: UserDefaults(suiteName: suite)!)
        let reopenedQueue = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        precondition(reopenedPause.needsCheck && reopenedPause.blocksAutomatic(origin: origin, token: rejectedKey))
        precondition(!reopenedPause.blocksAutomatic(origin: origin, token: replacementKey))
        precondition(!reopenedPause.blocksAutomatic(origin: anotherOrigin, token: rejectedKey))
        reopenedPause.clearIfAccepted(origin: origin, token: replacementKey)
        reopenedPause.clearIfAccepted(origin: anotherOrigin, token: rejectedKey)
        precondition(reopenedPause.blocksAutomatic(origin: origin, token: rejectedKey))
        let retry = try reopenedQueue.pending()!
        let afterRejection = try Data(contentsOf: stateFile)
        precondition(retry == batch && afterRejection == originalState)

        let receipt = Data(#"{"sequence":1,"lastSync":"2026-02-01T12:05:45.000Z","daysUpdated":1}"#.utf8)
        try reopenedQueue.acknowledge(retry, receipt: receipt)
        reopenedPause.clearIfAccepted(origin: origin, token: rejectedKey)
        let pending = try reopenedQueue.pending()
        precondition(pending == nil && !reopenedPause.needsCheck)
        precondition(!pause.blocksAutomatic(origin: origin, token: rejectedKey))

        reopenedPause.record(rejection)
        reopenedPause.clear()
        precondition(!reopenedPause.needsCheck && !reopenedPause.blocksAutomatic(origin: origin, token: replacementKey))
    }

    @MainActor
    private static func checkHistoryResumesAfterCapabilityFailure() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [CapabilitiesResponseFixture.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let queue = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let formatter = ISO8601DateFormatter()
        let start = formatter.date(from: "2026-01-02T00:00:00Z")!
        let end = formatter.date(from: "2026-02-01T00:00:00Z")!
        let run = try queue.beginHistory(timeZone: "UTC", migrating: start)
        let previous = HealthOutbox.HistoryCheckpoint(run: run, nextDate: start, completed: false)
        let next = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: false)
        let file = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil).first!
        let original = try Data(contentsOf: file)
        var reads = 0

        func prepare() async throws -> HealthOutbox.Batch? {
            let capabilities = try await HealthCapabilities.read(origin: origin, token: token("y"), session: session).capabilities
            return try await queue.enqueueHistoryWindow(next, requireForeground: {}) {
                reads += 1
                var health = capabilities.sleepStages ? stages(light: 180, deep: 60, rem: 90) : [:]
                if capabilities.micronutrients { health["vitaminDUg"] = 50.1255 }
                if capabilities.expandedMicronutrients { health["potassiumMg"] = 0 }
                return ["2026-01-02": DailyHealthTotal(steps: 3_000, sleepMinutes: 350, health: health)]
            }?.batch
        }

        do {
            _ = try await prepare()
            preconditionFailure("A temporary capability failure advanced history.")
        } catch HealthCapabilities.LookupError.temporarilyUnavailable {
            let unchanged = try Data(contentsOf: file)
            let pending = try queue.pending()
            let checkpoint = try queue.historyCheckpoint(for: run)
            precondition(reads == 0 && unchanged == original && pending == nil && checkpoint == previous)
        }

        let batch = try await prepare()!
        let body = try JSONSerialization.jsonObject(with: batch.body) as! [String: Any]
        let days = body["days"] as! [String: [String: Any]]
        precondition(reads == 1 && batch.sequence == 1 && days.keys.sorted() == ["2026-01-02"])
        precondition(days["2026-01-02"]?["sleepMinutes"] as? Int == 350)
        var expected = stages(light: 180, deep: 60, rem: 90)
        expected["vitaminDUg"] = 50.1255
        expected["potassiumMg"] = 0
        precondition(days["2026-01-02"]?["health"] as? [String: Double] == expected)
        let reopened = HealthOutbox(origin: origin, deviceID: device, directory: directory)
        let pending = try reopened.pending()
        precondition(pending == batch)
        let receipt = Data(#"{"sequence":1,"lastSync":"2026-02-01T12:05:45.000Z","daysUpdated":1}"#.utf8)
        try reopened.acknowledge(batch, receipt: receipt)
        let checkpoint = try reopened.historyCheckpoint(for: run)
        precondition(checkpoint == next)
    }

    private static func minuteInterval(_ base: Date, _ start: Int, _ end: Int) -> DateInterval {
        DateInterval(start: base.addingTimeInterval(Double(start) * 60), end: base.addingTimeInterval(Double(end) * 60))
    }

    private static func stages(light: Double = 0, deep: Double = 0, rem: Double = 0, awake: Double = 0) -> [String: Double] {
        ["sleepLightMinutes": light, "sleepDeepMinutes": deep, "sleepRemMinutes": rem, "sleepAwakeMinutes": awake]
    }
}

private final class CapabilitiesResponseFixture: URLProtocol, @unchecked Sendable {
    private final class Recovery: @unchecked Sendable {
        private let lock = NSLock()
        private var calls = 0

        func shouldFail() -> Bool {
            lock.lock()
            defer { lock.unlock() }
            calls += 1
            return calls == 1
        }
    }

    private static let recovery = Recovery()

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == origin.host }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        precondition(request.url == endpoint && request.httpMethod == "GET")
        precondition(request.value(forHTTPHeaderField: "Accept") == "application/json")
        precondition(request.httpBody == nil)
        guard let bearer = request.value(forHTTPHeaderField: "Authorization"),
              let fixture = bearer.last, bearer == "Bearer \(token(fixture))" else {
            preconditionFailure("Capability probing touched the server without an ingest bearer.")
        }

        var url = endpoint
        var status = 200
        var body = #"{"sleepStages":true}"#
        var contentType = "application/json; charset=utf-8"
        var headers: [String: String] = [:]
        switch fixture {
        case "a": break
        case "b": status = 404
        case "c": body = #"{"sleepStages":false}"#
        case "d": body = #"{"otherCapability":true}"#
        case "e": body = #"{"sleepStages":"true"}"#
        case "f": contentType = "text/html"
        case "g": body += String(repeating: " ", count: 4097)
        case "h": url = origin.appending(path: "other-endpoint")
        case "i":
            client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet))
            return
        case "j": status = 307
        case "k": body = #"{"sleepStages":true,"micronutrients":true}"#
        case "l": body = #"{"sleepStages":false,"micronutrients":true}"#
        case "m": body = #"{"sleepStages":true,"micronutrients":"true"}"#
        case "n": status = 501
        case "o":
            status = 401
            body = agentChallenge
            headers["WWW-Authenticate"] = "Bearer"
        case "p": status = 408
        case "q": status = 429
        case "r": status = 403
        case "s": body = #"{"sleepStages":"#
        case "t":
            status = 404
            url = origin.appending(path: "other-endpoint")
        case "u": headers["Content-Length"] = "8192"
        case "v":
            status = 401
            body = deviceKeyChallenge
            headers["WWW-Authenticate"] = "Bearer"
        case "w": status = 401
        case "x":
            status = 401
            body = agentChallenge
        case "y":
            if Self.recovery.shouldFail() { status = 503 }
            else { body = #"{"sleepStages":true,"micronutrients":true,"expandedMicronutrients":true}"# }
        case "z": body = #"{"sleepStages":true,"micronutrients":null}"#
        case "1": status = 500
        case "2": status = 504
        case "3":
            status = 401
            body = deviceKeyChallenge
            headers["WWW-Authenticate"] = "Basic"
        case "4":
            status = 401
            body = deviceKeyChallenge
            headers["WWW-Authenticate"] = "Bearer"
            contentType = "text/html"
        case "5":
            status = 401
            body = deviceKeyChallenge
            headers["WWW-Authenticate"] = "Bearer"
            headers["Content-Length"] = "8192"
        case "6": body = #"{"sleepStages":true,"micronutrients":true,"expandedMicronutrients":true}"#
        case "7": body = #"{"expandedMicronutrients":true}"#
        case "8": body = #"{"expandedMicronutrients":false}"#
        case "9": body = #"{"expandedMicronutrients":null}"#
        case "A": body = #"{"expandedMicronutrients":"true"}"#
        case "B": body = #"{"reportingTimezone":"Europe/Rome"}"#
        case "C": body = #"{"sleepStages":true,"reportingTimezone":"US/Eastern"}"#
        case "D": body = #"{"reportingTimezone":null}"#
        case "E": body = #"{"reportingTimezone":3600}"#
        case "F": body = #"{"sleepStages":true,"reportingTimezone":"GMT+05:00"}"#
        case "G": body = #"{"reportingTimezone":"Europe/../Rome"}"#
        default: preconditionFailure("Unexpected capability fixture.")
        }
        headers["Content-Type"] = contentType
        let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
