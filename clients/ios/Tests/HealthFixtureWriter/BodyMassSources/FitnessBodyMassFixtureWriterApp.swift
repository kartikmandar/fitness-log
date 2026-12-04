import HealthKit
import SwiftUI
import UniformTypeIdentifiers

@main
struct FitnessBodyMassFixtureWriterApp: App {
    var body: some Scene {
        WindowGroup { BodyMassFixtureView() }
    }
}

@MainActor
private struct BodyMassFixtureView: View {
    @State private var manifest: BodyMassFixtureManifest?
    @State private var status = ""
    @State private var importing = false
    @State private var confirming = false
    @State private var busy = false
    @State private var written = Set<String>()
    @State private var store = HKHealthStore()

    private static let cleanupKey = "FitnessLogQABodyMassFixtureRun"

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text("Use a dedicated HealthKit test device. This app writes synthetic weights that may appear in Apple Health.")
                    Button("Choose Body Mass fixture manifest") { importing = true }
                        .disabled(busy)
                }
                if let manifest {
                    Section("Selected fixture") {
                        LabeledContent(manifest.scenario == nil ? "Report sequence" : "Fixture step", value: "\(manifest.sequence)")
                        LabeledContent("Reporting timezone", value: manifest.timeZone.identifier)
                        ForEach(manifest.samples, id: \.identifier) { sample in
                            LabeledContent(sample.identifier.title) {
                                VStack(alignment: .trailing) {
                                    Text("\(sample.kilograms.formatted(.number.precision(.fractionLength(0...2)))) kg")
                                    Text(sample.date, format: Date.FormatStyle(date: .abbreviated, time: .shortened,
                                                                               timeZone: manifest.timeZone))
                                        .font(.footnote)
                                }
                            }
                        }
                        Text(manifest.runID.uuidString)
                            .font(.footnote.monospaced())
                            .textSelection(.enabled)
                        operationButton(for: manifest)
                    }
                }
                if busy { ProgressView() }
                if !status.isEmpty { Text(status) }
            }
            .navigationTitle("Fitness QA Body Mass")
            .fileImporter(isPresented: $importing, allowedContentTypes: [.json], onCompletion: load)
        }
    }

    private func operationButton(for manifest: BodyMassFixtureManifest) -> some View {
        let removing = manifest.action == .remove
        let label = removing ? "Remove this run’s samples" : "Write synthetic weight"
        let role: ButtonRole? = removing ? .destructive : nil
        let alreadyWritten = manifest.samples.allSatisfy { written.contains(manifest.syncIdentifier(for: $0)) }
        return Button(label, role: role) { confirming = true }
            .disabled(busy || (!removing && alreadyWritten))
            .confirmationDialog(label + "?", isPresented: $confirming, titleVisibility: .visible) {
                Button(label, role: role) { begin(manifest) }
            } message: {
                if removing {
                    Text("This removes the \(manifest.samples.count) listed Body Mass samples created by this QA writer for this run.")
                } else {
                    Text("This adds the listed synthetic Body Mass sample.")
                }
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
            let bytes = try file.read(upToCount: BodyMassFixtureManifest.maximumFileBytes + 1) ?? Data()
            manifest = try BodyMassFixtureManifest.parse(bytes)
        } catch let error as BodyMassFixtureManifest.LoadError {
            status = error.localizedDescription
        } catch {
            status = "The Body Mass fixture file couldn’t be opened."
        }
    }

    private func begin(_ manifest: BodyMassFixtureManifest) {
        guard !busy else { return }
        busy = true
        status = ""
        Task {
            defer { busy = false }
            guard HKHealthStore.isHealthDataAvailable() else {
                status = "HealthKit is unavailable on this device."
                return
            }
            let bodyMass = HKQuantityType(.bodyMass)
            do {
                try await store.requestAuthorization(toShare: [bodyMass], read: [])
                guard store.authorizationStatus(for: bodyMass) == .sharingAuthorized else {
                    status = "Allow this QA writer to add Body Mass data in Apple Health."
                    return
                }
                switch manifest.action {
                case .write:
                    let pending = manifest.samples.filter { !written.contains(manifest.syncIdentifier(for: $0)) }
                    guard !pending.isEmpty else { return }
                    try await store.save(pending.map { sample in
                        let quantity = HKQuantity(unit: .gramUnit(with: .kilo), doubleValue: sample.kilograms)
                        return HKQuantitySample(type: bodyMass, quantity: quantity, start: sample.date, end: sample.date,
                            metadata: [Self.cleanupKey: manifest.cleanupTag,
                                       HKMetadataKeySyncIdentifier: manifest.syncIdentifier(for: sample),
                                       HKMetadataKeySyncVersion: 1])
                    })
                    written.formUnion(pending.map(manifest.syncIdentifier(for:)))
                    status = "Synthetic weight saved. Continue with the matching Fitness Log QA sync step."
                case .remove:
                    let identifiers = manifest.samples.map(manifest.syncIdentifier(for:))
                    let scope = NSCompoundPredicate(andPredicateWithSubpredicates: [
                        HKQuery.predicateForObjects(from: [HKSource.default()]),
                        HKQuery.predicateForObjects(withMetadataKey: Self.cleanupKey, allowedValues: [manifest.cleanupTag]),
                        HKQuery.predicateForObjects(withMetadataKey: HKMetadataKeySyncIdentifier, allowedValues: identifiers),
                    ])
                    let count = try await store.deleteObjects(of: bodyMass, predicate: scope)
                    written.subtract(identifiers)
                    status = "Removed \(count) of \(identifiers.count) listed samples from this writer."
                }
            } catch {
                status = manifest.action == .write ? "HealthKit couldn’t save the synthetic weight." :
                    "HealthKit couldn’t remove the listed synthetic weights."
            }
        }
    }
}
