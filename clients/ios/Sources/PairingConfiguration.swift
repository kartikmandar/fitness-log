import Darwin
import Foundation
import Security

enum PairingConfigurationError: LocalizedError {
    case invalidOrigin
    case invalidTimeZone
    case invalidToken
    case pairingCodeNeedsEnrollment
    case tokenRequired
    case keychain(OSStatus)

    var errorDescription: String? {
        switch self {
        case .invalidOrigin:
            "Enter an HTTPS server address with only the hostname and an optional port."
        case .invalidTimeZone:
            "Choose an IANA timezone such as Etc/UTC or America/Toronto."
        case .invalidToken:
            "Enter a sync key of 32 to 1,024 letters, numbers, periods, underscores, hyphens, or tildes."
        case .pairingCodeNeedsEnrollment:
            "Enter this one-time code above and choose Pair with code."
        case .tokenRequired:
            "Enter the sync key for this server."
        case .keychain(let status) where status == errSecInteractionNotAllowed:
            "Unlock this device and try again to access the sync key."
        case .keychain:
            "Fitness Log couldn’t access the sync key in Keychain."
        }
    }
}

struct PairingConfiguration: Equatable {
    let origin: URL
    let timeZone: TimeZone
    let timeZoneIdentifier: String

    var endpoint: URL {
        origin.appending(path: "api/health-sync")
    }

    init(origin: String, timeZoneIdentifier: String) throws {
        self.origin = try Self.canonicalOrigin(origin)
        let identifier = timeZoneIdentifier.trimmingCharacters(in: .whitespacesAndNewlines)
        guard HealthReportingTimeZone.isValid(identifier), let timeZone = TimeZone(identifier: identifier) else {
            throw PairingConfigurationError.invalidTimeZone
        }
        self.timeZone = timeZone
        self.timeZoneIdentifier = identifier
    }

    static func canonicalOrigin(_ input: String) throws -> URL {
        let address = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard address.lowercased().hasPrefix("https://"),
              !address.contains("%"), !address.contains("\\"),
              let components = URLComponents(string: address),
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil,
              ["", "/"].contains(components.percentEncodedPath),
              let host = components.url?.host(percentEncoded: true), !host.isEmpty else {
            throw PairingConfigurationError.invalidOrigin
        }
        let authority = address.dropFirst("https://".count).dropLast(address.hasSuffix("/") ? 1 : 0)
        let hasExplicitPort = if authority.hasPrefix("["), let closingBracket = authority.lastIndex(of: "]") {
            authority.index(after: closingBracket) != authority.endIndex
        } else {
            authority.contains(":")
        }
        let port = components.port
        guard !hasExplicitPort || port.map({ (1...65535).contains($0) }) == true else {
            throw PairingConfigurationError.invalidOrigin
        }

        let hostname: String
        if authority.hasPrefix("[") {
            hostname = try canonicalIPv6Host(host)
        } else {
            let labels = host.split(separator: ".", omittingEmptySubsequences: false)
            guard host.utf8.count <= 253, labels.allSatisfy({
                $0.range(of: #"\A[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\z"#, options: .regularExpression) != nil
            }) else {
                throw PairingConfigurationError.invalidOrigin
            }
            hostname = host.lowercased()
        }

        let portSuffix = port.flatMap { $0 == 443 ? nil : ":\($0)" } ?? ""
        guard let origin = URL(string: "https://\(hostname)\(portSuffix)") else {
            throw PairingConfigurationError.invalidOrigin
        }
        return origin
    }

    private static func canonicalIPv6Host(_ host: String) throws -> String {
        var address = in6_addr()
        guard host.withCString({ inet_pton(AF_INET6, $0, &address) }) == 1 else {
            throw PairingConfigurationError.invalidOrigin
        }
        let size = Int(INET6_ADDRSTRLEN)
        var buffer = [CChar](repeating: 0, count: size)
        guard inet_ntop(AF_INET6, &address, &buffer, socklen_t(size)) != nil else {
            throw PairingConfigurationError.invalidOrigin
        }
        let octets = buffer.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }
        return "[\(String(decoding: octets, as: UTF8.self))]"
    }
}

/// Store the server and timezone together in defaults. Keep the bearer key solely in Keychain.
/// Changes are serialized on the main actor and Keychain entries are scoped to this bundle and origin.
@MainActor
struct PairingStore {
    private let defaults: UserDefaults
    private let service: String
    private let settingsKey = "healthSync.pairing"

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        self.service = "\(Bundle.main.bundleIdentifier ?? "org.fitnesslog.ios").health-sync"
    }

    func load() -> PairingConfiguration? {
        guard let settings = defaults.dictionary(forKey: settingsKey),
              let address = settings["origin"] as? String,
              let timeZoneIdentifier = settings["timeZone"] as? String else { return nil }
        return try? PairingConfiguration(origin: address, timeZoneIdentifier: timeZoneIdentifier)
    }

    func generation(for origin: URL) -> String? {
        guard load()?.origin == origin else { return nil }
        return defaults.dictionary(forKey: settingsKey)?["generation"] as? String ?? "legacy"
    }

    /// Omit the token to keep the current origin's key while saving other settings.
    /// Changing the origin requires a new key and removes the previous origin's key.
    @discardableResult
    func save(origin: String, timeZoneIdentifier: String, token: String?) throws -> PairingConfiguration {
        let next = try PairingConfiguration(origin: origin, timeZoneIdentifier: timeZoneIdentifier)
        let previous = load()
        if let token {
            guard !HealthEnrollment.isPairingCode(token) else { throw PairingConfigurationError.pairingCodeNeedsEnrollment }
            guard Self.validToken(token) else { throw PairingConfigurationError.invalidToken }
            try storeToken(token, at: next.origin)
        } else {
            guard previous?.origin == next.origin, try bearerToken(for: next) != nil else {
                throw PairingConfigurationError.tokenRequired
            }
        }

        if let previous, previous.origin != next.origin {
            do {
                try removeToken(at: previous.origin)
            } catch {
                // Keep the previous configuration if switching servers could leave its credential behind.
                try? removeToken(at: next.origin)
                throw error
            }
        }
        defaults.set(["origin": next.origin.absoluteString, "timeZone": next.timeZoneIdentifier,
                      "generation": UUID().uuidString], forKey: settingsKey)
        return next
    }

    func bearerToken(for configuration: PairingConfiguration) throws -> String? {
        guard load()?.origin == configuration.origin else { return nil }
        let query = keychainQuery(for: configuration.origin).merging([
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ], uniquingKeysWith: { _, value in value })
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw PairingConfigurationError.keychain(status) }
        guard let data = result as? Data, let token = String(data: data, encoding: .utf8), Self.validToken(token) else {
            throw PairingConfigurationError.invalidToken
        }
        return token
    }

    /// Erase the local credential and settings. Server-side revocation is independent.
    func remove() throws {
        if let configuration = load() {
            try removeToken(at: configuration.origin)
        }
        defaults.removeObject(forKey: settingsKey)
    }

    private static func validToken(_ token: String) -> Bool {
        token.range(of: #"\A[A-Za-z0-9._~-]{32,1024}\z"#, options: .regularExpression) != nil
    }

    private func keychainQuery(for origin: URL) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: origin.absoluteString,
            kSecAttrSynchronizable as String: false
        ]
    }

    private func storeToken(_ token: String, at origin: URL) throws {
        var query = keychainQuery(for: origin)
        let data = Data(token.utf8)
        let status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecSuccess { return }
        guard status == errSecItemNotFound else { throw PairingConfigurationError.keychain(status) }
        query[kSecValueData as String] = data
        // Background uploads can resume after the first unlock. This key is never synced between devices.
        query[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let added = SecItemAdd(query as CFDictionary, nil)
        guard added == errSecSuccess else { throw PairingConfigurationError.keychain(added) }
    }

    private func removeToken(at origin: URL) throws {
        let status = SecItemDelete(keychainQuery(for: origin) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw PairingConfigurationError.keychain(status)
        }
    }
}
