import HealthKit
import SwiftUI
import UniformTypeIdentifiers

@main
struct FitnessSleepFixtureWriterApp: App {
    var body: some Scene {
        WindowGroup {
            if let value = Bundle.main.object(forInfoDictionaryKey: "FitnessFixtureWriter") as? String,
               let writer = SleepFixtureManifest.Writer(rawValue: value) {
                SleepFixtureView(writer: writer)
            } else {
                Text("Build Writer A or Writer B from the sleep fixture project.")
                    .padding()
            }
        }
    }
}

@MainActor
private struct SleepFixtureView: View {
    let writer: SleepFixtureManifest.Writer
    @State private var manifest: SleepFixtureManifest?
    @State private var status = ""
    @State private var importing = false
    @State private var busy = false
    @State private var writing = false
    @State private var cleaning = false
    @State private var written = Set<String>()
    @State private var store = HKHealthStore()

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Use a dedicated HealthKit test device. This app writes synthetic sleep samples for writer \(writer.rawValue).")
                    Button("Choose sleep fixture manifest") { importing = true }
                        .disabled(busy)
                }
                if let manifest {
                    Section("Selected fixture") {
                        LabeledContent("Report sequence", value: "\(manifest.seedBeforeSequence)")
                        LabeledContent("Sleep samples", value: "\(manifest.samples.count)")
                        Text(manifest.runID.uuidString)
                            .font(.footnote.monospaced())
                            .textSelection(.enabled)
                        Button("Write synthetic samples") { writing = true }
                            .disabled(busy || manifest.samples.allSatisfy {
                                written.contains(manifest.syncIdentifier(for: $0))
                            })
                            .confirmationDialog("Write synthetic sleep samples?", isPresented: $writing, titleVisibility: .visible) {
                                Button("Write samples") { begin(manifest, operation: .write) }
                            }
                        Button("Remove this run’s samples", role: .destructive) { cleaning = true }
                            .disabled(busy)
                            .confirmationDialog("Remove this run’s samples from this writer?", isPresented: $cleaning, titleVisibility: .visible) {
                                Button("Remove samples", role: .destructive) { begin(manifest, operation: .clean) }
                            } message: {
                                Text("This removes the synthetic sleep samples saved by this writer for this run, across its fixture sequences.")
                            }
                    }
                }
                if busy { ProgressView() }
                if !status.isEmpty { Text(status) }
            }
            .navigationTitle("Fitness QA Sleep \(writer.rawValue)")
            .fileImporter(isPresented: $importing, allowedContentTypes: [.json], onCompletion: load)
        }
    }

    private func load(_ result: Result<URL, Error>) {
        manifest = nil
        status = ""
        do {
            let url = try result.get()
            let accessing = url.startAccessingSecurityScopedResource()
            defer { if accessing { url.stopAccessingSecurityScopedResource() } }
            let file = try FileHandle(forReadingFrom: url)
            defer { try? file.close() }
            let bytes = try file.read(upToCount: SleepFixtureManifest.maximumFileBytes + 1) ?? Data()
            manifest = try SleepFixtureManifest.parse(bytes, for: writer)
        } catch let error as SleepFixtureManifest.LoadError {
            status = error.localizedDescription
        } catch {
            status = "The sleep fixture file couldn’t be opened."
        }
    }

    private enum Operation { case write, clean }

    private static let cleanupKey = "FitnessLogQASleepFixtureRun"

    private func begin(_ manifest: SleepFixtureManifest, operation: Operation) {
        guard !busy else { return }
        busy = true
        status = ""
        Task {
            defer { busy = false }
            guard HKHealthStore.isHealthDataAvailable(),
                  let sleep = HKObjectType.categoryType(forIdentifier: .sleepAnalysis) else {
                status = "HealthKit Sleep Analysis is unavailable on this device."
                return
            }
            do {
                try await store.requestAuthorization(toShare: [sleep], read: [])
                guard store.authorizationStatus(for: sleep) == .sharingAuthorized else {
                    status = "Allow this QA writer to add Sleep data in Apple Health."
                    return
                }
                switch operation {
                case .write:
                    let pending = manifest.samples.filter { !written.contains(manifest.syncIdentifier(for: $0)) }
                    guard !pending.isEmpty else { return }
                    try await store.save(pending.map { sample in
                        HKCategorySample(type: sleep, value: sample.category.healthKitValue.rawValue,
                                         start: sample.start, end: sample.end, metadata: [
                                            Self.cleanupKey: manifest.cleanupTag,
                                            HKMetadataKeySyncIdentifier: manifest.syncIdentifier(for: sample),
                                            HKMetadataKeySyncVersion: 1,
                                         ])
                    })
                    written.formUnion(pending.map(manifest.syncIdentifier(for:)))
                    status = "Sleep samples saved. Continue with the matching Fitness Log QA sync step."
                case .clean:
                    let scope = HKQuery.predicateForObjects(withMetadataKey: Self.cleanupKey,
                                                            allowedValues: [manifest.cleanupTag])
                    let count = try await store.deleteObjects(of: sleep, predicate: scope)
                    written = written.filter { !$0.hasPrefix(manifest.cleanupTag + "/") }
                    status = "Removed \(count) synthetic sleep \(count == 1 ? "sample" : "samples") from this writer."
                }
            } catch {
                status = operation == .write ? "HealthKit couldn’t save this batch." :
                    "HealthKit couldn’t remove the synthetic samples."
            }
        }
    }
}

private extension SleepFixtureManifest.Category {
    var healthKitValue: HKCategoryValueSleepAnalysis {
        switch self {
        case .inBed: .inBed
        case .asleepCore: .asleepCore
        case .asleepDeep: .asleepDeep
        case .awake: .awake
        case .asleepREM: .asleepREM
        case .asleepUnspecified: .asleepUnspecified
        }
    }
}
