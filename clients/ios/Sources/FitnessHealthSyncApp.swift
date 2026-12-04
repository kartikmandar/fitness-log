import SwiftUI
import UIKit
import WebKit

@main
struct FitnessHealthSyncApp: App {
    @UIApplicationDelegateAdaptor(FitnessAppDelegate.self) private var delegate
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            FitnessLogScreen(controller: .shared)
                .onChange(of: scenePhase, initial: true) { _, phase in
                    guard phase == .active else { return }
                    Task { await HealthSyncController.shared.resumeAutomaticSync(reason: .foreground) }
                }
        }
    }
}

@MainActor
final class FitnessAppDelegate: NSObject, UIApplicationDelegate {
    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        HealthSyncController.shared.startObservingIfEnabled()
        return true
    }

    func applicationProtectedDataDidBecomeAvailable(_ application: UIApplication) {
        Task { await HealthSyncController.shared.resumeAutomaticSync(reason: .unlock) }
    }
}

private struct FitnessLogScreen: View {
    @ObservedObject var controller: HealthSyncController
    @Environment(\.scenePhase) private var phase
    @State private var showsSettings = false
    @State private var loadState = PageLoad.loading
    @State private var reloadCount = 0
    @State private var backupToShare: SharedBackup?

    private var foregroundPermissionAttempt: UUID? {
        phase == .active ? controller.healthAccessRequest.waitingAttempt : nil
    }

    var body: some View {
        NavigationStack {
            Group {
                if let connection = controller.connection {
                    serverView(at: connection.origin)
                        .id(connection.origin)
                } else {
                    ContentUnavailableView {
                        Label("Connect to Fitness Log", systemImage: "server.rack")
                    } description: {
                        Text("Enter your server’s HTTPS address and a one-time pairing code or an existing health sync key.")
                    } actions: {
                        Button("Set up server") { showsSettings = true }
                            .buttonStyle(.borderedProminent)
                    }
                }
            }
            .toolbar {
                if controller.connection != nil {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("Refresh", systemImage: "arrow.clockwise") { reloadCount += 1 }
                            .labelStyle(.iconOnly)
                    }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Settings", systemImage: "gearshape") { showsSettings = true }
                }
            }
            .navigationBarTitleDisplayMode(.inline)
        }
        .sheet(isPresented: $showsSettings) {
            HealthSettingsScreen(controller: controller)
        }
        .sheet(item: $backupToShare) { item in
            BackupShareSheet(url: item.url)
        }
        .onOpenURL { url in
            if FitnessLogWebView.isSettingsURL(url) {
                showsSettings = true
            }
        }
        .task(id: foregroundPermissionAttempt) { [attempt = foregroundPermissionAttempt] in
            guard let attempt else { return }
            do {
                try await Task.sleep(for: .seconds(45))
            } catch {
                return
            }
            controller.healthAccessRequestTimedOut(attempt)
        }
    }

    private func serverView(at origin: URL) -> some View {
        ZStack {
            FitnessLogWebView(origin: origin, loadState: $loadState, reloadCount: reloadCount) {
                showsSettings = true
            } shareBackup: { url in
                backupToShare = SharedBackup(url: url)
            }
            switch loadState {
            case .loading:
                ProgressView("Opening Fitness Log…")
                    .padding()
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            case .ready:
                EmptyView()
            case .unavailable:
                ContentUnavailableView {
                    Label("Fitness Log is unavailable", systemImage: "network.slash")
                } description: {
                    Text("Check that your server is running and this iPhone can reach its HTTPS address.")
                } actions: {
                    Button("Try again") { reloadCount += 1 }
                        .buttonStyle(.borderedProminent)
                }
                .background(Color(uiColor: .systemBackground))
            }
        }
    }
}

private struct HealthSettingsScreen: View {
    @ObservedObject var controller: HealthSyncController
    @Environment(\.dismiss) private var dismiss
    @State private var serverAddress = ""
    @State private var timeZoneIdentifier = TimeZone.current.identifier
    @State private var pairingCode = ""
    @State private var syncKey = ""
    @State private var manualPairingExpanded = false
    @State private var pairingOrigin: URL?
    @State private var confirmsPairing = false
    @State private var pairingWithCode = false
    @State private var connectionError: String?
    @State private var confirmWeightRemoval = false
    @State private var confirmsReportingTimeZone = false
    @State private var showsTimeZoneReviewFollowUp = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    TextField("HTTPS server address", text: $serverAddress, prompt: Text("https://fitness.example.org"))
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .accessibilityIdentifier("server-address")
                        .disabled(!controller.canEditConnection || pairingWithCode)
                    SecureField("One-time pairing code", text: $pairingCode)
                        .textContentType(.oneTimeCode)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .accessibilityIdentifier("pairing-code")
                        .disabled(!controller.canEditConnection || pairingWithCode)
                    Button("Pair with code", action: reviewPairing)
                        .disabled(!controller.canEditConnection || pairingWithCode || serverAddress.isEmpty || pairingCode.isEmpty)
                    if pairingWithCode { ProgressView("Pairing this iPhone…") }
                    if let connection = controller.connection, !manualPairingExpanded {
                        LabeledContent("Reporting timezone", value: connection.timeZoneIdentifier)
                    }
                    if controller.hasDevicePairing {
                        reportingTimeZoneReviewButton
                        if showsTimeZoneReviewFollowUp {
                            Text("Review the current reporting timezone change before applying it.")
                                .font(.footnote)
                                .foregroundStyle(.secondary)
                        }
                    }
                    DisclosureGroup("Use an existing sync key", isExpanded: $manualPairingExpanded) {
                        TextField("Reporting timezone", text: $timeZoneIdentifier)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .accessibilityIdentifier("manual-reporting-timezone")
                        SecureField(controller.connection == nil ? "Health sync key" : "Replace health sync key", text: $syncKey)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .accessibilityIdentifier("manual-health-sync-key")
                        Button(controller.connection == nil ? "Connect" : "Save connection") {
                            Task { await saveConnection() }
                        }
                        .disabled(!canSaveConnection)
                    }
                    .disabled(!controller.canEditConnection || pairingWithCode)
                    if controller.connection != nil {
                        Button("Disconnect", role: .destructive) {
                            Task { await disconnect() }
                        }
                        .disabled(!controller.canEditConnection)
                    }
                    if let connectionError {
                        Text(connectionError).foregroundStyle(.red)
                    }
                } header: {
                    Text("Server connection")
                } footer: {
                    Text("Create an iPhone pairing code in Health devices on your Fitness Log website. Pairing uses the server’s reporting timezone. An existing sync key also needs your server’s timezone. Sync keys stay in Keychain. Manually changing the server, device or timezone turns off automatic sync.")
                }

                Section {
                    Button(controller.hasRequestedAccess ? "Manage Apple Health access" : "Allow Apple Health access") {
                        controller.requestHealthAccess()
                    }
                    .disabled(controller.connection == nil || !controller.canEditConnection)
                } header: {
                    Text("Apple Health access")
                } footer: {
                    Text("Choose the categories you want to share on your unlocked iPhone. If Apple asks how much history to share, choose full history for older records. \(HealthSyncController.healthAccessManagementInstructions)")
                }

                Section {
                    Toggle("Automatic sync", isOn: Binding(
                        get: { controller.automaticEnabled },
                        set: { enabled in Task { await controller.setAutomatic(enabled) } }
                    ))
                    .disabled(controller.connection == nil || !controller.hasRequestedAccess || controller.changingSettings || controller.isBackfilling)

                    if controller.hasDevicePairing {
                        Toggle("Share sleep stages", isOn: Binding(
                            get: { controller.shareSleepStages },
                            set: { controller.setShareSleepStages($0) }
                        ))
                        .accessibilityIdentifier("share-sleep-stages")
                        .disabled(!controller.hasRequestedAccess || !controller.canEditConnection)
                    }

                    Button("Sync recent days now") {
                        Task { await controller.sync(reason: .manual) }
                    }
                    .disabled(!canStartSync)

                    Button("Sync all granted history") {
                        Task { await controller.syncFullHistory() }
                    }
                    .disabled(!canStartSync)
                } header: {
                    Text("Sync to your server")
                } footer: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Fitness Log sends daily summaries to your configured HTTPS server. Keep this screen open during the first history sync. iOS determines when automatic updates can run.")
                        if let recovery = controller.timeZoneRecoveryHistory, recovery.needsHistoryBackfill {
                            Text("History sync used \(recovery.oldTimeZone). Use Sync all granted history to restart it in the current reporting timezone.")
                        }
                        if controller.hasDevicePairing {
                            Text("Share sleep stages to include daily Light, Deep, REM and Awake minutes on a compatible server. Turn it off to stop adding stages to new uploads. A queued upload can still finish, and previously sent stages stay on the server.")
                        }
                    }
                }

                Section("Weight corrections") {
                    Button("Review weight corrections") {
                        Task { await controller.checkWeightCorrections() }
                    }
                    .disabled(!canStartSync)

                    if controller.timeZoneRecoveryHistory?.hadPendingWeightCorrection == true {
                        Text("Review weight corrections again in the current reporting timezone before uploading.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }

                    ForEach(controller.weightCorrectionDetails, id: \.self) { detail in
                        Text(detail)
                    }

                    if let review = controller.weightReview {
                        if review.needsRemovalConfirmation {
                            Text("Check the listed dates in Apple Health before approving a removal. Apple Health can limit the replacement readings Fitness Log can see.")
                                .font(.footnote)
                            Button("Confirm weight removals", role: .destructive) { confirmWeightRemoval = true }
                                .disabled(!canStartSync)
                        } else {
                            Button("Upload weight correction") { Task { await controller.uploadWeightCorrection() } }
                                .disabled(!canStartSync)
                        }
                    } else if controller.pendingWeightCorrection != nil {
                        Button("Retry approved weight correction") { Task { await controller.uploadWeightCorrection() } }
                            .disabled(!canStartSync)
                    }
                }

                Section("Status") {
                    if controller.isBackfilling {
                        if let progress = controller.backfillProgress {
                            ProgressView("Syncing history…", value: progress)
                        } else {
                            ProgressView("Finding your earliest Health data…")
                        }
                    } else if controller.isSyncing {
                        ProgressView("Syncing recent days…")
                    } else {
                        Text(controller.status)
                    }
                    if let lastSync = controller.lastSync {
                        LabeledContent("Last sync") {
                            Text(lastSync.formatted(date: .abbreviated, time: .shortened))
                                .multilineTextAlignment(.trailing)
                        }
                    }
                    if let warning = controller.backgroundWarning {
                        Text(warning).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                        .disabled(pairingWithCode)
                }
            }
        }
        .interactiveDismissDisabled(pairingWithCode)
        .confirmationDialog("Remove this device’s synced weights?", isPresented: $confirmWeightRemoval, titleVisibility: .visible) {
            Button("Verified in Apple Health, upload correction", role: .destructive) {
                Task { await controller.uploadWeightCorrection(confirmedRemovals: true) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Confirm only after verifying that Apple Health has no replacement weight on every listed removal date. Fitness Log will apply the reviewed changes to this device’s sync entries.")
        }
        .confirmationDialog("Pair this iPhone?", isPresented: $confirmsPairing, titleVisibility: .visible,
                            presenting: pairingOrigin) { origin in
            Button("Pair this iPhone") {
                let code = pairingCode
                pairingCode = ""
                pairingWithCode = true
                Task { await pairConnection(origin: origin, code: code) }
            }
            Button("Cancel", role: .cancel) {}
        } message: { origin in
            Text("Send the pairing code to \(origin.absoluteString).")
        }
        .onAppear { loadConnection() }
        .onChange(of: controller.connection?.timeZoneIdentifier) { previous, current in
            if let previous, let current, timeZoneIdentifier == previous {
                timeZoneIdentifier = current
            }
        }
        .onDisappear {
            pairingCode = ""
        }
    }

    private var reportingTimeZoneReviewButton: some View {
        Button("Review reporting timezone") {
            connectionError = nil
            showsTimeZoneReviewFollowUp = false
            Task {
                await controller.reviewReportingTimeZone()
                confirmsReportingTimeZone = controller.timeZoneReview != nil
            }
        }
        .accessibilityIdentifier("review-reporting-timezone")
        .disabled(!controller.canEditConnection || pairingWithCode)
        .confirmationDialog("Update reporting timezone?", isPresented: $confirmsReportingTimeZone, titleVisibility: .visible,
                            presenting: controller.timeZoneReview) { _ in
            Button("Update reporting timezone") {
                Task {
                    await controller.applyReportingTimeZoneReview()
                    showsTimeZoneReviewFollowUp = controller.timeZoneReview != nil
                }
            }
            .disabled(!controller.canEditConnection || pairingWithCode)
            Button("Cancel", role: .cancel) { controller.cancelReportingTimeZoneReview() }
        } message: { review in
            Text(reportingTimeZoneMessage(review))
        }
    }

    private func reportingTimeZoneMessage(_ review: HealthTimeZoneReview) -> String {
        var message = "Change this iPhone’s reporting timezone from \(review.oldTimeZone) to \(review.newTimeZone)."
        if review.hasPendingBatch {
            message += " The server rejected the saved upload. The next sync will read Apple Health again in the new timezone."
        }
        if review.needsWeightReview {
            message += " Review weight corrections again before uploading them."
        }
        if review.history?.needsHistoryBackfill == true {
            message += " Use Sync all granted history to restart history sync."
        }
        return message
    }

    private var canStartSync: Bool {
        controller.connection != nil && controller.hasRequestedAccess && controller.canEditConnection
    }

    private var canSaveConnection: Bool {
        controller.canEditConnection && !serverAddress.isEmpty && !timeZoneIdentifier.isEmpty &&
            (controller.connection != nil || !syncKey.isEmpty)
    }

    private func loadConnection() {
        serverAddress = controller.connection?.origin.absoluteString ?? ""
        timeZoneIdentifier = controller.connection?.timeZoneIdentifier ?? TimeZone.current.identifier
    }

    private func reviewPairing() {
        connectionError = nil
        do {
            pairingOrigin = try PairingConfiguration.canonicalOrigin(serverAddress)
            confirmsPairing = true
        } catch {
            connectionError = error.localizedDescription
        }
    }

    private func pairConnection(origin: URL, code: String) async {
        defer { pairingWithCode = false }
        do {
            try await controller.enrollConnection(origin: origin, code: code)
            syncKey = ""
            manualPairingExpanded = false
            loadConnection()
        } catch {
            connectionError = error.localizedDescription
        }
    }

    private func saveConnection() async {
        connectionError = nil
        do {
            try await controller.saveConnection(origin: serverAddress, timeZoneIdentifier: timeZoneIdentifier,
                                                token: syncKey.isEmpty ? nil : syncKey)
            syncKey = ""
            loadConnection()
        } catch {
            connectionError = error.localizedDescription
        }
    }

    private func disconnect() async {
        connectionError = nil
        do {
            try await controller.disconnect()
            syncKey = ""
            loadConnection()
        } catch {
            connectionError = error.localizedDescription
        }
    }
}

private enum PageLoad: Equatable {
    case loading, ready, unavailable
}

private struct SharedBackup: Identifiable {
    let url: URL
    var id: URL { url }
}

private struct BackupShareSheet: UIViewControllerRepresentable {
    let url: URL

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: [url], applicationActivities: nil)
        controller.completionWithItemsHandler = { _, _, _, _ in
            try? FileManager.default.removeItem(at: url.deletingLastPathComponent())
        }
        return controller
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}

private struct FitnessLogWebView: UIViewRepresentable {
    let origin: URL
    @Binding var loadState: PageLoad
    let reloadCount: Int
    let openSettings: () -> Void
    let shareBackup: (URL) -> Void

    static func isSettingsURL(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "fitnesslog" && url.host?.lowercased() == "settings"
            && (url.path.isEmpty || url.path == "/") && url.port == nil
            && url.query == nil && url.fragment == nil && url.user == nil && url.password == nil
    }

    static func isBrowserHandoffURL(_ url: URL) -> Bool {
        url.absoluteString == "fitnesslog://browser" || url.absoluteString == "fitnesslog://browser/"
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.applicationNameForUserAgent = "FitnessLogiOS/0.1 FitnessLogBrowserHandoff/1"
        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = context.coordinator
        webView.scrollView.keyboardDismissMode = .interactive
        context.coordinator.load(webView)
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        context.coordinator.parent = self
        if context.coordinator.loadedVersion != reloadCount {
            context.coordinator.load(webView)
        }
    }

    final class Coordinator: NSObject, WKNavigationDelegate, WKDownloadDelegate {
        var parent: FitnessLogWebView
        private(set) var loadedVersion = 0
        private var destinations: [ObjectIdentifier: URL] = [:]

        init(_ parent: FitnessLogWebView) { self.parent = parent }

        func load(_ webView: WKWebView) {
            loadedVersion = parent.reloadCount
            let request = URLRequest(url: parent.origin,
                                     cachePolicy: .reloadIgnoringLocalCacheData,
                                     timeoutInterval: 20)
            webView.load(request)
        }

        private func isPrivateOrigin(_ url: URL) -> Bool {
            url.scheme?.lowercased() == "https" && url.host?.lowercased() == parent.origin.host?.lowercased()
                && (url.port ?? 443) == (parent.origin.port ?? 443) && url.user == nil && url.password == nil
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else {
                decisionHandler(.cancel)
                return
            }
            let sameSource = action.sourceFrame.request.url.map(isPrivateOrigin) == true
            if FitnessLogWebView.isBrowserHandoffURL(url) {
                decisionHandler(.cancel)
                if sameSource && action.navigationType == .linkActivated && action.sourceFrame.isMainFrame
                    && action.targetFrame?.isMainFrame == true {
                    UIApplication.shared.open(parent.origin)
                }
                return
            }
            if isPrivateOrigin(url) {
                if action.shouldPerformDownload {
                    decisionHandler(.download)
                } else if action.targetFrame == nil {
                    decisionHandler(.cancel)
                    webView.load(action.request)
                } else {
                    decisionHandler(.allow)
                }
            } else if sameSource && action.shouldPerformDownload && url.scheme == "blob" &&
                        URL(string: String(url.absoluteString.dropFirst(5))).map(isPrivateOrigin) == true {
                decisionHandler(.download)
            } else {
                decisionHandler(.cancel)
                if sameSource && FitnessLogWebView.isSettingsURL(url) {
                    parent.openSettings()
                } else if sameSource && action.navigationType == .linkActivated && url.scheme == "https"
                            && url.user == nil && url.password == nil {
                    UIApplication.shared.open(url)
                } else if action.targetFrame?.isMainFrame == true && parent.loadState == .loading {
                    parent.loadState = .unavailable
                }
            }
        }

        func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            guard let url = navigationResponse.response.url, isPrivateOrigin(url) else {
                if navigationResponse.isForMainFrame && parent.loadState == .loading {
                    parent.loadState = .unavailable
                }
                decisionHandler(.cancel)
                return
            }
            if navigationResponse.isForMainFrame,
               let response = navigationResponse.response as? HTTPURLResponse,
               response.statusCode >= 400 {
                parent.loadState = .unavailable
                decisionHandler(.cancel)
            } else {
                decisionHandler(.allow)
            }
        }

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            parent.loadState = .loading
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            parent.loadState = .ready
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: any Error) {
            unavailableUnlessCancelled(error)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: any Error) {
            unavailableUnlessCancelled(error)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            parent.loadState = .unavailable
        }

        private func unavailableUnlessCancelled(_ error: any Error) {
            let detail = error as NSError
            if detail.domain != NSURLErrorDomain || detail.code != NSURLErrorCancelled {
                parent.loadState = .unavailable
            }
        }

        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
            download.delegate = self
        }

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                      completionHandler: @escaping (URL?) -> Void) {
            guard let filename = FitnessLogExportFilename.resolve(suggestedFilename: suggestedFilename,
                                                                 mimeType: response.mimeType) else {
                completionHandler(nil)
                return
            }
            let directory = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
            do {
                try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                        attributes: [.protectionKey: FileProtectionType.complete])
                let destination = directory.appending(path: filename)
                destinations[ObjectIdentifier(download)] = destination
                completionHandler(destination)
            } catch {
                completionHandler(nil)
            }
        }

        func downloadDidFinish(_ download: WKDownload) {
            if let destination = destinations.removeValue(forKey: ObjectIdentifier(download)) {
                parent.shareBackup(destination)
            }
        }

        func download(_ download: WKDownload, didFailWithError error: any Error, resumeData: Data?) {
            if let destination = destinations.removeValue(forKey: ObjectIdentifier(download)) {
                try? FileManager.default.removeItem(at: destination.deletingLastPathComponent())
            }
        }
    }
}
