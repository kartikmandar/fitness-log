import Foundation
import HealthKit
import SwiftUI
import UIKit

@MainActor
final class HealthSyncController: ObservableObject {
    static let shared = HealthSyncController()
    static let healthAccessManagementInstructions =
        "To change existing choices, open Health → profile picture → Privacy → Apps → Fitness Log."

    @Published private(set) var connection: PairingConfiguration?
    @Published private(set) var hasRequestedAccess = false
    @Published private(set) var healthAccessRequest = HealthAccessRequest.idle
    @Published private(set) var automaticEnabled = false
    @Published private(set) var shareSleepStages = false
    @Published private(set) var changingSettings = false
    @Published private(set) var isSyncing = false
    @Published private(set) var isBackfilling = false
    @Published private(set) var backfillProgress: Double?
    @Published private(set) var status = "Add your Fitness Log server to start."
    @Published private(set) var lastSync: Date?
    @Published private(set) var backgroundWarning: String?
    @Published private(set) var weightReview: WeightReview?
    @Published private(set) var pendingWeightCorrection: HealthOutbox.Batch?
    @Published private(set) var timeZoneReview: HealthTimeZoneReview?
    @Published private(set) var timeZoneRecoveryHistory: HealthOutbox.TimeZoneRecoveryHistory?

    private let store = HKHealthStore()
    private let defaults = UserDefaults.standard
    private let pairing = PairingStore()
    private let accessKey = "healthAccessRequested"
    private let enabledKey = "automaticHealthSyncEnabled"
    private let backgroundStopPendingKey = "healthBackgroundStopPending"
    private let backgroundStopWarning = "Fitness Log will ask iOS to stop background notifications again when you open the app or unlock this iPhone."
    private let sleepStagesKey = "healthSleepStagesSharingEnabled"
    private let lastSyncKey = "lastSuccessfulHealthSync"
    private let backfillCursorKey = HealthHistoryAccess.legacyCursorKey
    private let historyAccess = HealthHistoryAccess(defaults: .standard)
    private let deviceKeyPause = HealthDeviceKeyPause(defaults: .standard)
    private let automaticDeviceKeyPauseStatus = "Automatic Health sync is paused. Enter the current device key under Server connection, then sync again."
    private var observers: [HKObserverQuery] = []
    private let backgroundRegistration = HealthBackgroundRegistration<HKSampleType>()
    private let refresh = HealthRefreshCoordinator()
    private var needsSequenceRecovery = false

    private lazy var session: URLSession = {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 10
        configuration.timeoutIntervalForResource = 15
        configuration.httpShouldSetCookies = false
        configuration.urlCredentialStorage = nil
        return URLSession(configuration: configuration, delegate: NoRedirect(), delegateQueue: nil)
    }()

    private init() {
        connection = pairing.load()
        restoreReportingTimeZoneIfAvailable()
        hasRequestedAccess = defaults.bool(forKey: accessKey)
        automaticEnabled = connection != nil && defaults.bool(forKey: enabledKey)
        shareSleepStages = connection != nil && defaults.bool(forKey: sleepStagesKey)
        if connection != nil { lastSync = defaults.object(forKey: lastSyncKey) as? Date }
        if automaticEnabled {
            if let connection, automaticDeviceKeyPaused(for: connection) {
                status = automaticDeviceKeyPauseStatus
            } else {
                status = "Waiting for the next update."
            }
        } else if connection != nil {
            status = hasRequestedAccess ? "Automatic sync is off." : "Choose which Apple Health data to share."
        }
        if !automaticEnabled, defaults.bool(forKey: backgroundStopPendingKey) {
            backgroundWarning = backgroundStopWarning
        }
    }

    var canEditConnection: Bool { !changingSettings && !isSyncing && !isBackfilling && !refresh.isBusy }

    var hasDevicePairing: Bool {
        guard let connection, let token = try? pairing.bearerToken(for: connection) else { return false }
        return HealthOutbox.deviceID(in: token) != nil
    }

    func setShareSleepStages(_ enabled: Bool) {
        guard canEditConnection, !enabled || (hasRequestedAccess && hasDevicePairing) else { return }
        guard shareSleepStages != enabled else { return }
        if enabled, let connection {
            do {
                try restartVersionedHistory(for: connection)
            } catch {
                showSyncError(error)
                return
            }
        }
        updateSleepStageSharing(enabled)
    }

    private func updateSleepStageSharing(_ enabled: Bool) {
        guard shareSleepStages != enabled else { return }
        shareSleepStages = enabled
        defaults.set(enabled, forKey: sleepStagesKey)
        // Restart the optional history pass so earlier duration-only batches can gain stage detail.
        if enabled { defaults.removeObject(forKey: backfillCursorKey) }
    }

    func saveConnection(origin: String, timeZoneIdentifier: String, token: String?) async throws {
        guard canEditConnection else { throw SyncError.busy }
        restoreReportingTimeZoneIfAvailable()
        let candidate = try PairingConfiguration(origin: origin, timeZoneIdentifier: timeZoneIdentifier)
        let previous = connection
        var replacingInvalidKey = false
        let previousDevice: String?
        if let previous, previous.origin == candidate.origin {
            do {
                previousDevice = try pairing.bearerToken(for: previous).flatMap(HealthOutbox.deviceID(in:))
            } catch PairingConfigurationError.invalidToken where token != nil {
                previousDevice = nil
                replacingInvalidKey = true
            }
        } else {
            previousDevice = nil
        }
        let nextDevice = if let token { HealthOutbox.deviceID(in: token) } else { previousDevice }
        let changedDevice = replacingInvalidKey || previousDevice != nextDevice
        if let nextDevice, previous != candidate || changedDevice {
            let outbox = HealthOutbox(origin: candidate.origin, deviceID: nextDevice)
            try outbox.validatePendingReportingTimeZone(candidate.timeZoneIdentifier)
            if let previous, previous.origin == candidate.origin, previousDevice == nextDevice {
                // A timezone change takes effect when the new pairing is saved. Keep the current run if saving fails.
                let cursor = defaults.object(forKey: backfillCursorKey) as? Date
                try outbox.beginHistory(timeZone: previous.timeZoneIdentifier, migrating: cursor)
            } else {
                try outbox.beginHistory(timeZone: candidate.timeZoneIdentifier, restarting: true)
            }
        }
        let saved = try pairing.save(origin: origin, timeZoneIdentifier: timeZoneIdentifier, token: token)
        healthAccessRequest = .idle
        changingSettings = true
        defer { changingSettings = false }
        await activateConnection(saved, changedDevice: changedDevice)
    }

    func enrollConnection(origin: URL, code: String) async throws {
        guard canEditConnection else { throw SyncError.busy }
        let previous = connection
        let previousToken = try previous.flatMap { try pairing.bearerToken(for: $0) }
        let previousDevice = previousToken.flatMap(HealthOutbox.deviceID(in:))
        if let previous, let previousDevice,
           try HealthOutbox(origin: previous.origin, deviceID: previousDevice).pending() != nil {
            throw SyncError.enrollmentBatchWaiting
        }
        healthAccessRequest = .idle
        changingSettings = true
        defer { changingSettings = false }
        let enrolled = try await HealthEnrollment.pair(origin: origin, code: code, session: session)
        try Task.checkCancellation()
        let saved: PairingConfiguration
        // The new device has no queue. Keep enrollment independent of the fully protected outbox.
        let legacyCursor = defaults.object(forKey: backfillCursorKey) as? Date
        defaults.removeObject(forKey: backfillCursorKey)
        do {
            saved = try pairing.save(origin: enrolled.configuration.origin.absoluteString,
                                     timeZoneIdentifier: enrolled.configuration.timeZoneIdentifier, token: enrolled.token)
        } catch {
            if let legacyCursor { defaults.set(legacyCursor, forKey: backfillCursorKey) }
            throw HealthEnrollmentError.keyNotSaved
        }
        await activateConnection(saved, changedDevice: previousDevice != enrolled.deviceID)
    }

    private func activateConnection(_ saved: PairingConfiguration, changedDevice: Bool) async {
        let changedConnection = connection != saved
        connection = saved
        timeZoneReview = nil
        timeZoneRecoveryHistory = nil
        restoreReportingTimeZoneIfAvailable()
        needsSequenceRecovery = false
        if deviceKeyPause.needsCheck, let token = try? pairing.bearerToken(for: saved),
           !deviceKeyPause.blocksAutomatic(origin: saved.origin, token: token) {
            deviceKeyPause.clear()
        }
        if changedConnection || changedDevice {
            updateSleepStageSharing(false)
            clearSyncProgress()
            if automaticEnabled { await disableAutomatic() }
        }
        if automaticDeviceKeyPaused(for: saved) {
            status = automaticEnabled ? automaticDeviceKeyPauseStatus : HealthDeviceKeyRejected.message
        } else {
            status = "Server saved. Use Sync recent days now to check your connection after granting Health access."
        }
    }

    func disconnect() async throws {
        guard canEditConnection else { throw SyncError.busy }
        try pairing.remove()
        healthAccessRequest = .idle
        changingSettings = true
        defer { changingSettings = false }
        connection = nil
        timeZoneReview = nil
        timeZoneRecoveryHistory = nil
        needsSequenceRecovery = false
        deviceKeyPause.clear()
        updateSleepStageSharing(false)
        clearSyncProgress()
        if automaticEnabled { await disableAutomatic() }
        status = "Server disconnected. You can connect another server in Settings."
    }

    private func clearSyncProgress() {
        defaults.removeObject(forKey: backfillCursorKey)
        historyAccess.clearRestart()
        defaults.removeObject(forKey: lastSyncKey)
        backfillProgress = nil
        lastSync = nil
        clearWeightPreview()
    }

    private func restartVersionedHistory(for connection: PairingConfiguration) throws {
        guard let token = try pairing.bearerToken(for: connection), let deviceID = HealthOutbox.deviceID(in: token) else { return }
        try HealthOutbox(origin: connection.origin, deviceID: deviceID)
            .beginHistory(timeZone: connection.timeZoneIdentifier, restarting: true)
    }

    func clearWeightPreview() {
        weightReview = nil
        pendingWeightCorrection = nil
    }

    var weightCorrectionDetails: [String] {
        if let review = weightReview {
            return review.changes.map { change in
                if let replacement = change.replacement {
                    return "\(change.day) · Replace with \(replacement.kilograms.formatted(.number.precision(.fractionLength(0...2)))) kg"
                }
                return "\(change.day) · Remove this device’s synced weight if you verify there’s no replacement"
            }
        }
        guard let batch = pendingWeightCorrection, let weight = batch.weight,
              let root = (try? JSONSerialization.jsonObject(with: batch.body)) as? [String: Any],
              let days = root["days"] as? [String: [String: Any]] else { return [] }
        return weight.updatedDays.map { day in
            if weight.removedDays.contains(day) { return "\(day) · Remove this device’s synced weight" }
            if let health = days[day]?["health"] as? [String: Any], let kg = health["weightKg"] as? Double {
                return "\(day) · Replace with \(kg.formatted(.number.precision(.fractionLength(0...2)))) kg"
            }
            return day
        }
    }

    func checkWeightCorrections() async {
        restoreReportingTimeZoneIfAvailable()
        guard let connection, hasRequestedAccess, canEditConnection else { return }
        changingSettings = true
        defer { changingSettings = false }
        clearWeightPreview()
        status = "Checking Apple Health weight changes…"
        do {
            try requireWeightReviewForeground()
            let destination = try destination(for: connection)
            guard let outbox = destination.outbox else { throw SyncError.weightDeviceKey }
            if let pending = try outbox.pending() {
                guard pending.isWeightCorrection else { throw HealthOutboxError.pendingBatch }
                guard pending.weight?.timeZone == connection.timeZoneIdentifier else { throw SyncError.weightCorrectionWaiting }
                pendingWeightCorrection = pending
                status = "Review the saved correction, then retry the same approved upload."
                return
            }
            _ = try await healthCapabilities(for: destination)
            try requireWeightReviewForeground()
            guard var checkpoint = try outbox.weightCheckpoint(timeZone: connection.timeZoneIdentifier) else {
                let page = try await HealthTotals.weightEvidence(from: store, after: nil, timeZone: connection.timeZone)
                try requireWeightReviewForeground()
                try outbox.startWeightTracking(timeZone: connection.timeZoneIdentifier, anchor: page.anchor)
                timeZoneRecoveryHistory = try outbox.resolveTimeZoneRecoveryHistory(
                    timeZone: connection.timeZoneIdentifier, fullHistory: false)
                status = "Weight tracking started. Future confirmed weight uploads can be checked for corrections."
                return
            }
            for _ in 0..<4 {
                try requireWeightReviewForeground()
                let page = try await HealthTotals.weightEvidence(from: store, after: checkpoint.tracking.anchor,
                                                                  timeZone: connection.timeZone)
                let evidence = try await checkpoint.evaluate(page, requireForeground: requireWeightReviewForeground) { day in
                    try await HealthTotals.latestTrackedWeight(from: store, on: day, timeZone: connection.timeZone)
                }
                if let review = evidence.review {
                    weightReview = review
                    status = "Review the dated changes before uploading them to your server."
                    return
                }
                try requireWeightReviewForeground()
                if evidence.canAdvance {
                    checkpoint = try outbox.advanceWeightTracking(checkpoint, anchor: evidence.anchor,
                                                                  deferredAdditions: evidence.deferredAdditions)
                }
                if !page.hasMore || !evidence.canAdvance {
                    status = evidence.waitsForDayEnd
                        ? "Apple Health reported a new weight for the current reporting day. Check again after that day ends."
                        : "Apple Health reported no verified changes for tracked weights. Saved weights are kept."
                    return
                }
            }
            status = "Check again to review more Apple Health changes. Saved weights are kept."
        } catch {
            showWeightReviewError(error)
        }
    }

    func uploadWeightCorrection(confirmedRemovals: Bool = false) async {
        restoreReportingTimeZoneIfAvailable()
        guard let connection, hasRequestedAccess, canEditConnection,
              weightReview != nil || pendingWeightCorrection != nil else { return }
        changingSettings = true
        defer { changingSettings = false }
        status = "Checking the approved weight correction…"
        do {
            try requireWeightReviewForeground()
            let destination = try destination(for: connection)
            guard let outbox = destination.outbox else { throw SyncError.weightDeviceKey }
            let approval: HealthOutbox.WeightCorrectionApproval
            if let pendingWeightCorrection {
                approval = .retry(pendingWeightCorrection)
            } else if let weightReview {
                _ = try await healthCapabilities(for: destination)
                approval = .review(weightReview, confirmedRemovals: confirmedRemovals)
            } else { return }
            let batch = try await outbox.weightCorrectionForUpload(approval,
                timeZoneIdentifier: connection.timeZoneIdentifier, requireForeground: requireWeightReviewForeground) { day in
                    try await HealthTotals.latestTrackedWeight(from: self.store, on: day, timeZone: connection.timeZone)
                }
            weightReview = nil
            pendingWeightCorrection = batch
            try requireWeightReviewForeground()
            status = "Sending the approved weight correction…"
            try await send(batch, from: outbox, to: destination)
            clearWeightPreview()
            recordSuccessfulSync()
            status = "Weight correction synced."
        } catch {
            showWeightReviewError(error)
        }
    }

    private func requireWeightReviewForeground() throws {
        try Task.checkCancellation()
        guard UIApplication.shared.applicationState == .active, UIApplication.shared.isProtectedDataAvailable else {
            throw SyncError.weightReviewRequiresUnlock
        }
    }

    private func showWeightReviewError(_ error: Error) {
        if let queueError = error as? HealthOutboxError, case .staleWeightReview = queueError { clearWeightPreview() }
        if (error as? HKError)?.code == .errorDatabaseInaccessible {
            showSyncError(SyncError.weightReviewRequiresUnlock)
        } else if error is SyncError || error is HealthOutboxError || error is HealthDeviceKeyRejected ||
                    error is HealthCapabilities.LookupError || error is HealthTimeZoneRejection {
            showSyncError(error)
        } else if !Task.isCancelled {
            status = "Apple Health could not verify these weight changes. If you limit history access, check it in Apple Health. Saved weights are kept."
        }
    }

    func requestHealthAccess() {
        restoreReportingTimeZoneIfAvailable()
        guard let connection, canEditConnection else { return }
        guard HKHealthStore.isHealthDataAvailable() else {
            status = "Apple Health is unavailable on this device."
            return
        }
        guard canRequestHealthAccessInForeground() else { return }
        let scope: HealthHistoryAccess.Scope
        do {
            let deviceID = try pairing.bearerToken(for: connection).flatMap(HealthOutbox.deviceID(in:))
            scope = HealthHistoryAccess.Scope(origin: connection.origin, timeZone: connection.timeZoneIdentifier, deviceID: deviceID)
        } catch {
            showSyncError(error)
            return
        }
        guard let attempt = healthAccessRequest.begin() else { return }
        changingSettings = true
        status = "Waiting for Apple Health permissions."
        store.getRequestStatusForAuthorization(toShare: [], read: Set(HealthTotals.sampleTypes)) { [weak self] requestStatus, error in
            let lookupFailed = error != nil
            Task { @MainActor in
                self?.continueHealthAccessRequest(attempt, scope: scope, requestStatus: requestStatus, lookupFailed: lookupFailed)
            }
        }
    }

    private func canRequestHealthAccessInForeground() -> Bool {
        guard UIApplication.shared.applicationState == .active, UIApplication.shared.isProtectedDataAvailable else {
            status = "Unlock your iPhone and open Fitness Log directly to request Apple Health access."
            return false
        }
        return true
    }

    private func continueHealthAccessRequest(_ attempt: UUID, scope: HealthHistoryAccess.Scope,
                                             requestStatus: HKAuthorizationRequestStatus, lookupFailed: Bool) {
        guard let nextStep = healthAccessRequest.nextStep(for: attempt, status: requestStatus, lookupFailed: lookupFailed) else { return }
        guard canRequestHealthAccessInForeground() else {
            healthAccessRequest = .idle
            changingSettings = false
            return
        }
        if nextStep == .manageExistingChoices {
            // HealthKit already has the person's choices. It does not disclose which reads they allowed.
            completeHealthAccessRequest(.success(true), attempt: attempt, scope: scope,
                                        successStatus: Self.healthAccessManagementInstructions)
            return
        }
        store.requestAuthorization(toShare: nil, read: Set(HealthTotals.sampleTypes)) { [weak self] success, error in
            let result = error.map { Result<Bool, Error>.failure($0) } ?? .success(success)
            Task { @MainActor in self?.completeHealthAccessRequest(result, attempt: attempt, scope: scope) }
        }
    }

    private func completeHealthAccessRequest(_ result: Result<Bool, Error>, attempt: UUID, scope: HealthHistoryAccess.Scope,
                                             successStatus: String = "Apple Health access request finished. Choose automatic sync or sync now.") {
        guard let completion = healthAccessRequest.finish(attempt, result: result, whenCompleted: { [historyAccess] in
            historyAccess.requestRestart(for: scope)
        }) else { return }
        switch (completion, result) {
        case (.waiting, _): changingSettings = false
        case (.afterTimeout, .success(true)): break
        case (.afterTimeout, _): return
        }
        clearWeightPreview()
        switch result {
        case .success(true):
            hasRequestedAccess = true
            defaults.set(true, forKey: accessKey)
            if !isBackfilling && !isSyncing {
                status = successStatus
            }
            recoverBackgroundDeliveryIfEnabled()
        case .success(false):
            status = "Apple Health did not complete the access request. Open Fitness Log directly on the unlocked iPhone and try again."
        case .failure(let error):
            let detail = error as NSError
            status = "Apple Health access couldn’t be set up. \(detail.localizedDescription) (\(detail.domain) \(detail.code))"
        }
    }

    func healthAccessRequestTimedOut(_ attempt: UUID) {
        guard UIApplication.shared.applicationState == .active, healthAccessRequest.timeOut(attempt) else { return }
        changingSettings = false
        status = "Apple Health didn’t finish the access request. Try again on the unlocked iPhone or manage access in Apple Health."
    }

    func setAutomatic(_ enabled: Bool) async {
        guard connection != nil, hasRequestedAccess, !changingSettings, !isBackfilling,
              enabled != automaticEnabled else { return }
        changingSettings = true
        if enabled {
            await backgroundRegistration.waitForStop()
            defaults.removeObject(forKey: backgroundStopPendingKey)
            backgroundWarning = nil
            automaticEnabled = true
            defaults.set(true, forKey: enabledKey)
            changingSettings = false
            recoverBackgroundDeliveryIfEnabled()
            await sync(reason: .manual)
        } else {
            await disableAutomatic()
            changingSettings = false
            status = "Automatic sync is off."
        }
    }

    private func disableAutomatic() async {
        automaticEnabled = false
        defaults.set(true, forKey: backgroundStopPendingKey)
        defaults.set(false, forKey: enabledKey)
        refresh.cancel()
        for query in observers { store.stop(query) }
        observers.removeAll()
        backgroundWarning = backgroundStopWarning
        await finishBackgroundOptOutIfNeeded()
    }

    private func finishBackgroundOptOutIfNeeded() async {
        guard defaults.bool(forKey: backgroundStopPendingKey), HKHealthStore.isHealthDataAvailable(),
              UIApplication.shared.isProtectedDataAvailable else { return }
        await backgroundRegistration.stop(HealthTotals.observerTypes, disable: { type in
            await self.stopBackgroundDelivery(for: type)
        }, didFinish: { [weak self] allDisabled in
            guard let self, allDisabled else { return }
            self.defaults.removeObject(forKey: self.backgroundStopPendingKey)
            self.backgroundWarning = nil
        })
    }

    func resumeAutomaticSync(reason: HealthRefreshReason) async {
        restoreReportingTimeZoneIfAvailable()
        if !automaticEnabled {
            if !changingSettings { await finishBackgroundOptOutIfNeeded() }
            return
        }
        recoverBackgroundDeliveryIfEnabled()
        await sync(reason: reason)
    }

    private func recoverBackgroundDeliveryIfEnabled() {
        guard let connection, automaticEnabled, hasRequestedAccess, !changingSettings,
              HKHealthStore.isHealthDataAvailable(), UIApplication.shared.isProtectedDataAvailable else { return }
        startObservingIfEnabled()
        Task { [weak self] in
            guard let self, self.automaticEnabled, self.connection == connection, !self.changingSettings,
                  UIApplication.shared.isProtectedDataAvailable else { return }
            let complete = await self.backgroundRegistration.registerMissing(HealthTotals.observerTypes) { type in
                await self.registerBackgroundDelivery(for: type)
            }
            guard let complete, self.automaticEnabled, self.connection == connection else { return }
            self.backgroundWarning = complete ? nil
                : "iOS couldn’t enable all background updates. Try opening Fitness Log or unlocking your iPhone again."
        }
    }

    func startObservingIfEnabled() {
        guard connection != nil, automaticEnabled, observers.isEmpty, HKHealthStore.isHealthDataAvailable() else { return }
        for type in HealthTotals.observerTypes {
            let query = HKObserverQuery(sampleType: type, predicate: nil) { [weak self] _, complete, error in
                guard error == nil else {
                    complete()
                    return
                }
                Task { @MainActor in
                    defer { complete() }
                    await self?.sync(reason: .observer)
                }
            }
            observers.append(query)
            store.execute(query)
        }
    }

    func sync(reason: HealthRefreshReason) async {
        restoreReportingTimeZoneIfAvailable()
        guard let connection, hasRequestedAccess, !changingSettings, !isBackfilling,
              reason == .manual || (automaticEnabled && !needsSequenceRecovery) else { return }
        if reason != .manual, automaticDeviceKeyPaused(for: connection) {
            status = automaticDeviceKeyPauseStatus
            return
        }
        await refresh.request(reason: reason, lastSync: lastSync) { [weak self] attempt in
            guard let self, self.connection == connection, !self.changingSettings, !self.isBackfilling,
                  reason == .manual || (self.automaticEnabled && !self.needsSequenceRecovery) else { return }
            guard UIApplication.shared.isProtectedDataAvailable else {
                self.status = "Waiting for you to unlock this iPhone."
                return
            }
            // A scheduled follow-up can have been queued before the previous request got its rejection.
            if reason != .manual, self.automaticDeviceKeyPaused(for: connection) {
                self.status = self.automaticDeviceKeyPauseStatus
                return
            }
            await self.performSync(connection: connection, attempt: attempt)
        }.value
    }

    private func automaticDeviceKeyPaused(for connection: PairingConfiguration) -> Bool {
        guard deviceKeyPause.needsCheck, let token = try? pairing.bearerToken(for: connection) else { return false }
        return deviceKeyPause.blocksAutomatic(origin: connection.origin, token: token)
    }

    func syncFullHistory() async {
        restoreReportingTimeZoneIfAvailable()
        guard hasRequestedAccess, !changingSettings, !isBackfilling else { return }
        await refresh.waitForScheduledWork()
        guard let connection, !changingSettings, !isBackfilling, !isSyncing, !refresh.isBusy else { return }
        guard UIApplication.shared.applicationState == .active, UIApplication.shared.isProtectedDataAvailable else {
            status = "Open Fitness Log on your unlocked iPhone to sync available history."
            return
        }
        isBackfilling = true
        backfillProgress = nil
        let wasIdleTimerDisabled = UIApplication.shared.isIdleTimerDisabled
        UIApplication.shared.isIdleTimerDisabled = true
        defer {
            UIApplication.shared.isIdleTimerDisabled = wasIdleTimerDisabled
            isBackfilling = false
        }
        status = "Finding the oldest Apple Health data you allowed…"
        let calendar = HealthTotals.calendar(in: connection.timeZone)
        do {
            let destination = try destination(for: connection)
            if try await flushPending(to: destination, beforeTransport: requireHistoryForeground) {
                recordSuccessfulSync()
            }
            let capabilities = try await healthCapabilities(for: destination)
            try requireHistoryForeground()
            let scope = HealthHistoryAccess.Scope(origin: connection.origin, timeZone: connection.timeZoneIdentifier,
                                                  deviceID: HealthOutbox.deviceID(in: destination.token))
            let (run, legacyCursor) = try historyAccess.begin(for: scope, outbox: destination.outbox)
            let checkpoint = try run.flatMap { try destination.outbox?.historyCheckpoint(for: $0) }
            if checkpoint?.completed == true {
                timeZoneRecoveryHistory = try destination.outbox?.resolveTimeZoneRecoveryHistory(
                    timeZone: connection.timeZoneIdentifier, fullHistory: true)
                try destination.outbox?.beginHistory(timeZone: connection.timeZoneIdentifier, restarting: true)
                defaults.removeObject(forKey: backfillCursorKey)
                backfillProgress = 1
                status = "Available Apple Health history synced."
                return
            }
            let now = Date.now
            let earliest = try await HealthTotals.earliestSampleDate(from: store, before: now,
                includeMicronutrients: capabilities.micronutrients, includeExpandedMicronutrients: capabilities.expandedMicronutrients)
            try requireHistoryForeground()
            guard let earliest else {
                status = "No Apple Health history is available. You can review your permissions and history access in Apple Health."
                return
            }
            let firstDay = calendar.startOfDay(for: earliest)
            let overallDays = max(1, (calendar.dateComponents([.day], from: firstDay, to: now).day ?? 0) + 1)
            let cursor = run == nil ? legacyCursor : checkpoint?.nextDate
            var start = cursor.flatMap { $0 >= firstDay && $0 < now ? $0 : nil } ?? firstDay
            var sentDays = 0
            let updateProgress: (Date) -> Void = { [weak self] date in
                let completedDays = calendar.dateComponents([.day], from: firstDay, to: date).day ?? 0
                self?.backfillProgress = date >= now ? 1 : min(1, Double(completedDays) / Double(overallDays))
            }
            updateProgress(start)
            while start < now {
                let windowCapabilities = try await healthCapabilities(for: destination)
                try requireHistoryForeground()
                guard let next = calendar.date(byAdding: .day, value: 30, to: start) else { throw SyncError.unavailable }
                let end = min(calendar.startOfDay(for: next), now)
                status = "Syncing Apple Health history… Keep Fitness Log open."
                let includeWeightProvenance = try destination.outbox?.weightCheckpoint(timeZone: connection.timeZoneIdentifier) != nil
                let read = { [store, start] in
                    let totals = try await HealthTotals.fetch(from: store, start: start, end: end, timeZone: connection.timeZone,
                        includeWeightProvenance: includeWeightProvenance,
                        includeSleepStages: self.shareSleepStages && windowCapabilities.sleepStages,
                        includeMicronutrients: windowCapabilities.micronutrients,
                        includeExpandedMicronutrients: windowCapabilities.expandedMicronutrients,
                        readPolicy: .history)
                    try self.requireHistoryForeground()
                    _ = try await self.healthCapabilities(for: destination)
                    return totals
                }
                let uploaded: Int
                if let outbox = destination.outbox, let run {
                    let history = HealthOutbox.HistoryCheckpoint(run: run, nextDate: end, completed: end == now)
                    if let staged = try await outbox.enqueueHistoryWindow(
                        history, requireForeground: requireHistoryForeground, read: read
                    ) {
                        try await send(staged.batch, from: outbox, to: destination,
                                       beforeTransport: requireHistoryForeground)
                        uploaded = staged.dayCount
                    } else {
                        uploaded = 0
                    }
                } else {
                    let totals = try await read()
                    try requireHistoryForeground()
                    if totals.isEmpty {
                        uploaded = 0
                    } else {
                        uploaded = try await send(totals, to: destination,
                                                  beforeTransport: requireHistoryForeground) ? totals.count : 0
                    }
                    defaults.set(end, forKey: backfillCursorKey)
                }
                if uploaded > 0 {
                    recordSuccessfulSync()
                    sentDays += uploaded
                }
                start = end
                updateProgress(end)
            }
            try requireHistoryForeground()
            timeZoneRecoveryHistory = try destination.outbox?.resolveTimeZoneRecoveryHistory(
                timeZone: connection.timeZoneIdentifier, fullHistory: true)
            try destination.outbox?.beginHistory(timeZone: connection.timeZoneIdentifier, restarting: true)
            defaults.removeObject(forKey: backfillCursorKey)
            status = sentDays == 0 ? "No additional Apple Health totals were available." : "Available Apple Health history synced."
        } catch {
            showSyncError(error, backfill: true)
        }
    }

    private func requireHistoryForeground() throws {
        try Task.checkCancellation()
        guard UIApplication.shared.applicationState == .active, UIApplication.shared.isProtectedDataAvailable else {
            throw SyncError.historyRequiresForeground
        }
    }

    func reviewReportingTimeZone() async {
        guard canEditConnection else { return }
        restoreReportingTimeZoneIfAvailable()
        guard let connection else { return }
        timeZoneReview = nil
        changingSettings = true
        defer { changingSettings = false }
        status = "Checking the server’s reporting timezone…"
        do {
            try requireTimeZoneReviewForeground()
            let destination = try destination(for: connection)
            guard destination.outbox != nil else { throw SyncError.timeZoneDeviceKey }
            timeZoneReview = try await proposedTimeZoneReview(for: destination)
        } catch {
            showSyncError(error)
        }
    }

    func cancelReportingTimeZoneReview() {
        guard !changingSettings else { return }
        timeZoneReview = nil
    }

    func applyReportingTimeZoneReview() async {
        guard canEditConnection, let review = timeZoneReview, let connection else { return }
        changingSettings = true
        defer { changingSettings = false }
        timeZoneReview = nil
        status = "Verifying the reporting timezone change…"
        do {
            try requireTimeZoneReviewForeground()
            let destination = try destination(for: connection)
            guard destination.token == review.token, destination.connection == review.connection,
                  let outbox = destination.outbox,
                  try timeZoneSnapshot(for: destination) == review.snapshot else {
                throw HealthOutboxError.staleTimeZoneReview
            }
            let freshReview = try await proposedTimeZoneReview(for: destination)
            guard let freshReview else { return }
            guard freshReview.snapshot == review.snapshot, freshReview.newTimeZone == review.newTimeZone else {
                timeZoneReview = freshReview
                status = "The server’s response changed. Review the current timezone change before applying it."
                return
            }
            let next = try PairingConfiguration(origin: connection.origin.absoluteString,
                                                timeZoneIdentifier: review.newTimeZone)
            let context = try currentTimeZoneContext(for: connection.origin)
            guard try pairing.bearerToken(for: connection) == review.token, self.connection == connection else {
                throw HealthOutboxError.staleTimeZoneReview
            }
            try requireTimeZoneReviewForeground()
            timeZoneRecoveryHistory = try outbox.recoverReportingTimeZone(review.snapshot,
                generation: context.generation, baseTimeZone: context.baseTimeZone,
                legacyCursor: defaults.object(forKey: backfillCursorKey) as? Date,
                newTimeZone: next.timeZoneIdentifier, rejection: freshReview.rejection)
            self.connection = next
            clearWeightPreview()
            backfillProgress = nil
            historyAccess.clearRestart()
            defaults.removeObject(forKey: backfillCursorKey)
            needsSequenceRecovery = false
            status = "Reporting timezone updated to \(next.timeZoneIdentifier). Sync recent days or rebuild Apple Health history."
        } catch {
            showSyncError(error)
        }
    }

    private func proposedTimeZoneReview(for destination: SyncDestination) async throws -> HealthTimeZoneReview? {
        guard let outbox = destination.outbox else { throw SyncError.timeZoneDeviceKey }
        var snapshot = try timeZoneSnapshot(for: destination)
        if let pending = snapshot.pending {
            let declined = try await retryForTimeZoneReview(pending, from: outbox, to: destination)
            try requireTimeZoneReviewForeground()
            if let declined {
                guard try timeZoneSnapshot(for: destination) == snapshot else { throw HealthOutboxError.staleTimeZoneReview }
                return HealthTimeZoneReview(connection: destination.connection, token: destination.token,
                    snapshot: snapshot, newTimeZone: declined.timeZone, rejection: declined)
            }
            snapshot = try timeZoneSnapshot(for: destination)
        }
        let capabilities = try await healthCapabilities(for: destination, requireMatchingTimeZone: false)
        try requireTimeZoneReviewForeground()
        guard try timeZoneSnapshot(for: destination) == snapshot, snapshot.pending == nil else {
            throw HealthOutboxError.staleTimeZoneReview
        }
        guard let advertised = capabilities.reportingTimeZone else {
            status = "This server did not provide its reporting timezone."
            return nil
        }
        guard advertised != snapshot.timeZone else {
            status = "The phone and server already report in \(snapshot.timeZone)."
            return nil
        }
        return HealthTimeZoneReview(connection: destination.connection, token: destination.token,
            snapshot: snapshot, newTimeZone: advertised, rejection: nil)
    }

    private func retryForTimeZoneReview(_ batch: HealthOutbox.Batch, from outbox: HealthOutbox,
                                      to destination: SyncDestination) async throws -> HealthTimeZoneRejection? {
        do {
            try await send(batch, from: outbox, to: destination, beforeTransport: requireTimeZoneReviewForeground)
            if batch.isWeightCorrection { clearWeightPreview() }
            recordSuccessfulSync()
            return nil
        } catch let rejection as HealthTimeZoneRejection {
            return rejection
        }
    }

    private func timeZoneSnapshot(for destination: SyncDestination) throws -> HealthOutbox.TimeZoneReviewSnapshot {
        guard let outbox = destination.outbox, connection == destination.connection,
              try pairing.bearerToken(for: destination.connection) == destination.token else {
            throw HealthOutboxError.staleTimeZoneReview
        }
        let context = try currentTimeZoneContext(for: destination.connection.origin)
        let snapshot = try outbox.timeZoneReviewSnapshot(generation: context.generation, baseTimeZone: context.baseTimeZone,
            legacyCursor: defaults.object(forKey: backfillCursorKey) as? Date)
        guard snapshot.timeZone == destination.connection.timeZoneIdentifier else {
            throw HealthOutboxError.staleTimeZoneReview
        }
        return snapshot
    }

    private func currentTimeZoneContext(for origin: URL) throws -> (generation: String, baseTimeZone: String) {
        guard let base = pairing.load(), base.origin == origin, let generation = pairing.generation(for: origin) else {
            throw HealthOutboxError.staleTimeZoneReview
        }
        return (generation, base.timeZoneIdentifier)
    }

    private func requireTimeZoneReviewForeground() throws {
        try Task.checkCancellation()
        guard UIApplication.shared.applicationState == .active, UIApplication.shared.isProtectedDataAvailable else {
            throw SyncError.timeZoneReviewRequiresUnlock
        }
    }

    private func restoreReportingTimeZoneIfAvailable() {
        guard UIApplication.shared.isProtectedDataAvailable, let base = pairing.load(),
              let token = try? pairing.bearerToken(for: base), let deviceID = HealthOutbox.deviceID(in: token),
              let generation = pairing.generation(for: base.origin) else { return }
        let outbox = HealthOutbox(origin: base.origin, deviceID: deviceID)
        guard let recovered = try? outbox.effectiveReportingTimeZone(generation: generation,
                                                                   baseTimeZone: base.timeZoneIdentifier),
              let restored = try? PairingConfiguration(origin: base.origin.absoluteString,
                                                       timeZoneIdentifier: recovered.timeZone) else { return }
        if connection != restored {
            connection = restored
            clearWeightPreview()
        }
        if timeZoneRecoveryHistory != recovered.history { timeZoneRecoveryHistory = recovered.history }
    }

    private func registerBackgroundDelivery(for type: HKSampleType) async -> Bool {
        await withCheckedContinuation { continuation in
            store.enableBackgroundDelivery(for: type, frequency: .hourly) { success, _ in
                continuation.resume(returning: success)
            }
        }
    }

    private func stopBackgroundDelivery(for type: HKSampleType) async -> Bool {
        await withCheckedContinuation { continuation in
            store.disableBackgroundDelivery(for: type) { success, error in
                continuation.resume(returning: success && error == nil)
            }
        }
    }

    private func performSync(connection: PairingConfiguration, attempt: HealthRefreshAttempt) async {
        do {
            let destination = try destination(for: connection)
            guard attempt.wantsFreshRead || destination.outbox != nil else { return }
            isSyncing = true
            defer { isSyncing = false }
            let sentPending = try await flushPending(to: destination)
            if sentPending {
                recordSuccessfulSync()
                status = "Queued daily totals synced."
            }
            guard attempt.wantsFreshRead || sentPending else { return }
            let includeWeightProvenance = try destination.outbox?.weightCheckpoint(timeZone: connection.timeZoneIdentifier) != nil
            let capabilities = try await healthCapabilities(for: destination)
            try Task.checkCancellation()
            attempt.beginFreshRead()
            let totals = try await HealthTotals.fetch(from: store, timeZone: connection.timeZone,
                includeWeightProvenance: includeWeightProvenance, includeSleepStages: shareSleepStages && capabilities.sleepStages,
                includeMicronutrients: capabilities.micronutrients, includeExpandedMicronutrients: capabilities.expandedMicronutrients)
            try Task.checkCancellation()
            guard try await send(totals, to: destination) else {
                if !sentPending {
                    status = "No daily totals were available. Check Apple Health permissions and give your Watch time to sync."
                }
                return
            }
            try Task.checkCancellation()
            recordSuccessfulSync()
            status = "Daily totals synced."
        } catch {
            showSyncError(error)
        }
    }

    private func recordSuccessfulSync() {
        let timestamp = Date.now
        lastSync = timestamp
        defaults.set(timestamp, forKey: lastSyncKey)
    }

    private func showSyncError(_ error: Error, backfill: Bool = false) {
        guard !(error is CancellationError) && !Task.isCancelled else { return }
        if let rejected = error as? HealthDeviceKeyRejected {
            deviceKeyPause.record(rejected)
            status = automaticEnabled ? automaticDeviceKeyPauseStatus : rejected.localizedDescription
        } else if let healthError = error as? HKError, healthError.code == .errorDatabaseInaccessible {
            status = backfill ? "History sync paused. Unlock this iPhone and tap Sync all history to resume." : "Waiting for you to unlock this iPhone."
        } else if let syncError = error as? SyncError {
            if case .sequenceConflict = syncError { needsSequenceRecovery = true }
            status = syncError.message
        } else if let rejection = error as? HealthTimeZoneRejection {
            status = rejection.localizedDescription
        } else if let lookupError = error as? HealthCapabilities.LookupError {
            status = backfill ? "History sync paused. \(lookupError.localizedDescription)" : lookupError.localizedDescription
        } else if let queueError = error as? HealthOutboxError {
            status = queueError.localizedDescription
        } else if let pairingError = error as? PairingConfigurationError {
            status = pairingError.localizedDescription
        } else {
            status = backfill
                ? "History sync paused. Check Apple Health and your connection, then tap Sync all granted history to retry."
                : "Sync couldn’t finish. Check Apple Health access and that your server is reachable over HTTPS."
        }
    }

    private func destination(for connection: PairingConfiguration) throws -> SyncDestination {
        let token: String
        do {
            guard let saved = try pairing.bearerToken(for: connection) else { throw SyncError.authRequired }
            token = saved
        } catch {
            throw SyncError.authRequired
        }
        let outbox = HealthOutbox.deviceID(in: token).map { deviceID in
            HealthOutbox(origin: connection.origin, deviceID: deviceID)
        }
        if let outbox {
            let context = try currentTimeZoneContext(for: connection.origin)
            let effective = try outbox.effectiveReportingTimeZone(generation: context.generation,
                                                                   baseTimeZone: context.baseTimeZone)
            guard effective.timeZone == connection.timeZoneIdentifier else {
                throw HealthOutboxError.staleTimeZoneReview
            }
        }
        return SyncDestination(connection: connection, token: token, outbox: outbox)
    }

    private func flushPending(to destination: SyncDestination,
                              beforeTransport: (() throws -> Void)? = nil) async throws -> Bool {
        guard let outbox = destination.outbox,
              let batch = try outbox.pending() else { return false }
        guard !batch.isWeightCorrection else { throw SyncError.weightCorrectionWaiting }
        try await send(batch, from: outbox, to: destination, beforeTransport: beforeTransport)
        return true
    }

    private func healthCapabilities(for destination: SyncDestination,
                                    requireMatchingTimeZone: Bool = true) async throws -> HealthCapabilities {
        guard destination.outbox != nil else { return .unavailable }
        let result = try await HealthCapabilities.read(
            origin: destination.connection.origin, token: destination.token, session: session
        )
        if result.confirmsDeviceKey {
            deviceKeyPause.clearIfAccepted(origin: destination.connection.origin, token: destination.token)
        }
        if requireMatchingTimeZone, let serverTimeZone = result.capabilities.reportingTimeZone,
           serverTimeZone != destination.connection.timeZoneIdentifier {
            throw SyncError.reportingTimeZoneChanged(serverTimeZone)
        }
        return result.capabilities
    }

    private func send(_ totals: [String: DailyHealthTotal], to destination: SyncDestination,
                      beforeTransport: (() throws -> Void)? = nil) async throws -> Bool {
        guard !totals.isEmpty else { return false }
        try Task.checkCancellation()
        if let outbox = destination.outbox {
            guard let batch = try outbox.enqueue(totals, timeZoneIdentifier: destination.connection.timeZoneIdentifier) else {
                return false
            }
            try await send(batch, from: outbox, to: destination, beforeTransport: beforeTransport)
        } else {
            struct Body: Encodable { let days: [String: DailyHealthTotal] }
            let body = try JSONEncoder().encode(Body(days: totals))
            let receipt = try await upload(body, to: destination.connection.endpoint, origin: destination.connection.origin,
                                           token: destination.token,
                                           beforeTransport: beforeTransport)
            try HealthUploadReceipt.validate(receipt, for: body)
        }
        return true
    }

    private func send(_ batch: HealthOutbox.Batch, from outbox: HealthOutbox, to destination: SyncDestination,
                      beforeTransport: (() throws -> Void)? = nil) async throws {
        let endpoint = destination.connection.origin.appending(path: "api/v1/health/batches")
        let receipt = try await upload(batch.body, to: endpoint, origin: destination.connection.origin, token: destination.token,
                                       batch: batch,
                                       beforeTransport: beforeTransport)
        try outbox.acknowledge(batch, receipt: receipt)
        deviceKeyPause.clearIfAccepted(origin: destination.connection.origin, token: destination.token)
        needsSequenceRecovery = false
    }

    private func upload(_ body: Data, to endpoint: URL, origin: URL, token: String,
                        batch: HealthOutbox.Batch? = nil,
                        beforeTransport: (() throws -> Void)? = nil) async throws -> Data {
        struct Conflict: Decodable { let expectedSequence: Int }
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.setValue(batch?.idempotencyKey, forHTTPHeaderField: "Idempotency-Key")
        request.httpBody = body
        try beforeTransport?()
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw SyncError.unavailable }
        switch http.statusCode {
        case 200: return data
        case 300..<400: throw SyncError.redirect
        case 401:
            if batch != nil, let rejected = HealthDeviceKeyRejected.confirmed(response: http, body: data,
                                                                                 origin: origin, token: token) {
                throw rejected
            }
            throw SyncError.authRequired
        case 403: throw SyncError.authRequired
        case 404: throw SyncError.disabled
        case 409 where batch != nil:
            throw SyncError.sequenceConflict((try? JSONDecoder().decode(Conflict.self, from: data))?.expectedSequence)
        case 400 where batch != nil:
            if let batch, let rejection = HealthTimeZoneRejection.confirm(response: http, body: data,
                                                                           endpoint: endpoint, batch: batch) {
                throw rejection
            }
            throw SyncError.rejected
        case 400, 413, 415: throw SyncError.rejected
        default: throw SyncError.unavailable
        }
    }
}

private struct SyncDestination {
    let connection: PairingConfiguration
    let token: String
    let outbox: HealthOutbox?
}

struct HealthTimeZoneReview {
    fileprivate let connection: PairingConfiguration
    fileprivate let token: String
    fileprivate let snapshot: HealthOutbox.TimeZoneReviewSnapshot
    let newTimeZone: String
    fileprivate let rejection: HealthTimeZoneRejection?

    var oldTimeZone: String { snapshot.timeZone }
    var hasPendingBatch: Bool { snapshot.pending != nil }
    var needsWeightReview: Bool { snapshot.history.hadPendingWeightCorrection }
    var history: HealthOutbox.TimeZoneRecoveryHistory? { snapshot.history }
}

private enum SyncError: LocalizedError {
    case unavailable, authRequired, disabled, redirect, rejected, busy
    case weightDeviceKey, weightCorrectionWaiting, weightReviewRequiresUnlock, enrollmentBatchWaiting
    case historyRequiresForeground
    case reportingTimeZoneChanged(String)
    case timeZoneDeviceKey, timeZoneReviewRequiresUnlock
    case sequenceConflict(Int?)

    var errorDescription: String? { message }

    var message: String {
        switch self {
        case .unavailable: "Fitness Log could not accept the sync. Check that your server is reachable over HTTPS."
        case .authRequired: "Fitness Log needs a valid health sync key. Enter the current key under Server connection."
        case .disabled: "Health sync is disabled at this address. Check the server setup."
        case .redirect: "The server redirected the sync. Enter its final HTTPS address in Settings."
        case .rejected: "Fitness Log rejected a Health batch. Check that the reporting timezone matches the server."
        case .busy: "Wait for Apple Health to finish before changing servers."
        case .historyRequiresForeground:
            "History sync paused. Open Fitness Log on your unlocked iPhone and tap Sync all granted history to resume."
        case .enrollmentBatchWaiting: "Finish the saved Health upload for this connection before pairing a new device. Check Weight corrections if an approved correction is waiting."
        case .weightDeviceKey: "Pair a Fitness Log device key to review weight corrections from this iPhone."
        case .weightCorrectionWaiting: "Open Weight corrections to review and retry the saved correction before continuing."
        case .weightReviewRequiresUnlock: "Open Fitness Log on your unlocked iPhone to review weight corrections."
        case .reportingTimeZoneChanged(let timeZone):
            "The server reports in \(timeZone). Open Server connection to review the change before building new Health uploads."
        case .timeZoneDeviceKey: "Pair a Fitness Log device key to review the server’s reporting timezone."
        case .timeZoneReviewRequiresUnlock: "Open Fitness Log on your unlocked iPhone to review the reporting timezone."
        case .sequenceConflict(let expected):
            if let expected {
                "Sync paused. The server expects batch \(expected). Use this key on its original iPhone, or pair a new device."
            } else {
                "Sync paused because the saved batch could not be matched. Use this key on its original iPhone, or pair a new device."
            }
        }
    }
}

private final class NoRedirect: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest,
        completionHandler: @escaping (URLRequest?) -> Void
    ) {
        completionHandler(nil)
    }
}
