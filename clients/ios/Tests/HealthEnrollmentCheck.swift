import Foundation

private let origin = URL(string: "https://fitness.example.org:8443")!
private let code = "p1_" + String(repeating: "a", count: 32)
private let device = String(repeating: "b", count: 22)
private let token = "h1_\(device)." + String(repeating: "c", count: 43)

@main
struct HealthEnrollmentCheck {
    @MainActor
    static func main() async throws {
        precondition(HealthEnrollment.isPairingCode(code))
        precondition(!HealthEnrollment.isPairingCode(token))
        let request = try HealthEnrollment.request(origin: origin, code: "  \(code)\n")
        let endpoint = origin.appending(path: "api/v1/health/enroll")
        precondition(request.httpMethod == "POST")
        precondition(request.url == endpoint && request.url?.query == nil)
        precondition(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
        precondition(request.value(forHTTPHeaderField: "Authorization") == "Bearer \(code)")
        let body = try JSONSerialization.jsonObject(with: request.httpBody!) as? [String: String]
        precondition(body == ["provider": "healthkit"])
        for invalid in [code + "x", "p1_x", code.replacingOccurrences(of: "a", with: "/"), token] {
            reject(.invalidCode) { _ = try HealthEnrollment.request(origin: origin, code: invalid) }
        }
        for address in ["http://fitness.example.org", "https://fitness.example.org?item=1",
                        "https://fitness.example.org/enroll", "https://owner@fitness.example.org"] {
            do {
                _ = try HealthEnrollment.request(origin: URL(string: address)!, code: code)
                preconditionFailure("Accepted an invalid destination.")
            } catch PairingConfigurationError.invalidOrigin {}
        }

        func response(_ status: Int, url: URL = endpoint,
                      headers: [String: String] = ["Content-Type": "application/json"]) -> HTTPURLResponse {
            HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: headers)!
        }
        try HealthEnrollment.checkResponse(response(201), endpoint: endpoint)
        try HealthEnrollment.checkResponse(response(201, headers: ["Content-Type": "application/json; charset=utf-8"]), endpoint: endpoint)
        reject(.redirected) { try HealthEnrollment.checkResponse(response(307), endpoint: endpoint) }
        reject(.redirected) {
            try HealthEnrollment.checkResponse(response(201, url: origin.appending(path: "same-origin-redirect")), endpoint: endpoint)
        }
        reject(.expiredCode) { try HealthEnrollment.checkResponse(response(401), endpoint: endpoint) }
        reject(.unavailable) { try HealthEnrollment.checkResponse(response(403), endpoint: endpoint) }
        reject(.unavailable) { try HealthEnrollment.checkResponse(response(404), endpoint: endpoint) }
        reject(.unconfirmed) { try HealthEnrollment.checkResponse(response(503), endpoint: endpoint) }
        reject(.unconfirmed) {
            try HealthEnrollment.checkResponse(response(201, headers: ["Content-Type": "text/html"]), endpoint: endpoint)
        }
        reject(.unconfirmed) {
            try HealthEnrollment.checkResponse(
                response(201, headers: ["Content-Type": "application/json", "Content-Length": "4097"]), endpoint: endpoint)
        }

        let values = ["provider": "healthkit", "deviceId": device, "token": token, "timezone": "Europe/Rome"]
        let pairing = try HealthEnrollment.readPairing(JSONEncoder().encode(values), origin: origin)
        precondition(pairing.configuration.origin == origin && pairing.configuration.timeZoneIdentifier == "Europe/Rome")
        precondition(pairing.deviceID == device && pairing.token == token)
        for (field, invalid) in [("provider", "health-connect"), ("deviceId", "another-device"), ("token", code),
                                 ("timezone", "Mars/Olympus"), ("timezone", " Europe/Rome ")] {
            var changed = values
            changed[field] = invalid
            reject(.unconfirmed) { _ = try HealthEnrollment.readPairing(JSONEncoder().encode(changed), origin: origin) }
        }
        reject(.unconfirmed) {
            _ = try HealthEnrollment.readPairing(Data(repeating: 88, count: 4097), origin: origin)
        }
        try ensureManualPairingRejectsInvitation()
        try await checkTransport()
        print("Native Health enrollment request and response checks passed.")
    }

    @MainActor
    private static func ensureManualPairingRejectsInvitation() throws {
        let fixture = UserDefaults(suiteName: "fitness-log-health-enrollment-test.\(UUID().uuidString)")!
        let store = PairingStore(defaults: fixture)
        do {
            _ = try store.save(origin: origin.absoluteString, timeZoneIdentifier: "UTC", token: code)
            preconditionFailure("An invitation reached the manual sync-key storage path.")
        } catch PairingConfigurationError.pairingCodeNeedsEnrollment {}
        precondition(store.load() == nil)
    }

    private static func checkTransport() async throws {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [EnrollmentResponseFixture.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let pairing = try await HealthEnrollment.pair(origin: origin, code: code, session: session)
        precondition(pairing.deviceID == device && pairing.configuration.timeZoneIdentifier == "Europe/Rome")
        for (replacement, expected) in [("b", HealthEnrollmentError.expiredCode), ("c", .unconfirmed)] {
            let otherCode = "p1_" + String(repeating: replacement, count: 32)
            do {
                _ = try await HealthEnrollment.pair(origin: origin, code: otherCode, session: session)
                preconditionFailure("Accepted an unsuccessful native enrollment.")
            } catch {
                precondition((error as? HealthEnrollmentError) == expected)
            }
        }
    }

    private static func reject(_ reason: HealthEnrollmentError, _ operation: () throws -> Void) {
        do {
            try operation()
            preconditionFailure("Accepted an invalid Health enrollment fixture.")
        } catch {
            precondition((error as? HealthEnrollmentError) == reason)
            precondition(!error.localizedDescription.contains(code) && !error.localizedDescription.contains(token))
        }
    }
}

private final class EnrollmentResponseFixture: URLProtocol, @unchecked Sendable {
    override class func canInit(with request: URLRequest) -> Bool { request.url?.host == origin.host }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let endpoint = origin.appending(path: "api/v1/health/enroll")
        precondition(request.url == endpoint && request.httpMethod == "POST")
        precondition(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
        let bearer = request.value(forHTTPHeaderField: "Authorization")
        let response: (Int, Data)
        if bearer == "Bearer \(code)" {
            response = (201, try! JSONEncoder().encode([
                "provider": "healthkit", "deviceId": device, "token": token, "timezone": "Europe/Rome"
            ]))
        } else if bearer == "Bearer p1_" + String(repeating: "b", count: 32) {
            response = (401, Data())
        } else {
            response = (201, Data(repeating: 88, count: 4097))
        }
        let http = HTTPURLResponse(url: endpoint, statusCode: response.0, httpVersion: "HTTP/1.1",
                                   headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: http, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: response.1)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
