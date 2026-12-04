import Foundation

enum HealthEnrollmentError: LocalizedError, Equatable {
    case invalidCode
    case expiredCode
    case redirected
    case unavailable
    case unconfirmed
    case keyNotSaved

    var errorDescription: String? {
        switch self {
        case .invalidCode:
            "Enter the one-time pairing code from Fitness Log’s Health devices settings."
        case .expiredCode:
            "This code is invalid, expired or already used. Create a fresh iPhone pairing code in Fitness Log."
        case .redirected:
            "The server redirected pairing. Enter the final HTTPS address and use a fresh pairing code."
        case .unavailable:
            "This server did not accept pairing. Check its address and Health devices settings."
        case .unconfirmed:
            "Pairing could not be confirmed. Check the connection and create a fresh code before trying again."
        case .keyNotSaved:
            "The new device key could not be saved. Unlock your iPhone, then create a fresh pairing code."
        }
    }
}

enum HealthEnrollment {
    private static let provider = "healthkit"
    private static let responseLimit = 4096

    struct Pairing {
        let configuration: PairingConfiguration
        let deviceID: String
        let token: String
    }

    private struct Reply: Decodable {
        let provider: String
        let deviceId: String
        let token: String
        let timezone: String
    }

    static func isPairingCode(_ value: String) -> Bool {
        value.range(of: #"\Ap1_[A-Za-z0-9_-]{32}\z"#, options: .regularExpression) != nil
    }

    static func request(origin: URL, code: String) throws -> URLRequest {
        let origin = try PairingConfiguration.canonicalOrigin(origin.absoluteString)
        let code = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isPairingCode(code) else {
            throw HealthEnrollmentError.invalidCode
        }
        var request = URLRequest(url: origin.appending(path: "api/v1/health/enroll"),
                                 cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Bearer \(code)", forHTTPHeaderField: "Authorization")
        request.httpBody = try JSONEncoder().encode(["provider": provider])
        return request
    }

    static func pair(origin: URL, code: String, session: URLSession) async throws -> Pairing {
        let request = try request(origin: origin, code: code)
        let data: Data
        do {
            let (bytes, response) = try await session.bytes(for: request)
            try checkResponse(response, endpoint: request.url)
            var received = Data()
            for try await byte in bytes {
                guard received.count < responseLimit else { throw HealthEnrollmentError.unconfirmed }
                received.append(byte)
            }
            data = received
        } catch let error as HealthEnrollmentError {
            throw error
        } catch {
            try Task.checkCancellation()
            // A server can redeem the code before the response reaches this iPhone.
            throw HealthEnrollmentError.unconfirmed
        }
        return try readPairing(data, origin: origin)
    }

    static func checkResponse(_ response: URLResponse, endpoint: URL?) throws {
        guard let http = response as? HTTPURLResponse else { throw HealthEnrollmentError.unconfirmed }
        guard http.url == endpoint else { throw HealthEnrollmentError.redirected }
        switch http.statusCode {
        case 201:
            let contentType = http.value(forHTTPHeaderField: "Content-Type")?.split(separator: ";", maxSplits: 1).first
            guard contentType?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() == "application/json",
                  http.expectedContentLength <= responseLimit else { throw HealthEnrollmentError.unconfirmed }
        case 300..<400:
            throw HealthEnrollmentError.redirected
        case 401:
            throw HealthEnrollmentError.expiredCode
        case 403, 404, 405:
            throw HealthEnrollmentError.unavailable
        default:
            throw HealthEnrollmentError.unconfirmed
        }
    }

    static func readPairing(_ data: Data, origin: URL) throws -> Pairing {
        guard data.count <= responseLimit,
              let reply = try? JSONDecoder().decode(Reply.self, from: data),
              reply.provider == provider,
              HealthOutbox.deviceID(in: reply.token) == reply.deviceId,
              let configuration = try? PairingConfiguration(origin: origin.absoluteString, timeZoneIdentifier: reply.timezone),
              configuration.timeZoneIdentifier == reply.timezone else {
            throw HealthEnrollmentError.unconfirmed
        }
        return Pairing(configuration: configuration, deviceID: reply.deviceId, token: reply.token)
    }
}
