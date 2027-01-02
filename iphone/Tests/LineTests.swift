import CryptoKit
import XCTest
@testable import StremioRemote

/// The line to the PC. Key and signatures are the ones that the PC's own tests use.
@MainActor
final class LineTests: XCTestCase {
    private let key = Data(0..<32)

    func testSignatures() {
        let signer = Signer(key: key)
        XCTAssertEqual(signer.sign("GET", "/v1/events", time: 1_767_370_000, nonce: "00112233445566778899aabbccddee00"),
                       "96294059614f64435130288d534a102b336badfff8367ca241c1ad9599491ec8")
        XCTAssertEqual(signer.sign("GET", "/v1/search?q=bl%C3%A5%20m%C3%A5ne%20%26%20ice", time: 1_767_370_001, nonce: "00112233445566778899aabbccddee01"),
                       "3332d7e085c6f2ac874629ed5dd83c3f7d7e0aecd73194b0a4f16b9f1b04f6d3")
        XCTAssertEqual(signer.sign("POST", "/v1/do", time: 1_767_370_002, nonce: "00112233445566778899aabbccddee02", body: Data(#"{"do":"pause"}"#.utf8)),
                       "701510ffa881043fc8ca26f189ac189f7f63383e815a40899fd7662ac7a31dc3")
        XCTAssertEqual(signer.sign("POST", "/v1/do", time: 1_767_370_003, nonce: "00112233445566778899aabbccddee03", body: Data(#"{"do":"type","text":"Héj 🌙"}"#.utf8)),
                       "cd4036e18be7839632d42a697485fc97d579a381e7d8db779c0d656131d277c1")
    }

    func testLink() throws {
        let code = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        func read(_ text: String) -> Pairing? { URL(string: text).flatMap(Pairing.init) }

        let pairing = try XCTUnwrap(read("stremio-remote://pair?h=Living-Room.local&i=192.168.1.20&p=11480&k=\(code)&n=Living+Room+%26+S%C3%B8n"))
        XCTAssertEqual(pairing.pc, PC(name: "Living Room & Søn", hosts: ["Living-Room.local", "192.168.1.20"], port: 11480))
        XCTAssertEqual(pairing.key, key)
        XCTAssertEqual(read("stremio-remote://pair?h=PC.local&i=&p=11480&k=\(code)&n=PC")?.pc.hosts, ["PC.local"])

        XCTAssertNil(read("stremio-remote://pair?h=evil.example.com&i=8.8.8.8&p=11480&k=\(code)&n=PC"), "not at home")
        XCTAssertNil(read("stremio-remote://pair?h=PC.local&i=&p=11480&k=AAECAwQF&n=PC"), "half a key")
        XCTAssertNil(read("stremio-remote://pair?h=PC.local&i=&p=0&k=\(code)&n=PC"), "no port")
        XCTAssertNil(read("https://pair?h=PC.local&i=&p=11480&k=\(code)&n=PC"), "another link")
    }

    func testClockIsSetRightOnce() async throws {
        let line = connect(to: key)
        let home: Home = try await line.ask("/v1/home", at: "127.0.0.1")
        XCTAssertEqual(home.library.first?.name, "Saltwind")
        XCTAssertEqual(OtherClock.nonces.count, 2, "refused once, then right")
        let _: Home = try await line.ask("/v1/do", ["do": "pause"], at: "127.0.0.1")
        XCTAssertEqual(OtherClock.nonces.count, 3, "the clock is known now")
        XCTAssertEqual(Set(OtherClock.nonces).count, 3, "every nonce once")
    }

    func testWrongKeyHasToBePairedAgain() async {
        let line = connect(to: Data(1..<33))
        do {
            let _: Home = try await line.ask("/v1/home", at: "127.0.0.1")
            XCTFail("taken")
        } catch { XCTAssertEqual(error as? Line.Refused, .key) }
    }

    private func connect(to key: Data) -> Line {
        (OtherClock.key, OtherClock.nonces) = (key, [])
        let setup = URLSessionConfiguration.ephemeral
        setup.protocolClasses = [OtherClock.self]
        return Line(PC(name: "PC", hosts: ["127.0.0.1"], port: 11480), key: self.key, setup: setup)
    }

    func testEvents() throws {
        var events = Events()
        let sent = ":\n\ndata: {\"screen\":\"page\",\"volume\":80}\n\n:\n\ndata: {\"screen\":\"player\",\r\ndata: \"position\":12.5,\"title\":\"Blå måne\",\"next\":{}}\r\n\r\n\ndata: {\"scr"
        let heard = try sent.utf8.compactMap { events.take($0) }.map { try JSONDecoder().decode(Playing.self, from: $0) }
        XCTAssertEqual(heard.map(\.screen), ["page", "player"])
        XCTAssertEqual(heard.last?.title, "Blå måne")
        XCTAssertEqual(heard.last?.position, 12.5)
        XCTAssertNotNil(heard.last?.next)
    }

    func testPositionCountsOn() throws {
        var playing = Playing()
        (playing.position, playing.duration, playing.speed) = (100, 200, 1.5)
        XCTAssertEqual(try XCTUnwrap(playing.position(at: playing.at + 10)), 115, accuracy: 0.01)
        XCTAssertEqual(playing.position(at: playing.at + 1000), 200, "not past the end")
        playing.paused = true
        XCTAssertEqual(playing.position(at: playing.at + 10), 100)
    }

    func testTypedTextIsClean() {
        XCTAssertEqual("Héj\u{00A0}🌙\n\u{200B}du".printable, "Héj 🌙du")
    }

    /// Nobody answers there, but iOS itself must not be what refuses plain HTTP at home.
    func testIOSLetsItTalkAtHome() async {
        for host in ["Nobody-Here.local", "192.168.253.253", "10.253.253.253"] {
            do { _ = try await URLSession.shared.data(for: URLRequest(url: URL(string: "http://\(host):11480/")!, timeoutInterval: 2)) } catch {
                XCTAssertNotEqual((error as? URLError)?.code, .appTransportSecurityRequiresSecureConnection, host)
            }
        }
    }

    func testNetworks() {
        func at(_ text: String) -> UInt32 { text.split(separator: ".").reduce(0) { $0 << 8 | UInt32($1)! } }
        let mine = [(address: at("192.168.1.35"), mask: at("255.255.255.0"))]
        XCTAssertTrue(Trouble.isNear(at("192.168.1.20"), mine))
        XCTAssertFalse(Trouble.isNear(at("192.168.2.20"), mine))
    }
}

/// A PC whose clock is a quarter of an hour ahead.
private final class OtherClock: URLProtocol {
    static var key = Data()
    static var nonces: [String] = []

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let now = Int(Date().timeIntervalSince1970) + 900
        let time = Int(request.value(forHTTPHeaderField: "X-Time") ?? "") ?? 0, nonce = request.value(forHTTPHeaderField: "X-Nonce") ?? ""
        Self.nonces.append(nonce)
        let right = Signer(key: Self.key).sign(request.httpMethod!, request.url!.path(), time: time, nonce: nonce, body: body)
        let (status, answer) = switch true {
        case request.value(forHTTPHeaderField: "X-Sign") != right: (401, #"{"error":"key"}"#)
        case abs(now - time) > 120: (401, #"{"error":"time","now":\#(now)}"#)
        default: (200, #"{"continue":[],"library":[{"type":"movie","id":"tt9900006","name":"Saltwind"}]}"#)
        }
        client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(answer.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    /// URLSession hands the body over as a stream here.
    private var body: Data {
        guard let stream = request.httpBodyStream else { return request.httpBody ?? Data() }
        stream.open()
        defer { stream.close() }
        var data = Data(), part = [UInt8](repeating: 0, count: 1024)
        while case let count = stream.read(&part, maxLength: part.count), count > 0 { data += part[..<count] }
        return data
    }
}
