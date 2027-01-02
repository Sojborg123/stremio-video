import XCTest
@testable import StremioRemote

/// Which episodes get a notice.
final class EpisodesTests: XCTestCase {
    private let answer = Data("""
        {"metasDetailed":[null,{"id":"tt9900001","name":"Nordlys Station","videos":[
        {"id":"tt9900001:0:4","name":"Behind the scenes","season":0,"number":4,"released":"2027-01-01T12:00:00.000Z"},
        {"id":"tt9900001:2:3","name":"Old","season":2,"number":3,"released":"2026-12-25T20:00:00.000Z"},
        {"id":"tt9900001:2:4","name":"Signal","season":2,"number":4,"released":"2027-01-01T20:00:00.000Z"},
        {"strange":true},
        {"id":"tt9900001:2:5","name":"Thaw","season":2,"number":5,"released":"2027-01-08T20:00:00.000Z"},
        {"id":"tt9900001:2:6","name":"North","season":2,"number":6,"released":"2027-01-08T20:45:00.000Z"}]}]}
        """.utf8)

    private func day(_ text: String) -> Date { Episodes.date(text)! }

    func testEachNewEpisodeIsToldOnce() {
        let shows = Episodes.shows(in: answer)
        XCTAssertEqual(shows.count, 1)
        var episodes = Episodes()
        episodes.since = day("2026-12-30T08:00:00Z")
        episodes.series = [.init(id: "tt9900001", name: "Nordlys Station", last: "2026-12-25T20:00:00.000Z"), .init(id: "tt9900002", name: "Hollow Pines")]

        XCTAssertEqual(episodes.news(in: shows, now: day("2027-01-01T19:00:00Z")), [], "not out yet")
        let first = episodes.news(in: shows, now: day("2027-01-02T09:00:00Z"))
        XCTAssertEqual(first.map(\.text), ["2x04 · Signal"])
        XCTAssertEqual(first.first?.video, "tt9900001:2:4")
        XCTAssertEqual(episodes.news(in: shows, now: day("2027-01-03T09:00:00Z")), [], "told already")
        XCTAssertEqual(episodes.news(in: shows, now: day("2027-01-09T09:00:00Z")).map(\.text), ["2 new episodes, from 2x05"])
    }

    func testWhatThePCKnowsIsNotToldAgain() {
        var episodes = Episodes()
        episodes.since = day("2026-12-30T08:00:00Z")
        episodes.series = [.init(id: "tt9900001", name: "Nordlys Station", last: "2027-01-01T20:00:00Z")]
        XCTAssertEqual(episodes.news(in: Episodes.shows(in: answer), now: day("2027-01-02T09:00:00Z")), [])
    }

    func testNoticeHasItsPosterAlsoWhenThatIsWebP() async throws {
        let poster = FileManager.default.temporaryDirectory.appending(path: "poster")
        try XCTUnwrap(Data(base64Encoded: "UklGRk4AAABXRUJQVlA4IEIAAACQBACdASo8AFoAP3G412S0ryunIWgCkC4JaQDWOK+wM/FX90M3AzcDOhGEHwAA/hMf6lb9dFElUbCINwpcMOgAAAA=")).write(to: poster)
        let notice = Notice(series: .init(id: "tt9900001", name: "Nordlys Station", poster: poster.absoluteString), video: "tt9900001:2:4", label: "2x04", text: "2x04 · Signal")
        let content = await notice.content()
        XCTAssertEqual(content.attachments.count, 1)
    }
}
