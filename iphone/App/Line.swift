import Foundation
import Network

/// The way to the PC: signs every request, and sets its clock right when the PC asks for it.
@MainActor
final class Line {
    enum Refused: Error, Equatable {
        case key            // this iPhone has to be paired again
        case said(String)   // the PC's own words
    }

    let pc: PC
    private let signer: Signer
    private let session: URLSession
    private var ahead = 0   // seconds the PC's clock is ahead of this one

    init(_ pc: PC, key: Data, setup: URLSessionConfiguration = .ephemeral) {
        self.pc = pc
        signer = Signer(key: key)
        setup.allowsCellularAccess = false   // the PC is at home
        setup.httpCookieStorage = nil
        setup.urlCache = nil
        session = URLSession(configuration: setup)
    }

    func ask<Answer: Decodable>(_ path: String, _ body: [String: Any]? = nil, at host: String) async throws -> Answer {
        let body = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        // the PC itself waits up to six seconds for Stremio
        let (data, _) = try await answered { try await session.data(for: request(path, body, at: host, patience: 9)) } rest: { $0 }
        return try JSONDecoder().decode(Answer.self, from: data)
    }

    /// Stays open. The PC sends at least a sign of life every 15 seconds.
    func events(at host: String) async throws -> URLSession.AsyncBytes {
        let (events, _) = try await answered { try await session.bytes(for: request("/v1/events", nil, at: host, patience: 20)) } rest: { bytes in
            var data = Data()
            for try await byte in bytes where data.count < 4096 { data.append(byte) }
            return data
        }
        return events
    }

    private func request(_ path: String, _ body: Data?, at host: String, patience: TimeInterval) throws -> URLRequest {
        guard let url = URL(string: "http://\(host):\(pc.port)\(path)") else { throw URLError(.badURL) }
        var request = URLRequest(url: url, timeoutInterval: patience)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.httpBody = body
        let time = Int(Date().timeIntervalSince1970) + ahead
        let nonce = (0..<16).map { _ in String(format: "%02x", UInt8.random(in: 0...255)) }.joined()
        request.setValue(String(time), forHTTPHeaderField: "X-Time")
        request.setValue(nonce, forHTTPHeaderField: "X-Nonce")
        request.setValue(signer.sign(request.httpMethod!, path, time: time, nonce: nonce, body: body ?? Data()), forHTTPHeaderField: "X-Sign")
        return request
    }

    private struct No: Decodable { var error: String?; var now: Int? }

    /// Sends, and once more with a new signature when the PC didn't take the first one.
    private func answered<Body>(_ send: () async throws -> (Body, URLResponse), rest: (Body) async throws -> Data) async throws -> (Body, URLResponse) {
        for last in [false, true] {
            let (body, response) = try await send()
            let status = (response as? HTTPURLResponse)?.statusCode
            if status == 200 { return (body, response) }
            let no = try? JSONDecoder().decode(No.self, from: await rest(body))
            guard status == 401 else { throw Refused.said(no?.error ?? "Stremio could not do that.") }
            if let now = no?.now { ahead = now - Int(Date().timeIntervalSince1970) }
            if last { throw no?.error == "time" ? Refused.said("The clocks of this iPhone and the PC don't agree.") : Refused.key }
        }
        throw URLError(.unknown)
    }

    /// Each state as it comes in.
    nonisolated static func states(_ bytes: URLSession.AsyncBytes) -> AsyncThrowingStream<Playing, Error> {
        AsyncThrowingStream { out in
            let reading = Task.detached {
                var events = Events()
                do {
                    for try await byte in bytes {
                        if let event = events.take(byte), let state = try? JSONDecoder().decode(Playing.self, from: event) { out.yield(state) }
                    }
                    out.finish()
                } catch { out.finish(throwing: error) }
            }
            out.onTermination = { _ in reading.cancel() }
        }
    }
}

/// Puts the events of a stream together: "data:" lines up to an empty line.
struct Events {
    private var line: [UInt8] = []
    private var event: [UInt8] = []

    mutating func take(_ byte: UInt8) -> Data? {
        guard byte == UInt8(ascii: "\n") else {
            if byte != UInt8(ascii: "\r"), line.count < 1 << 20 { line.append(byte) }
            return nil
        }
        defer { line.removeAll(keepingCapacity: true) }
        if line.starts(with: "data:".utf8) { event += line.dropFirst(5) }
        guard line.isEmpty, !event.isEmpty else { return nil }
        defer { event = [] }
        return Data(event)
    }
}

/// Why there is nothing to control right now.
enum Trouble: Equatable {
    case looking, noWifi, otherWifi, notAllowed, off, closed, forgotten

    /// Asks iOS and the network why the PC could not be reached.
    static func find(_ error: Error, _ pc: PC, wifi: Bool) async -> Trouble {
        if error is Line.Refused { return .closed }
        if !wifi { return .noWifi }
        if await isForbidden(pc) { return .notAllowed }
        // somebody is there, but Stremio isn't (the system's own number for "connection refused")
        if (error as NSError).userInfo["_kCFStreamErrorCodeKey"] as? Int == Int(ECONNREFUSED) { return .closed }
        return isElsewhere(pc) ? .otherWifi : .off
    }

    /// iOS tells only a connection of this kind that the owner has not allowed the home network (Apple's TN3179).
    private static func isForbidden(_ pc: PC) async -> Bool {
        let host = pc.hosts.first { IPv4Address($0) != nil } ?? pc.hosts[0]
        let connection = NWConnection(host: .init(host), port: .init(integerLiteral: UInt16(pc.port)), using: .tcp)
        defer { connection.cancel() }
        connection.start(queue: .main)
        for _ in 0..<8 {
            try? await Task.sleep(for: .milliseconds(100))
            if connection.currentPath?.unsatisfiedReason == .localNetworkDenied { return true }
            if case .waiting(.dns(-65570)) = connection.state { return true }   // kDNSServiceErr_PolicyDenied
            if case .waiting(.posix(_)) = connection.state { return false }
        }
        return false
    }

    /// True when this iPhone has addresses, and none is in the network of the PC.
    private static func isElsewhere(_ pc: PC) -> Bool {
        guard let there = pc.hosts.lazy.compactMap({ IPv4Address($0) }).first else { return false }
        var list: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&list) == 0 else { return false }
        defer { freeifaddrs(list) }
        var mine: [(address: UInt32, mask: UInt32)] = []
        var next = list
        while let one = next?.pointee {
            next = one.ifa_next
            // pdp_ip… is the mobile network
            guard let address = one.ifa_addr, let mask = one.ifa_netmask, address.pointee.sa_family == UInt8(AF_INET),
                  !String(cString: one.ifa_name).hasPrefix("pdp_ip") else { continue }
            mine.append((number(address), number(mask)))
        }
        return !isNear(there.rawValue.reduce(0) { $0 << 8 | UInt32($1) }, mine)
    }

    private static func number(_ address: UnsafeMutablePointer<sockaddr>) -> UInt32 {
        address.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { UInt32(bigEndian: $0.pointee.sin_addr.s_addr) }
    }

    static func isNear(_ there: UInt32, _ mine: [(address: UInt32, mask: UInt32)]) -> Bool {
        mine.contains { $0.address & $0.mask == there & $0.mask }
    }
}

/// Gives up when the first answer takes too long. URLSession alone can't tell "never answers" from "says nothing for a while".
func within<Value: Sendable>(_ seconds: Double, _ work: @escaping @MainActor () async throws -> Value) async throws -> Value {
    try await withThrowingTaskGroup(of: Value.self) { group in
        group.addTask { try await work() }
        group.addTask {
            try await Task.sleep(for: .seconds(seconds))
            throw URLError(.timedOut)
        }
        defer { group.cancelAll() }
        return try await group.next()!
    }
}
