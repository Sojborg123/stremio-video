import XCTest

/// Walks through the whole app with standin/pc.py as the PC, and takes a picture of each page.
final class Walk: XCTestCase {
    private let code = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"

    override func setUp() async throws { try await pc("reset") }

    @MainActor
    func test1Pairing() async throws {
        let app = XCUIApplication()
        app.launch()
        try see(app.staticTexts["Your iPhone is the remote"])
        try await picture("pair")
        app.buttons["Scan the code"].tap()
        try see(app.staticTexts["No camera here"])   // the simulator has none
        app.buttons["Close"].tap()

        app.open(URL(string: "stremio-remote://pair?h=127.0.0.1&i=&p=11480&k=\(code)&n=Living+Room")!)
        try see(app.staticTexts["Nothing is playing"])
        try see(app.buttons["Nordlys Station, 2x04, 1 new episode, 38 percent watched"])
        try await picture("now-nothing")
    }

    @MainActor
    func test2Watching() async throws {
        let app = XCUIApplication()
        app.launch()
        let first = app.buttons["Nordlys Station, 2x04, 1 new episode, 38 percent watched"]
        try see(first)
        first.tap()
        try see(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'Starting on Living Room'")).firstMatch)
        try await picture("now-starting")
        try see(app.buttons["Pause"], 15)
        try await Task.sleep(for: .seconds(3))
        try await picture("now-playing")
        try await expect([["do": "open", "type": "series", "id": "tt9900001", "video": "tt9900001:2:4", "play": true]])

        app.buttons["Pause"].tap()
        try see(app.buttons["Play"])
        app.buttons["Back 10 seconds"].tap()
        app.buttons["Forward 10 seconds"].tap()
        try await picture("now-paused")
        try await expect([["do": "pause"], ["do": "step", "by": -10], ["do": "step", "by": 10]])
        app.buttons["Play"].tap()

        // the picture has to come while the finger is still on the timeline
        let bar = app.otherElements["Position"]
        try await pc("picture?name=now-timeline&after=3")
        bar.coordinate(withNormalizedOffset: CGVector(dx: 0.33, dy: 0.5))
            .press(forDuration: 0.1, thenDragTo: bar.coordinate(withNormalizedOffset: CGVector(dx: 0.72, dy: 0.5)), withVelocity: .slow, thenHoldForDuration: 7)
        let sought = try await asked().last
        XCTAssertEqual(sought?["do"] as? String, "seek")
        XCTAssertEqual(sought?["to"] as? Double ?? 0, 1012 + 0.39 * 3138, accuracy: 60)

        let volume = app.otherElements["Volume"]
        volume.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.5)).press(forDuration: 0.1, thenDragTo: volume.coordinate(withNormalizedOffset: CGVector(dx: 0.4, dy: 0.5)))
        let level = try await asked().last
        XCTAssertEqual(level?["do"] as? String, "volume")
        XCTAssertEqual(level?["to"] as? Double ?? 0, 40, accuracy: 4)

        app.buttons["Subtitles"].tap()
        try see(app.buttons["Danish"])
        try await Task.sleep(for: .seconds(1))
        try await picture("now-subtitles")
        app.buttons["Danish"].tap()
        try await Task.sleep(for: .seconds(1))
        try await pc("state", ["position": 40, "skip": "Skip intro"])
        try see(app.buttons["Skip intro"])
        try await picture("now-skip")
        app.buttons["Skip intro"].tap()
        app.buttons["Next episode, 2x05 · Thaw"].tap()
        try see(app.staticTexts["Nordlys Station, 2x05 · Thaw"].firstMatch, 8)
        try await expect([["do": "subs", "id": "5"], ["do": "skip"], ["do": "next"]])

        try await pc("state", ["buffering": true])
        try await Task.sleep(for: .seconds(1))
        try await picture("now-loading")
        app.buttons["Stop"].tap()
        try see(app.staticTexts["Nothing is playing"])
    }

    @MainActor
    func test3Film() async throws {
        let app = XCUIApplication()
        app.launch()
        try see(app.staticTexts["Nothing is playing"])
        app.buttons["The Glass Tide, 2024, 71 percent watched"].tap()
        try see(app.buttons["Pause"], 15)
        try await Task.sleep(for: .seconds(3))
        try await picture("now-film")
        XCTAssertFalse(app.buttons["Next episode"].exists)
    }

    @MainActor
    func test4Moving() async throws {
        let app = XCUIApplication()
        app.launch()
        app.tabBars.buttons["Move"].tap()
        try see(app.buttons["OK"])
        try await picture("move")
        for side in ["Up", "Right", "OK"] { app.buttons[side].tap() }
        app.buttons["Back"].tap()
        app.buttons["Home"].tap()
        try await expect(["up", "right", "enter", "back", "home"].map { ["do": "key", "key": $0] })

        // staying on a side goes on and on
        app.buttons["Down"].press(forDuration: 1.5)
        let held = try await asked()
        XCTAssertGreaterThan(held.count, 3)
        XCTAssertTrue(held.allSatisfy { $0["key"] as? String == "down" })

        // and ends when iOS takes the finger away
        try await pc("interrupt")
        app.buttons["Down"].press(forDuration: 6)
        app.activate()
        try see(app.buttons["Keyboard"])
        let before = try await asked()
        XCTAssertGreaterThan(before.count, 3)
        try await expect([])

        app.buttons["Keyboard"].tap()
        let tip = app.buttons["Continue"]   // the keyboard explains itself once
        if tip.waitForExistence(timeout: 3) { tip.tap() }
        app.textFields.firstMatch.typeText("dune")
        try await Task.sleep(for: .seconds(1))
        try await picture("move-typing")
        let typed = try await asked().last
        XCTAssertEqual(typed as NSDictionary?, ["do": "type", "text": "dune"])
        app.textFields.firstMatch.typeText("\n")
        try await expect([["do": "key", "key": "enter"]])
        try see(app.buttons["Keyboard"])

        // OK on a film: its buttons come by themselves
        try await pc("state", ["screen": "player", "title": "Saltwind", "position": 10, "duration": 5400, "paused": false])
        try see(app.buttons["Pause"])
    }

    @MainActor
    func test5Library() async throws {
        let app = XCUIApplication()
        app.launch()
        app.tabBars.buttons["Library"].tap()
        try see(app.buttons["Orbit of Ash, 2026"])
        try await Task.sleep(for: .seconds(1))
        try await picture("library")
        app.textFields.firstMatch.tap()
        app.textFields.firstMatch.typeText("night")
        try see(app.buttons["Midnight Ferry, 2024"])
        try await Task.sleep(for: .seconds(1))
        try await picture("library-search")
        app.buttons["Clear"].tap()
        app.textFields.firstMatch.typeText("xyz")
        try see(app.staticTexts["No results were found"])
        try await picture("library-search-nothing")
        app.buttons["Clear"].tap()
        app.textFields.firstMatch.typeText("salt")
        app.buttons["Saltwind, 2021"].tap()
        try see(app.buttons["Pause"], 15)

        // a slip of the thumb must not throw out what is on
        app.tabBars.buttons["Library"].tap()
        app.buttons["Clear"].tap()   // what was found is still there
        app.buttons["Nordlys Station, 2x04, 1 new episode, 38 percent watched"].tap()
        try see(app.alerts.firstMatch)
        try await picture("library-instead")
        app.alerts.buttons["Cancel"].tap()
    }

    @MainActor
    func test6Settings() async throws {
        let app = XCUIApplication()
        app.launch()
        app.tabBars.buttons["Settings"].tap()
        try see(app.staticTexts["Living Room"])
        app.switches["New episodes"].switches.firstMatch.tap()
        let phone = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let question = phone.alerts.firstMatch
        if question.waitForExistence(timeout: 5) { question.buttons["Allow"].tap() }
        try await Task.sleep(for: .seconds(2))
        try await picture("settings")

        // a notice, tapped while the app is closed
        app.terminate()
        try await pc("notice")
        let notice = phone.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS 'Nordlys Station'")).firstMatch
        try see(notice)
        try await picture("notice")
        notice.tap()
        XCTAssert(app.wait(for: .runningForeground, timeout: 15))
        try see(app.alerts["Nordlys Station"], 15)
        try await picture("notice-tapped")
        app.alerts.buttons["Play"].tap()
        try see(app.buttons["Pause"], 15)
        try await expect([["do": "open", "type": "series", "id": "tt9900001", "video": "tt9900001:2:5", "play": true]])
    }

    @MainActor
    func test7LargeText() async throws {
        let app = XCUIApplication()
        app.launchArguments = ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityL"]
        app.launch()
        try see(app.staticTexts["Nothing is playing"])
        try await Task.sleep(for: .seconds(1))
        try await picture("large-nothing")
        app.buttons["Nordlys Station, 2x04, 1 new episode, 38 percent watched"].tap()
        try see(app.buttons["Pause"], 15)
        try await pc("state", ["position": 40, "skip": "Skip intro"])
        try await Task.sleep(for: .seconds(1))
        try await picture("large-playing")
        for page in ["Move", "Library", "Settings"] {
            app.tabBars.buttons[page].tap()
            try await Task.sleep(for: .seconds(1))
            try await picture("large-" + page.lowercased())
        }
    }

    @MainActor
    func test8Trouble() async throws {
        let app = XCUIApplication()
        app.launch()
        try see(app.staticTexts["Nothing is playing"])
        try await pc("state", ["screen": "closed"])
        try see(app.staticTexts["Stremio is closed"])
        try await picture("trouble-closed")
        try await pc("state", ["screen": "page"])
        try see(app.staticTexts["Nothing is playing"])
        try await pc("forget")
        try see(app.staticTexts["Pair again"])
        try await picture("trouble-forgotten")
        try await pc("reset")

        // a link for another PC asks first
        app.open(URL(string: "stremio-remote://pair?h=10.99.99.99&i=&p=11480&k=\(code)&n=Bedroom")!)
        try see(app.alerts["Another PC"])
        try await picture("pair-another")
        app.alerts.buttons["Use Bedroom"].tap()
        try see(app.staticTexts["Connecting to Bedroom"])
        try await Task.sleep(for: .seconds(1))
        try await picture("trouble-connecting")
        XCUIDevice.shared.press(.home)
        try await Task.sleep(for: .seconds(2))
        try await picture("home-screen")
    }

    // MARK: Hands

    /// Takes a picture of what was there instead.
    override func record(_ issue: XCTIssue) {
        if let line = issue.sourceCodeContext.location?.lineNumber {
            _ = try? Data(contentsOf: URL(string: "http://127.0.0.1:11480/test/picture?name=failed-\(line)")!)
        }
        super.record(issue)
    }

    @MainActor
    private func see(_ element: XCUIElement, _ seconds: Double = 10, line: UInt = #line) throws {
        if element.waitForExistence(timeout: seconds) { return }
        XCTFail("not there: \(element)", line: line)
        throw CancellationError()
    }

    private func picture(_ name: String) async throws { try await pc("picture?name=" + name) }

    /// What the app has asked the PC for since the last time.
    private func asked() async throws -> [[String: Any]] {
        try await Task.sleep(for: .milliseconds(600))
        return try JSONSerialization.jsonObject(with: await pc("log")) as? [[String: Any]] ?? []
    }

    private func expect(_ wanted: [[String: Any]], line: UInt = #line) async throws {
        let got = try await asked()
        XCTAssertEqual(got as NSArray, wanted as NSArray, line: line)
    }

    @discardableResult
    private func pc(_ path: String, _ body: [String: Any]? = nil) async throws -> Data {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:11480/test/" + path)!)
        if let body { (request.httpMethod, request.httpBody) = ("POST", try JSONSerialization.data(withJSONObject: body)) }
        return try await URLSession.shared.data(for: request).0
    }
}
