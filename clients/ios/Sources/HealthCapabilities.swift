import CryptoKit
import Foundation

struct HealthDeviceKeyRejected: LocalizedError, Equatable, Sendable {
    let digest: String

    static let message = "Fitness Log needs a current device key. Update it under Server connection, then sync again."

    var errorDescription: String? { Self.message }

    static func confirmed(response: HTTPURLResponse, body: Data, origin: URL, token: String) -> Self? {
        guard response.statusCode == 401,
              response.url == origin.appending(path: "api/v1/health/capabilities") ||
                  response.url == origin.appending(path: "api/v1/health/batches"),
              response.mimeType?.lowercased() == "application/json",
              response.value(forHTTPHeaderField: "WWW-Authenticate")?.caseInsensitiveCompare("Bearer") == .orderedSame,
              response.expectedContentLength <= 4_096, body.count <= 4_096,
              (try? JSONDecoder().decode([String: String].self, from: body)) ==
                  ["error": "Health sync needs a valid device bearer."],
              let digest = fingerprint(origin: origin, token: token) else { return nil }
        return Self(digest: digest)
    }

    static func fingerprint(origin: URL, token: String) -> String? {
        guard HealthOutbox.deviceID(in: token) != nil else { return nil }
        let scope = Data("fitnesslog.health-device-key\n\(origin.absoluteString)\n\(token)".utf8)
        return SHA256.hash(data: scope).map { String(format: "%02x", $0) }.joined()
    }
}

struct HealthDeviceKeyPause {
    private let defaults: UserDefaults
    private let key = "healthSync.rejectedDeviceKeyDigest"

    init(defaults: UserDefaults) { self.defaults = defaults }

    var needsCheck: Bool { defaults.string(forKey: key) != nil }

    func blocksAutomatic(origin: URL, token: String) -> Bool {
        guard let rejected = defaults.string(forKey: key),
              let current = HealthDeviceKeyRejected.fingerprint(origin: origin, token: token) else { return false }
        return rejected == current
    }

    func record(_ rejection: HealthDeviceKeyRejected) { defaults.set(rejection.digest, forKey: key) }

    func clearIfAccepted(origin: URL, token: String) {
        if blocksAutomatic(origin: origin, token: token) { clear() }
    }

    func clear() { defaults.removeObject(forKey: key) }
}

struct HealthCapabilities: Equatable, Sendable {
    let sleepStages: Bool
    let micronutrients: Bool
    let expandedMicronutrients: Bool
    let reportingTimeZone: String?

    init(sleepStages: Bool, micronutrients: Bool, expandedMicronutrients: Bool = false,
         reportingTimeZone: String? = nil) {
        self.sleepStages = sleepStages
        self.micronutrients = micronutrients
        self.expandedMicronutrients = expandedMicronutrients
        self.reportingTimeZone = reportingTimeZone
    }

    enum LookupError: LocalizedError, Equatable {
        case temporarilyUnavailable
        case invalidResponse
        case authorizationRequired

        var errorDescription: String? {
            switch self {
            case .temporarilyUnavailable:
                "Couldn’t check your server’s Health sync features. Try syncing again."
            case .invalidResponse:
                "The server returned an unexpected response while checking Health sync. Check the HTTPS address and try again."
            case .authorizationRequired:
                "Fitness Log needs a valid health sync key. Enter the current key under Server connection."
            }
        }
    }

    static let unavailable = HealthCapabilities(sleepStages: false, micronutrients: false)
    private static let responseLimit = 4096
    // Before the capabilities route existed, valid Health device keys reached the agent router.
    private static let legacyAgentChallenge = ["error": "A valid Fitness Log agent token is required."]

    private struct Reply: Decodable {
        let sleepStages: Bool
        let micronutrients: Bool
        let expandedMicronutrients: Bool
        let reportingTimeZone: String?
        let hasNativeFields: Bool

        private enum CodingKeys: String, CodingKey {
            case sleepStages, micronutrients, expandedMicronutrients, reportingTimezone
        }

        init(from decoder: Decoder) throws {
            let values = try decoder.container(keyedBy: CodingKeys.self)
            sleepStages = values.contains(.sleepStages) ? try values.decode(Bool.self, forKey: .sleepStages) : false
            micronutrients = values.contains(.micronutrients) ? try values.decode(Bool.self, forKey: .micronutrients) : false
            expandedMicronutrients = values.contains(.expandedMicronutrients)
                ? try values.decode(Bool.self, forKey: .expandedMicronutrients) : false
            if values.contains(.reportingTimezone) {
                let identifier = try values.decode(String.self, forKey: .reportingTimezone)
                guard HealthReportingTimeZone.isValid(identifier) else {
                    throw DecodingError.dataCorruptedError(forKey: .reportingTimezone, in: values,
                                                           debugDescription: "Expected an IANA reporting timezone.")
                }
                reportingTimeZone = identifier
            } else {
                reportingTimeZone = nil
            }
            hasNativeFields = reportingTimeZone != nil || values.contains(.sleepStages) ||
                values.contains(.micronutrients) || values.contains(.expandedMicronutrients)
        }
    }

    static func read(origin: URL, token: String, session: URLSession)
        async throws -> (capabilities: HealthCapabilities, confirmsDeviceKey: Bool) {
        try Task.checkCancellation()
        guard HealthOutbox.deviceID(in: token) != nil else { return (.unavailable, false) }
        let endpoint = origin.appending(path: "api/v1/health/capabilities")
        var request = URLRequest(url: endpoint, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 3)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")

        do {
            let (bytes, response) = try await session.bytes(for: request)
            try Task.checkCancellation()
            guard let http = response as? HTTPURLResponse, http.url == endpoint else { throw LookupError.invalidResponse }

            switch http.statusCode {
            case 404, 501:
                return (.unavailable, false)
            case 401:
                if hasJSONBody(http),
                   http.value(forHTTPHeaderField: "WWW-Authenticate")?.caseInsensitiveCompare("Bearer") == .orderedSame {
                    let data = try await readBody(bytes)
                    if (try? JSONDecoder().decode([String: String].self, from: data)) == legacyAgentChallenge {
                        return (.unavailable, false)
                    }
                    if let rejected = HealthDeviceKeyRejected.confirmed(response: http, body: data, origin: origin, token: token) {
                        throw rejected
                    }
                }
                throw LookupError.authorizationRequired
            case 408, 429, 500..<600:
                throw LookupError.temporarilyUnavailable
            case 200:
                guard hasJSONBody(http) else { throw LookupError.invalidResponse }
                let data = try await readBody(bytes)
                guard let reply = try? JSONDecoder().decode(Reply.self, from: data) else { throw LookupError.invalidResponse }
                let capabilities = HealthCapabilities(sleepStages: reply.sleepStages, micronutrients: reply.micronutrients,
                                                      expandedMicronutrients: reply.expandedMicronutrients,
                                                      reportingTimeZone: reply.reportingTimeZone)
                return (capabilities, reply.hasNativeFields)
            default:
                throw LookupError.invalidResponse
            }
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as HealthDeviceKeyRejected {
            try Task.checkCancellation()
            throw error
        } catch let error as LookupError {
            try Task.checkCancellation()
            throw error
        } catch {
            try Task.checkCancellation()
            throw LookupError.temporarilyUnavailable
        }
    }

    private static func hasJSONBody(_ response: HTTPURLResponse) -> Bool {
        response.mimeType?.lowercased() == "application/json" && response.expectedContentLength <= responseLimit
    }

    private static func readBody(_ bytes: URLSession.AsyncBytes) async throws -> Data {
        var data = Data()
        for try await byte in bytes {
            guard data.count < responseLimit else { throw LookupError.invalidResponse }
            data.append(byte)
        }
        try Task.checkCancellation()
        return data
    }
}
