import Foundation
import HealthKit

struct DailyHealthTotal: Codable, Sendable {
    var steps: Int?
    var sleepMinutes: Int?
    var health: [String: Double]?
    var weightSourceID: UUID? = nil

    private enum CodingKeys: String, CodingKey {
        case steps, sleepMinutes, health
    }
}

struct WeightEvidencePage: Sendable {
    let anchor: Data
    let addedIDsByDay: [String: Set<UUID>]
    let deletedIDs: Set<UUID>
    let hasMore: Bool
    var reportingDay: String? = nil
    var addedIDsToday: Set<UUID> = []
}

struct TrackedWeight: Equatable, Sendable {
    let id: UUID
    let kilograms: Double
}

enum HealthTotals {
    enum ReadPolicy: Sendable {
        case recent
        case history
    }

    private static let maxParallelQueries = 5
    private static let weightEvidencePageLimit = 200
    private static let asleepValues: Set<Int> = [
        HKCategoryValueSleepAnalysis.asleepUnspecified.rawValue,
        HKCategoryValueSleepAnalysis.asleepCore.rawValue,
        HKCategoryValueSleepAnalysis.asleepDeep.rawValue,
        HKCategoryValueSleepAnalysis.asleepREM.rawValue
    ]

    enum SleepStage: CaseIterable, Hashable, Sendable {
        case light, deep, rem, awake

        init?(categoryValue: Int) {
            switch HKCategoryValueSleepAnalysis(rawValue: categoryValue) {
            case .asleepCore: self = .light
            case .asleepDeep: self = .deep
            case .asleepREM: self = .rem
            case .awake: self = .awake
            default: return nil
            }
        }

        var metric: String {
            switch self {
            case .light: "sleepLightMinutes"
            case .deep: "sleepDeepMinutes"
            case .rem: "sleepRemMinutes"
            case .awake: "sleepAwakeMinutes"
            }
        }
    }

    struct SleepReading: Sendable {
        let stage: SleepStage
        let interval: DateInterval
        let source: String
    }

    struct SleepSamples: Sendable {
        let asleep: [DateInterval]
        let staged: [SleepReading]
    }

    struct WorkoutTransition: Sendable {
        let date: Date
        let paused: Bool

        init(date: Date, paused: Bool) {
            self.date = date
            self.paused = paused
        }

        init?(_ event: HKWorkoutEvent) {
            switch event.type {
            case .pause, .motionPaused:
                self.init(date: event.dateInterval.start, paused: true)
            case .resume, .motionResumed:
                self.init(date: event.dateInterval.start, paused: false)
            default:
                return nil
            }
        }
    }

    struct WorkoutReading: Sendable {
        let interval: DateInterval
        let activeSeconds: TimeInterval
        var transitions: [WorkoutTransition] = []
        var identity: WorkoutIdentity? = nil
    }

    struct WorkoutIdentity: Hashable, Sendable {
        let externalID: UUID
        let activity: UInt

        init?(metadata: [String: Any]?, activity: HKWorkoutActivityType) {
            guard let value = metadata?[HKMetadataKeyExternalUUID] as? String,
                  let id = UUID(uuidString: value) else { return nil }
            self.externalID = id
            self.activity = activity.rawValue
        }
    }

    private struct WorkoutCopyKey: Hashable {
        let identity: WorkoutIdentity
        let interval: DateInterval
        let activeSeconds: TimeInterval

        init?(_ workout: WorkoutReading) {
            guard let identity = workout.identity else { return nil }
            self.identity = identity
            self.interval = workout.interval
            self.activeSeconds = workout.activeSeconds
        }
    }

    static func calendar(in timeZone: TimeZone) -> Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = timeZone
        return calendar
    }

    enum Rule {
        case sum, average, latest

        var options: HKStatisticsOptions {
            switch self {
            case .sum: .cumulativeSum
            case .average: .discreteAverage
            case .latest: .mostRecent
            }
        }

        func quantity(from stats: HKStatistics) -> HKQuantity? {
            switch self {
            case .sum: stats.sumQuantity()
            case .average: stats.averageQuantity()
            case .latest: stats.mostRecentQuantity()
            }
        }
    }

    struct QuantityMetric {
        let key: String
        let identifier: HKQuantityTypeIdentifier
        let unit: HKUnit
        let rule: Rule
        let multiplier: Double
        let maximum: Double
        let decimalScale: Double

        init(_ key: String, _ identifier: HKQuantityTypeIdentifier, _ unit: HKUnit, _ rule: Rule,
             multiplier: Double = 1, maximum: Double = 1_000_000, decimalScale: Double = 100) {
            self.key = key
            self.identifier = identifier
            self.unit = unit
            self.rule = rule
            self.multiplier = multiplier
            self.maximum = maximum
            self.decimalScale = decimalScale
        }

        var type: HKQuantityType { HKQuantityType(identifier) }

        func measurement(_ quantity: HKQuantity) -> Double? {
            let value = quantity.doubleValue(for: unit) * multiplier
            guard value.isFinite && (0...maximum).contains(value) else { return nil }
            return (value * decimalScale).rounded() / decimalScale
        }
    }

    private static let perMinute = HKUnit.count().unitDivided(by: .minute())
    private static let glucoseUnit = HKUnit.gramUnit(with: .milli).unitDivided(by: .literUnit(with: .deci))
    private static let oxygenUptake = HKUnit.literUnit(with: .milli).unitDivided(by: HKUnit.gramUnit(with: .kilo).unitMultiplied(by: .minute()))
    private static let stepMetric = QuantityMetric("steps", .stepCount, .count(), .sum)
    static let weightMetric = QuantityMetric("weightKg", .bodyMass, .gramUnit(with: .kilo), .latest, maximum: 2_000)
    private static let metrics: [QuantityMetric] = [
        stepMetric,
        .init("activeEnergyKcal", .activeEnergyBurned, .kilocalorie(), .sum),
        .init("restingEnergyKcal", .basalEnergyBurned, .kilocalorie(), .sum),
        .init("exerciseMinutes", .appleExerciseTime, .minute(), .sum),
        .init("standMinutes", .appleStandTime, .minute(), .sum),
        .init("flightsClimbed", .flightsClimbed, .count(), .sum),
        .init("walkRunKm", .distanceWalkingRunning, .meterUnit(with: .kilo), .sum),
        .init("cyclingKm", .distanceCycling, .meterUnit(with: .kilo), .sum),
        .init("swimmingKm", .distanceSwimming, .meterUnit(with: .kilo), .sum),
        .init("heartRateBpm", .heartRate, perMinute, .average),
        .init("restingHeartRateBpm", .restingHeartRate, perMinute, .latest),
        .init("walkingHeartRateBpm", .walkingHeartRateAverage, perMinute, .latest),
        .init("heartRateVariabilityMs", .heartRateVariabilitySDNN, .secondUnit(with: .milli), .average),
        .init("respiratoryRate", .respiratoryRate, perMinute, .average),
        .init("bloodOxygenPct", .oxygenSaturation, .percent(), .average, multiplier: 100),
        .init("cardioFitness", .vo2Max, oxygenUptake, .latest),
        .init("bloodGlucoseMgDl", .bloodGlucose, glucoseUnit, .average),
        .init("bodyTempC", .bodyTemperature, .degreeCelsius(), .latest),
        .init("wristTempC", .appleSleepingWristTemperature, .degreeCelsius(), .latest),
        weightMetric,
        .init("bmi", .bodyMassIndex, .count(), .latest),
        .init("bodyFatPct", .bodyFatPercentage, .percent(), .latest, multiplier: 100),
        .init("leanMassKg", .leanBodyMass, .gramUnit(with: .kilo), .latest),
        .init("waistCm", .waistCircumference, .meterUnit(with: .centi), .latest),
        .init("waterMl", .dietaryWater, .literUnit(with: .milli), .sum),
        .init("dietaryEnergyKcal", .dietaryEnergyConsumed, .kilocalorie(), .sum),
        .init("carbohydrateG", .dietaryCarbohydrates, .gram(), .sum),
        .init("proteinG", .dietaryProtein, .gram(), .sum),
        .init("fatG", .dietaryFatTotal, .gram(), .sum),
        .init("fiberG", .dietaryFiber, .gram(), .sum),
        .init("sugarG", .dietarySugar, .gram(), .sum),
        .init("sodiumMg", .dietarySodium, .gramUnit(with: .milli), .sum),
        .init("caffeineMg", .dietaryCaffeine, .gramUnit(with: .milli), .sum),
        .init("environmentalAudioDb", .environmentalAudioExposure, .decibelAWeightedSoundPressureLevel(), .average),
        .init("headphoneAudioDb", .headphoneAudioExposure, .decibelAWeightedSoundPressureLevel(), .average)
    ]

    private static let sleepType = HKCategoryType(.sleepAnalysis)
    private static let mindfulType = HKCategoryType(.mindfulSession)
    private static let workoutType = HKWorkoutType.workoutType()
    private static let bloodPressureType = HKCorrelationType(.bloodPressure)
    private static let systolicType = HKQuantityType(.bloodPressureSystolic)
    private static let diastolicType = HKQuantityType(.bloodPressureDiastolic)
    private static let standardSampleTypes: [HKSampleType] = [sleepType, mindfulType, workoutType]
    // HealthKit authorizes correlation members separately and can return a partial correlation.
    private static let additionalReadTypes = standardSampleTypes + [systolicType, diastolicType]

    // Transport caps are 100 g expressed in the wire unit. These are size limits for the recorded values.
    static let micronutrientMetrics: [QuantityMetric] = [
        .init("vitaminDUg", .dietaryVitaminD, .gramUnit(with: .micro), .sum, maximum: 100_000_000, decimalScale: 10_000),
        .init("vitaminB12Ug", .dietaryVitaminB12, .gramUnit(with: .micro), .sum, maximum: 100_000_000, decimalScale: 10_000),
        .init("ironMg", .dietaryIron, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000),
        .init("calciumMg", .dietaryCalcium, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000)
    ]

    static let expandedMicronutrientMetrics: [QuantityMetric] = [
        .init("potassiumMg", .dietaryPotassium, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000),
        .init("magnesiumMg", .dietaryMagnesium, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000),
        .init("zincMg", .dietaryZinc, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000),
        .init("vitaminCMg", .dietaryVitaminC, .gramUnit(with: .milli), .sum, maximum: 100_000, decimalScale: 10_000)
    ]

    static func selectedMetrics(includeMicronutrients: Bool, includeExpandedMicronutrients: Bool) -> [QuantityMetric] {
        metrics + (includeMicronutrients ? micronutrientMetrics : [])
            + (includeExpandedMicronutrients ? expandedMicronutrientMetrics : [])
    }

    static func sampleTypes(includeMicronutrients: Bool, includeExpandedMicronutrients: Bool) -> [HKSampleType] {
        selectedMetrics(includeMicronutrients: includeMicronutrients, includeExpandedMicronutrients: includeExpandedMicronutrients)
            .map(\.type) + additionalReadTypes
    }

    static var sampleTypes: [HKSampleType] {
        sampleTypes(includeMicronutrients: true, includeExpandedMicronutrients: true)
    }

    // Body Mass can be written by a scale without an activity or sleep update.
    static var observerTypes: [HKSampleType] { [stepMetric.type, sleepType, workoutType, weightMetric.type] }

    struct ReportingDay: Sendable {
        let key: String
        let civil: DateInterval
        let sleep: DateInterval
    }

    struct BloodPressurePair: Equatable, Sendable {
        let systolic: Double
        let diastolic: Double
    }

    struct BloodPressureReading: Sendable {
        struct Component: Sendable {
            let start: Date
            let end: Date
            let millimetersOfMercury: Double
        }

        let id: UUID
        let start: Date
        let end: Date
        let systolic: Component
        let diastolic: Component
    }

    struct DailyObservations {
        var quantities: [[String: Double]] = []
        var trackedWeights: [String: TrackedWeight] = [:]
        var sleep: SleepSamples?
        var mindful: [DateInterval] = []
        var workouts: [String: [String: Double]] = [:]
        var bloodPressures: [String: BloodPressurePair] = [:]
    }

    typealias AuthorizationBoundaryReader = () async throws -> [HKObjectType: Date]

    static func fetch(
        from store: HKHealthStore, timeZone: TimeZone, includeWeightProvenance: Bool = false,
        includeSleepStages: Bool = false, includeMicronutrients: Bool = false, includeExpandedMicronutrients: Bool = false,
        now: Date = .now
    ) async throws -> [String: DailyHealthTotal] {
        let calendar = calendar(in: timeZone)
        let today = calendar.startOfDay(for: now)
        let start = calendar.date(byAdding: .day, value: -6, to: today) ?? today
        return try await fetch(from: store, start: start, end: now, timeZone: timeZone,
                               includeWeightProvenance: includeWeightProvenance, includeSleepStages: includeSleepStages,
                               includeMicronutrients: includeMicronutrients, includeExpandedMicronutrients: includeExpandedMicronutrients)
    }

    static func fetch(
        from store: HKHealthStore, start: Date, end: Date, timeZone: TimeZone,
        includeWeightProvenance: Bool = false, includeSleepStages: Bool = false, includeMicronutrients: Bool = false,
        includeExpandedMicronutrients: Bool = false, readPolicy: ReadPolicy = .recent
    ) async throws -> [String: DailyHealthTotal] {
        let calendar = calendar(in: timeZone)
        let days = reportingDays(start: start, end: end, calendar: calendar)
        guard let first = days.first, let last = days.last else { return [:] }
        let window = DateInterval(start: first.civil.start, end: end)
        let sleepWindow = DateInterval(start: first.sleep.start, end: min(last.sleep.end, end))
        let intervals = DateComponents(calendar: calendar, timeZone: timeZone, day: 1)
        let selected = selectedMetrics(includeMicronutrients: includeMicronutrients,
                                       includeExpandedMicronutrients: includeExpandedMicronutrients)
        let quantityMetrics = includeWeightProvenance ? selected.filter { $0.identifier != .bodyMass } : selected
        let types = Set<HKObjectType>(selected.map(\.type) + additionalReadTypes)
        return try await readDailyTotals(days: days, quantityMetrics: quantityMetrics,
                                         readBoundaries: authorizationBoundaryReader(from: store, types: types)) {
            async let quantities = mapQueries(quantityMetrics) { metric in
                try await optionalQuery(readPolicy) {
                    try await quantityTotals(from: store, metric: metric, days: days, intervals: intervals, window: window)
                } ?? [:]
            }
            async let trackedWeights = includeWeightProvenance ? optionalQuery(readPolicy) {
                try await trackedWeightsByDay(from: store, window: window, calendar: calendar)
            } : nil
            async let sleep = optionalQuery(readPolicy) {
                try await sleepSamples(from: store, window: sleepWindow, includeSleepStages: includeSleepStages)
            }
            async let mindful = optionalQuery(readPolicy) {
                let samples = try await categorySamples(from: store, type: mindfulType, window: window)
                return mergedCategoryIntervals(from: samples, in: window)
            }
            async let workouts = optionalQuery(readPolicy) {
                try await workoutTotals(from: store, window: window, calendar: calendar)
            }
            async let bloodPressures = optionalQuery(readPolicy) {
                try await bloodPressureTotals(from: store, window: window, days: days, calendar: calendar)
            }
            return try await DailyObservations(quantities: quantities, trackedWeights: trackedWeights ?? [:],
                                               sleep: sleep, mindful: mindful ?? [], workouts: workouts ?? [:],
                                               bloodPressures: bloodPressures ?? [:])
        }
    }

    private static func authorizationBoundaryReader(from store: HKHealthStore,
                                                     types: Set<HKObjectType>) -> AuthorizationBoundaryReader? {
        #if compiler(>=6.4)
        if #available(iOS 27, macOS 27, *) {
            return { try await store.earliestAuthorizedSampleDate(for: types) }
        }
        #endif
        return nil
    }

    static func readDailyTotals(
        days: [ReportingDay], quantityMetrics: [QuantityMetric], readBoundaries: AuthorizationBoundaryReader?,
        readObservations: () async throws -> DailyObservations
    ) async throws -> [String: DailyHealthTotal] {
        let initialBoundaries = try await readBoundaries?() ?? [:]
        let observations = try await readObservations()
        let latestBoundaries = try await readBoundaries?() ?? [:]
        // When permission changes during a read, either positive cutoff can explain a partial result.
        // An absent cutoff leaves full and denied access indistinguishable.
        let boundaries = initialBoundaries.merging(latestBoundaries, uniquingKeysWith: max)
        func covers(_ type: HKObjectType, _ window: DateInterval) -> Bool {
            boundaries[type].map { $0 <= window.start } ?? true
        }

        return Dictionary(uniqueKeysWithValues: days.compactMap { day in
            var health = covers(workoutType, day.civil) ? observations.workouts[day.key] ?? [:] : [:]
            var steps: Int?
            for (metric, values) in zip(quantityMetrics, observations.quantities) {
                guard covers(metric.type, day.civil), let value = values[day.key] else { continue }
                if metric.identifier == .stepCount {
                    if (0...200_000).contains(value) { steps = Int(value.rounded()) }
                } else {
                    health[metric.key] = value
                }
            }
            var weightSourceID: UUID?
            if covers(weightMetric.type, day.civil), let weight = observations.trackedWeights[day.key],
               validWeight(weight.kilograms) {
                health[weightMetric.key] = weight.kilograms
                weightSourceID = weight.id
            }
            if covers(mindfulType, day.civil), let minutes = minutes(in: day.civil, from: observations.mindful) {
                health["mindfulMinutes"] = Double(minutes)
            }
            if covers(systolicType, day.civil), covers(diastolicType, day.civil),
               let pair = observations.bloodPressures[day.key] {
                health["systolicMmHg"] = pair.systolic
                health["diastolicMmHg"] = pair.diastolic
            }
            var sleep: Int?
            if covers(sleepType, day.sleep), let readings = observations.sleep {
                sleep = minutes(in: day.sleep, from: readings.asleep)
                if let stages = sleepStages(in: day.sleep, from: readings.staged) {
                    health.merge(stages) { _, stagedValue in stagedValue }
                }
            }
            guard steps != nil || sleep != nil || !health.isEmpty else { return nil }
            return (day.key, DailyHealthTotal(steps: steps, sleepMinutes: sleep, health: health.isEmpty ? nil : health,
                                              weightSourceID: weightSourceID))
        })
    }

    static func weightEvidence(
        from store: HKHealthStore, after data: Data?, timeZone: TimeZone
    ) async throws -> WeightEvidencePage {
        var anchor: HKQueryAnchor?
        if let data {
            guard let saved = try NSKeyedUnarchiver.unarchivedObject(ofClass: HKQueryAnchor.self, from: data) else {
                throw WeightReadError.invalidAnchor
            }
            anchor = saved
        }
        let query = HKAnchoredObjectQueryDescriptor(
            predicates: [.quantitySample(type: weightMetric.type)], anchor: anchor, limit: weightEvidencePageLimit
        )
        let result = try await query.result(for: store)
        let next = try NSKeyedArchiver.archivedData(withRootObject: result.newAnchor, requiringSecureCoding: true)
        return weightEvidencePage(anchor: next, addedSamples: result.addedSamples,
                                  deletedIDs: Set(result.deletedObjects.map(\.uuid)), timeZone: timeZone, now: .now)
    }

    static func weightEvidencePage(anchor: Data, addedSamples: [HKQuantitySample], deletedIDs: Set<UUID>,
                                   timeZone: TimeZone, now: Date) -> WeightEvidencePage {
        let calendar = calendar(in: timeZone)
        let startOfToday = calendar.startOfDay(for: now)
        let startOfTomorrow = calendar.dateInterval(of: .day, for: now)?.end ?? startOfToday
        let formatter = dateFormatter(calendar: calendar)
        var completed: [String: Set<UUID>] = [:]
        var today = Set<UUID>()
        for sample in addedSamples {
            if sample.startDate < startOfToday {
                completed[formatter.string(from: sample.startDate), default: []].insert(sample.uuid)
            } else if sample.startDate < startOfTomorrow {
                today.insert(sample.uuid)
            }
        }
        // HealthKit does not expose a continuation flag. A nonempty page always gets another read.
        return WeightEvidencePage(anchor: anchor, addedIDsByDay: completed, deletedIDs: deletedIDs,
                                  hasMore: !addedSamples.isEmpty || !deletedIDs.isEmpty,
                                  reportingDay: formatter.string(from: startOfToday), addedIDsToday: today)
    }

    static func latestTrackedWeight(
        from store: HKHealthStore, on day: String, timeZone: TimeZone, now: Date = .now
    ) async throws -> TrackedWeight? {
        let calendar = calendar(in: timeZone)
        let formatter = dateFormatter(calendar: calendar)
        guard day.utf8.count == 10, day >= "1901-01-01",
              let date = formatter.date(from: day), formatter.string(from: date) == day,
              let civil = calendar.dateInterval(of: .day, for: date), civil.start <= now else {
            throw WeightReadError.invalidDay
        }
        let end = min(civil.end, now)
        guard civil.start < end else { return nil }
        let window = DateInterval(start: civil.start, end: end)
        return try await readWeightInCoveredDay(start: civil.start,
            readBoundaries: authorizationBoundaryReader(from: store, types: [weightMetric.type])) {
                try await trackedWeightsByDay(from: store, window: window, calendar: calendar)[day]
            }
    }

    static func readWeightInCoveredDay(start: Date, readBoundaries: AuthorizationBoundaryReader?,
                                      read: () async throws -> TrackedWeight?) async throws -> TrackedWeight? {
        func checkCoverage() async throws {
            if let readBoundaries, let earliest = try await readBoundaries()[weightMetric.type], earliest > start {
                throw WeightReadError.incompleteDay
            }
        }

        try await checkCoverage()
        let weight = try await read()
        // A newly limited day can make an existing replacement look absent.
        try await checkCoverage()
        if let weight, !validWeight(weight.kilograms) { throw WeightReadError.invalidWeight }
        return weight
    }

    static func earliestSampleDate(
        from store: HKHealthStore, before end: Date, includeMicronutrients: Bool = false, includeExpandedMicronutrients: Bool = false
    ) async throws -> Date? {
        let start = store.earliestPermittedSampleDate()
        let types = selectedMetrics(includeMicronutrients: includeMicronutrients,
                                    includeExpandedMicronutrients: includeExpandedMicronutrients).map(\.type)
            + standardSampleTypes + [bloodPressureType]
        let dates = try await mapQueries(types) { type in
            try await optionalQuery(.history) {
                let predicate = HKQuery.predicateForSamples(withStart: start, end: end, options: .strictStartDate)
                let query = HKSampleQueryDescriptor(
                    predicates: [.sample(type: type, predicate: predicate)],
                    sortDescriptors: [SortDescriptor(\HKSample.startDate)],
                    limit: 1
                )
                return try await query.result(for: store).first?.startDate
            } ?? nil
        }
        return dates.compactMap { $0 }.min()
    }

    static func reportingDays(start: Date, end: Date, calendar: Calendar) -> [ReportingDay] {
        guard start < end else { return [] }
        let keyFormatter = dateFormatter(calendar: calendar)
        var days: [ReportingDay] = []
        var day = calendar.startOfDay(for: start)
        while day < end {
            guard let civil = calendar.dateInterval(of: .day, for: day),
                  let yesterday = calendar.date(byAdding: .day, value: -1, to: day),
                  let priorNoon = calendar.date(bySettingHour: 12, minute: 0, second: 0, of: yesterday),
                  let noon = calendar.date(bySettingHour: 12, minute: 0, second: 0, of: day)
            else { break }
            days.append(ReportingDay(
                key: keyFormatter.string(from: day),
                civil: civil,
                sleep: DateInterval(start: priorNoon, end: noon)
            ))
            day = civil.end
        }
        return days
    }

    private static func dateFormatter(calendar: Calendar) -> DateFormatter {
        let formatter = DateFormatter()
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }

    enum WeightReadError: LocalizedError {
        case invalidAnchor, invalidDay, incompleteDay, invalidWeight

        var errorDescription: String? {
            switch self {
            case .invalidAnchor: "The saved Apple Health checkpoint could not be read."
            case .invalidDay: "Choose a valid reporting date at or before today."
            case .incompleteDay: "Apple Health access covers only part of the selected date or starts later."
            case .invalidWeight: "The latest Apple Health weight is outside the supported range."
            }
        }
    }

    private static func trackedWeightsByDay(
        from store: HKHealthStore, window: DateInterval, calendar: Calendar
    ) async throws -> [String: TrackedWeight] {
        let predicate = HKQuery.predicateForSamples(withStart: window.start, end: window.end, options: .strictStartDate)
        let query = HKSampleQueryDescriptor(
            predicates: [.quantitySample(type: weightMetric.type, predicate: predicate)], sortDescriptors: []
        )
        let samples = try await query.result(for: store)
        let formatter = dateFormatter(calendar: calendar)
        var latest: [String: HKQuantitySample] = [:]
        for sample in samples where sample.startDate >= window.start && sample.startDate < window.end {
            let day = formatter.string(from: sample.startDate)
            if let previous = latest[day],
               (sample.startDate, sample.endDate, sample.uuid.uuidString) <=
                   (previous.startDate, previous.endDate, previous.uuid.uuidString) { continue }
            latest[day] = sample
        }
        return latest.mapValues { sample in
            let kilograms = sample.quantity.doubleValue(for: weightMetric.unit)
            return TrackedWeight(id: sample.uuid, kilograms: validWeight(kilograms) ? (kilograms * 100).rounded() / 100 : kilograms)
        }
    }

    private static func validWeight(_ kilograms: Double) -> Bool {
        kilograms.isFinite && (0...1_000).contains(kilograms)
    }

    private static func bloodPressureTotals(
        from store: HKHealthStore, window: DateInterval, days: [ReportingDay], calendar: Calendar
    ) async throws -> [String: BloodPressurePair] {
        let predicate = HKQuery.predicateForSamples(withStart: window.start, end: window.end,
                                                    options: [.strictStartDate, .strictEndDate])
        let query = HKSampleQueryDescriptor<HKCorrelation>(
            predicates: [.correlation(type: bloodPressureType, predicate: predicate)], sortDescriptors: []
        )
        let readings = try await query.result(for: store).compactMap { correlation in
            bloodPressureReading(id: correlation.uuid, start: correlation.startDate, end: correlation.endDate,
                                 objects: correlation.objects)
        }
        return summarizeBloodPressures(readings, days: days, through: window.end, calendar: calendar)
    }

    static func bloodPressureReading(id: UUID, start: Date, end: Date, objects: Set<HKSample>) -> BloodPressureReading? {
        let unit = HKUnit.millimeterOfMercury()
        func component(_ type: HKQuantityType) -> BloodPressureReading.Component? {
            guard let sample = objects.first(where: { $0.sampleType == type }) as? HKQuantitySample,
                  sample.quantity.is(compatibleWith: unit) else { return nil }
            return .init(start: sample.startDate, end: sample.endDate,
                         millimetersOfMercury: sample.quantity.doubleValue(for: unit))
        }
        guard objects.count == 2, let systolic = component(systolicType), let diastolic = component(diastolicType) else {
            return nil
        }
        return .init(id: id, start: start, end: end, systolic: systolic, diastolic: diastolic)
    }

    static func summarizeBloodPressures(
        _ readings: [BloodPressureReading], days: [ReportingDay], through end: Date, calendar: Calendar
    ) -> [String: BloodPressurePair] {
        let daysByStart = Dictionary(uniqueKeysWithValues: days.map { ($0.civil.start, $0) })
        var latest: [String: (reading: BloodPressureReading, pair: BloodPressurePair)] = [:]
        for reading in readings {
            guard let day = daysByStart[calendar.startOfDay(for: reading.start)] else { continue }
            let limit = min(day.civil.end, end)
            guard reading.start <= reading.end, reading.end < limit else { continue }
            // HealthKit already links the members. Their own timestamps must fit the reporting window.
            func value(_ component: BloodPressureReading.Component) -> Double? {
                let raw = component.millimetersOfMercury
                guard component.start >= day.civil.start, component.start <= component.end, component.end < limit,
                      raw.isFinite, raw > 0, raw <= 1_000 else { return nil }
                let rounded = (raw * 100).rounded() / 100
                return rounded > 0 ? rounded : nil
            }
            guard let systolic = value(reading.systolic), let diastolic = value(reading.diastolic) else { continue }
            if let prior = latest[day.key]?.reading,
               (reading.end, reading.start, reading.id.uuidString) <= (prior.end, prior.start, prior.id.uuidString) {
                continue
            }
            latest[day.key] = (reading, BloodPressurePair(systolic: systolic, diastolic: diastolic))
        }
        return latest.mapValues(\.pair)
    }

    private static func quantityTotals(
        from store: HKHealthStore,
        metric: QuantityMetric,
        days: [ReportingDay],
        intervals: DateComponents,
        window: DateInterval
    ) async throws -> [String: Double] {
        let type = metric.type
        let predicate = HKQuery.predicateForSamples(withStart: window.start, end: window.end, options: [])
        let query = HKStatisticsCollectionQueryDescriptor(
            predicate: .quantitySample(type: type, predicate: predicate),
            options: metric.rule.options, anchorDate: window.start, intervalComponents: intervals
        )
        let collection = try await query.result(for: store)
        var result: [String: Double] = [:]
        for day in days {
            guard let statistics = collection.statistics(for: day.civil.start.addingTimeInterval(1)) else { continue }
            let quantity: HKQuantity?
            if statistics.startDate == day.civil.start, statistics.endDate == day.civil.end {
                quantity = metric.rule.quantity(from: statistics)
            } else {
                // Use the reporting calendar if HealthKit buckets have different day boundaries.
                let dayPredicate = HKQuery.predicateForSamples(
                    withStart: day.civil.start, end: min(day.civil.end, window.end), options: .strictStartDate
                )
                let dailyQuery = HKStatisticsQueryDescriptor(
                    predicate: .quantitySample(type: type, predicate: dayPredicate), options: metric.rule.options
                )
                do {
                    let stats = try await dailyQuery.result(for: store)
                    quantity = stats.flatMap { metric.rule.quantity(from: $0) }
                } catch let error as HKError where error.code == .errorNoData {
                    continue
                }
            }
            result[day.key] = quantity.flatMap(metric.measurement)
        }
        return result
    }

    private static func categorySamples(
        from store: HKHealthStore, type: HKCategoryType, window: DateInterval
    ) async throws -> [HKCategorySample] {
        let predicate = HKQuery.predicateForSamples(withStart: window.start, end: window.end, options: [])
        let query = HKSampleQueryDescriptor(
            predicates: [.categorySample(type: type, predicate: predicate)],
            sortDescriptors: [SortDescriptor(\HKCategorySample.startDate)]
        )
        return try await query.result(for: store)
    }

    private static func mergedCategoryIntervals(
        from samples: [HKCategorySample], in window: DateInterval, values: Set<Int>? = nil
    ) -> [DateInterval] {
        var intervals: [DateInterval] = []
        for sample in samples where values?.contains(sample.value) != false {
            let startDate = max(window.start, sample.startDate)
            let endDate = min(window.end, sample.endDate)
            guard endDate > startDate else { continue }
            if let previous = intervals.last, previous.end >= startDate {
                intervals[intervals.count - 1] = DateInterval(start: previous.start, end: max(previous.end, endDate))
            } else {
                intervals.append(DateInterval(start: startDate, end: endDate))
            }
        }
        return intervals
    }

    private static func sleepSamples(
        from store: HKHealthStore, window: DateInterval, includeSleepStages: Bool
    ) async throws -> SleepSamples {
        let samples = try await categorySamples(from: store, type: sleepType, window: window)
        let asleep = mergedCategoryIntervals(from: samples, in: window, values: asleepValues)
        let staged: [SleepReading] = includeSleepStages ? samples.compactMap { sample in
            let start = max(window.start, sample.startDate)
            let end = min(window.end, sample.endDate)
            guard let stage = SleepStage(categoryValue: sample.value), start < end else { return nil }
            let revision = sample.sourceRevision
            let device = sample.device?.localIdentifier ?? revision.productType ?? ""
            let source = revision.source.bundleIdentifier + "\n" + device
            return SleepReading(stage: stage, interval: DateInterval(start: start, end: end), source: source)
        } : []
        return SleepSamples(asleep: asleep, staged: staged)
    }

    static func sleepStages(in day: DateInterval, from readings: [SleepReading]) -> [String: Double]? {
        let clipped = readings.filter { $0.interval.start < day.end && $0.interval.end > day.start }
        let sources = Dictionary(grouping: clipped, by: \.source)
        var preferredSeconds: [SleepStage: TimeInterval] = [:]
        var bestAsleep = 0.0
        for source in sources.keys.sorted() {
            let seconds = unambiguousSleepSeconds(in: day, from: sources[source, default: []])
            let explicitAsleep = SleepStage.allCases.filter { $0 != .awake }.reduce(0.0) { total, stage in
                total + seconds[stage, default: 0]
            }
            guard explicitAsleep > bestAsleep else { continue }
            preferredSeconds = seconds
            bestAsleep = explicitAsleep
        }
        guard bestAsleep > 0 else { return nil }

        // Distribute whole minutes so the output adds up to the rounded duration of the classified intervals.
        let minutes = SleepStage.allCases.map { preferredSeconds[$0, default: 0] / 60 }
        let total = minutes.reduce(0, +).rounded()
        guard total <= 1500 else { return nil }
        var rounded = minutes.map { $0.rounded(.down) }
        let remainder = Int(total - rounded.reduce(0, +))
        let byRemainder = minutes.indices.sorted { left, right in
            let leftRemainder = minutes[left] - rounded[left]
            let rightRemainder = minutes[right] - rounded[right]
            return leftRemainder == rightRemainder ? left < right : leftRemainder > rightRemainder
        }
        for index in byRemainder.prefix(remainder) { rounded[index] += 1 }
        return Dictionary(uniqueKeysWithValues: zip(SleepStage.allCases.map(\.metric), rounded))
    }

    private static func unambiguousSleepSeconds(
        in day: DateInterval, from readings: [SleepReading]
    ) -> [SleepStage: TimeInterval] {
        var changes: [Date: [SleepStage: Int]] = [:]
        for reading in readings {
            let start = max(day.start, reading.interval.start)
            let end = min(day.end, reading.interval.end)
            guard start < end else { continue }
            changes[start, default: [:]][reading.stage, default: 0] += 1
            changes[end, default: [:]][reading.stage, default: 0] -= 1
        }

        var active: [SleepStage: Int] = [:]
        var seconds: [SleepStage: TimeInterval] = [:]
        var previous: Date?
        for boundary in changes.keys.sorted() {
            let covering = active.keys.filter { active[$0, default: 0] > 0 }
            // Same-stage duplicates contribute once. Contradictions and gaps remain unclassified.
            if let previous, covering.count == 1, let stage = covering.first {
                seconds[stage, default: 0] += boundary.timeIntervalSince(previous)
            }
            for (stage, delta) in changes[boundary, default: [:]] { active[stage, default: 0] += delta }
            previous = boundary
        }
        return seconds
    }

    private static func workoutTotals(from store: HKHealthStore, window: DateInterval, calendar: Calendar) async throws -> [String: [String: Double]] {
        let predicate = HKQuery.predicateForSamples(withStart: window.start, end: window.end, options: [])
        let query = HKSampleQueryDescriptor(predicates: [.workout(predicate)], sortDescriptors: [])
        let workouts = try await query.result(for: store)
        return summarizeWorkouts(workouts.compactMap { workout in
            guard workout.startDate <= workout.endDate else { return nil }
            return WorkoutReading(
                interval: DateInterval(start: workout.startDate, end: workout.endDate),
                activeSeconds: workout.duration,
                transitions: (workout.workoutEvents ?? []).compactMap(WorkoutTransition.init),
                identity: WorkoutIdentity(metadata: workout.metadata, activity: workout.workoutActivityType)
            )
        }, window: window, calendar: calendar)
    }

    static func summarizeWorkouts(
        _ workouts: [WorkoutReading], window: DateInterval, calendar: Calendar
    ) -> [String: [String: Double]] {
        guard window.start < window.end else { return [:] }
        let formatter = dateFormatter(calendar: calendar)
        var days: [String: (seconds: TimeInterval, count: Int)] = [:]
        let usable = workouts.filter { $0.activeSeconds.isFinite && $0.activeSeconds >= 0 }
        for workout in reconciledWorkoutCopies(usable) {
            let interval = workout.interval
            if interval.start >= window.start && interval.start < window.end {
                days[formatter.string(from: interval.start), default: (0, 0)].count += 1
            }
            let start = max(window.start, interval.start)
            let end = min(window.end, interval.end)
            guard start < end, workout.activeSeconds > 0 else { continue }
            let active = workoutIntervals(workout)
            let representedSeconds = active.reduce(0) { $0 + $1.duration }
            // HealthKit can store a supplied duration without any pause events. In that case
            // distribute the provider's recorded total in proportion to elapsed time.
            let reliableTimeline = matchesWorkoutDuration(representedSeconds, workout.activeSeconds)
            let intervals = reliableTimeline ? active : [interval]
            let scale = workout.activeSeconds / (reliableTimeline ? representedSeconds : interval.duration)
            var day = calendar.startOfDay(for: start)
            while day < end, let next = calendar.dateInterval(of: .day, for: day)?.end, next > day {
                let first = max(day, start)
                let last = min(next, end)
                let seconds = intervals.reduce(0.0) { total, active in
                    total + max(0, min(last, active.end).timeIntervalSince(max(first, active.start)))
                } * scale
                if seconds > 0 { days[formatter.string(from: day), default: (0, 0)].seconds += seconds }
                day = next
            }
        }
        return days.mapValues { value in
            var totals = ["workoutMinutes": (value.seconds / 60 * 100).rounded() / 100]
            if value.count > 0 { totals["workoutCount"] = Double(value.count) }
            return totals
        }
    }

    private static func reconciledWorkoutCopies(_ workouts: [WorkoutReading]) -> [WorkoutReading] {
        var groups: [WorkoutCopyKey: [WorkoutReading]] = [:]
        for workout in workouts {
            if let key = WorkoutCopyKey(workout) { groups[key, default: []].append(workout) }
        }
        return workouts.flatMap { first -> [WorkoutReading] in
            guard let key = WorkoutCopyKey(first) else { return [first] }
            guard let copies = groups.removeValue(forKey: key) else { return [] }
            guard copies.count > 1 else { return copies }

            // Pick an agreeing pause timeline when a mirror supplies only the duration.
            var timed: (workout: WorkoutReading, intervals: [DateInterval])?
            for copy in copies where !copy.transitions.isEmpty {
                let intervals = workoutIntervals(copy)
                let seconds = intervals.reduce(0.0) { $0 + $1.duration }
                guard matchesWorkoutDuration(seconds, copy.activeSeconds) else { continue }
                if let timed {
                    // Conflicting recorded timelines may represent distinct workouts.
                    guard timed.intervals == intervals else { return copies }
                } else {
                    timed = (copy, intervals)
                }
            }
            return [timed?.workout ?? first]
        }
    }

    private static func matchesWorkoutDuration(_ timeline: TimeInterval, _ reported: TimeInterval) -> Bool {
        timeline > 0 && abs(timeline - reported) <= 1
    }

    private static func workoutIntervals(_ workout: WorkoutReading) -> [DateInterval] {
        let interval = workout.interval
        var active: [DateInterval] = []
        var start: Date? = interval.start
        for event in workout.transitions.sorted(by: { $0.date < $1.date })
            where event.date >= interval.start && event.date < interval.end {
            if event.paused, let beginning = start {
                active.append(DateInterval(start: beginning, end: event.date))
                start = nil
            } else if !event.paused && start == nil {
                start = event.date
            }
        }
        if let start { active.append(DateInterval(start: start, end: interval.end)) }
        return active
    }

    private static func minutes(in day: DateInterval, from intervals: [DateInterval]) -> Int? {
        let seconds = intervals.reduce(0.0) { total, interval in
            let overlap = min(day.end, interval.end).timeIntervalSince(max(day.start, interval.start))
            return total + max(0, overlap)
        }
        guard seconds > 0 else { return nil }
        return min(1440, Int((seconds / 60).rounded()))
    }

    static func optionalQuery<T>(_ readPolicy: ReadPolicy, _ query: () async throws -> T) async throws -> T? {
        do {
            try Task.checkCancellation()
            let value = try await query()
            try Task.checkCancellation()
            return value
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as HKError where error.code == .errorNoData {
            try Task.checkCancellation()
            return nil
        } catch let error as HKError where error.code == .errorDatabaseInaccessible {
            throw error
        } catch {
            try Task.checkCancellation()
            if readPolicy == .history { throw error }
            // Recent sync can still send the categories that are currently readable.
            return nil
        }
    }

    private static func mapQueries<Input, Output: Sendable>(
        _ items: [Input], transform: @escaping (Input) async throws -> Output
    ) async throws -> [Output] {
        try await withThrowingTaskGroup(of: (Int, Output).self) { group in
            var next = 0
            var results = [Int: Output]()
            func submit() {
                guard next < items.count else { return }
                let index = next
                next += 1
                group.addTask { (index, try await transform(items[index])) }
            }
            for _ in 0..<min(maxParallelQueries, items.count) { submit() }
            while let (index, value) = try await group.next() {
                results.updateValue(value, forKey: index)
                submit()
            }
            return (0..<items.count).compactMap { results[$0] }
        }
    }
}
