import SwiftUI
import XCTest
@testable import StremioRemote

/// Pictures of what the simulator can't run into by itself: no Wi-Fi, another network, no permission, a PC that is off, a camera that is off.
@MainActor
final class Looks: XCTestCase {
    func testTroubles() async throws {
        let remote = Remote()
        let code = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        remote.use(try XCTUnwrap(Pairing(URL(string: "stremio-remote://pair?h=Living-Room.local&i=&p=9&k=\(code)&n=Living+Room")!)))
        remote.stop()
        defer { remote.forget() }
        for (name, trouble) in [("trouble-off", Trouble.off), ("trouble-no-wifi", .noWifi), ("trouble-other-wifi", .otherWifi), ("trouble-not-allowed", .notAllowed)] {
            remote.trouble = trouble
            try await picture(Main().environment(remote), name)
        }
        try await picture(Scanner(camera: .refused).environment(remote), "scan-camera-off")
    }

    private func picture(_ view: some View, _ name: String) async throws {
        var scene: UIWindowScene?
        for _ in 0..<50 where scene == nil {
            scene = UIApplication.shared.connectedScenes.first as? UIWindowScene
            try await Task.sleep(for: .milliseconds(100))
        }
        let window = UIWindow(windowScene: try XCTUnwrap(scene))
        window.rootViewController = UIHostingController(rootView: view)
        window.windowLevel = .alert
        window.makeKeyAndVisible()
        defer { window.isHidden = true }
        try await Task.sleep(for: .seconds(2))
        guard (try? await URLSession.shared.data(from: URL(string: "http://127.0.0.1:11480/test/picture?name=\(name)")!)) != nil else {
            throw XCTSkip("standin/pc.py is not running")
        }
    }
}
