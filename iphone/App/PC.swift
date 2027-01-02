import CryptoKit
import Foundation
import Network
import Security

/// The PC this iPhone is paired with. Its key is kept apart, in the Keychain.
struct PC: Codable, Equatable {
    var name: String
    var hosts: [String]   // the one that answered last comes first
    var port: Int

    /// Only names and addresses of a home network: a link on a web page must not lead the remote elsewhere.
    static func isAtHome(_ host: String) -> Bool {
        if let address = IPv4Address(host)?.rawValue {
            let a = address.first ?? 0, b = address.dropFirst().first ?? 0
            return a == 10 || a == 127 || (a == 172 && 16...31 ~= b) || (a == 192 && b == 168) || (a == 169 && b == 254)
        }
        return host.range(of: #"^[A-Za-z0-9-]{1,63}\.local$"#, options: .regularExpression) != nil
    }
}

/// What the code on Stremio's screen says: stremio-remote://pair?h=NAME.local&i=ADDRESS&p=PORT&k=KEY&n=NAME
struct Pairing: Equatable {
    let pc: PC
    let key: Data

    init?(_ link: URL) {
        guard let parts = URLComponents(url: link, resolvingAgainstBaseURL: false),
              parts.scheme?.lowercased() == "stremio-remote", parts.host?.lowercased() == "pair" else { return nil }
        var found: [String: String] = [:]
        for part in parts.percentEncodedQueryItems ?? [] {
            // the PC writes a space as "+", which URLComponents leaves as it is
            found[part.name] = part.value?.replacingOccurrences(of: "+", with: " ").removingPercentEncoding
        }
        let hosts = [found["h"], found["i"]].compactMap { $0 }.filter(PC.isAtHome)
        guard let key = Data(base64URL: found["k"] ?? ""), key.count == 32,
              let port = Int(found["p"] ?? ""), 1...65535 ~= port, !hosts.isEmpty else { return nil }
        let name = (found["n"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        self.pc = PC(name: name.isEmpty ? "your PC" : String(name.prefix(40)), hosts: hosts, port: port)
        self.key = key
    }
}

extension Data {
    init?(base64URL text: String) {
        let plain = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        self.init(base64Encoded: plain + String(repeating: "=", count: (4 - plain.count % 4) % 4))
    }
}

/// Shows the PC that a request comes from this iPhone and nobody has changed it.
struct Signer {
    let key: Data

    func sign(_ method: String, _ path: String, time: Int, nonce: String, body: Data = Data()) -> String {
        let message = Data("\(method)\n\(path)\n\(time)\n\(nonce)\n".utf8) + body
        return HMAC<SHA256>.authenticationCode(for: message, using: SymmetricKey(data: key))
            .map { String(format: "%02x", $0) }.joined()
    }
}

enum Keychain {
    private static let item: [CFString: Any] = [
        kSecClass: kSecClassGenericPassword, kSecAttrService: "Remote for Stremio", kSecAttrAccount: "key",
    ]

    static func read() -> Data? {
        var found: CFTypeRef?
        let query = item.merging([kSecReturnData: true]) { $1 }
        return SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess ? found as? Data : nil
    }

    /// Readable in the background too, but never in a backup or on another iPhone.
    static func keep(_ key: Data) -> Bool {
        forget()
        let new = item.merging([kSecValueData: key, kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { $1 }
        return SecItemAdd(new as CFDictionary, nil) == errSecSuccess
    }

    static func forget() {
        SecItemDelete(item as CFDictionary)
    }
}
