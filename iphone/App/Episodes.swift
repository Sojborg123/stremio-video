import BackgroundTasks
import Foundation
import UIKit
import UserNotifications

/// New episodes of the series in the library. The iPhone looks by itself, so the PC can be off.
struct Episodes: Codable, Equatable {
    /// A series as the PC names it. `last` is the release of the newest episode the PC knows.
    struct Series: Codable, Equatable { var id, name: String; var poster, last: String? }

    var on = false
    var since = Date.distantPast      // nothing older than the moment it was turned on
    var series: [Series] = []
    var told: [String: Date] = [:]    // the newest episode of each series that was in a notice
    var looked: Date?

    static var kept: Episodes {
        get { UserDefaults.standard.data(forKey: "episodes").flatMap { try? JSONDecoder().decode(Self.self, from: $0) } ?? Self() }
        set { UserDefaults.standard.set(try? JSONEncoder().encode(newValue), forKey: "episodes") }
    }

    /// What came out since the PC, the last notice or the switch. Remembers what it gives back.
    mutating func news(in shows: [Show], now: Date = .now) -> [Notice] {
        var news: [Notice] = []
        for show in shows {
            guard let one = series.first(where: { $0.id == show.id }) else { continue }
            let known = max(since, told[one.id] ?? since, Self.date(one.last) ?? since)
            let new = (show.videos ?? []).compactMap(\.value).compactMap { video in
                Self.date(video.released).map { (video: video, out: $0) }
            }.filter { $0.video.season != 0 && $0.out > known && $0.out <= now }.sorted { $0.out < $1.out }
            guard let first = new.first?.video, let last = new.last else { continue }
            told[one.id] = last.out
            let words = new.count == 1 ? [first.label, first.name] : ["\(new.count) new episodes, from \(first.label)"]
            news.append(Notice(series: one, video: first.id, label: first.label, text: words.compactMap { $0 }.joined(separator: " · ")))
        }
        return news
    }

    /// Dates come with and without thousandths of a second.
    static func date(_ text: String?) -> Date? {
        guard let text else { return nil }
        return ISO8601DateFormatter().date(from: text.replacingOccurrences(of: #"\.\d+"#, with: "", options: .regularExpression))
    }

    // MARK: Cinemeta

    struct Show: Decodable {
        struct Video: Decodable {
            var id: String
            var name, released: String?
            var season, number: Int?
            var label: String { "\(season ?? 1)x" + String(format: "%02d", number ?? 0) }
        }

        var id: String
        var videos: [Maybe<Video>]?
    }

    /// One strange entry must not cost the others.
    struct Maybe<Value: Decodable>: Decodable {
        let value: Value?
        init(from decoder: Decoder) { value = try? Value(from: decoder) }
    }

    static func shows(in answer: Data) -> [Show] {
        struct Answer: Decodable { var metasDetailed: [Maybe<Show>] }
        return (try? JSONDecoder().decode(Answer.self, from: answer))?.metasDetailed.compactMap(\.value) ?? []
    }

    /// The newest episodes of up to 100 series at once, the way Stremio itself asks for them. Nil without the internet.
    static func ask(_ ids: [String]) async -> [Show]? {
        let ids = ids.filter { $0.range(of: #"^tt\d+$"#, options: .regularExpression) != nil }
        var shows: [Show] = []
        for start in stride(from: 0, to: ids.count, by: 100) {
            let some = ids[start..<min(start + 100, ids.count)].joined(separator: ",")
            guard let url = URL(string: "https://v3-cinemeta.strem.io/catalog/series/last-videos/lastVideosIds=\(some).json"),
                  let (data, _) = try? await URLSession.shared.data(from: url) else { return nil }
            shows += Self.shows(in: data)
        }
        return shows
    }

    // MARK: iOS

    static let task = "io.github.sojborg123.stremioremote.episodes"

    /// iOS decides when, and whether at all.
    static func plan() {
        let next = BGAppRefreshTaskRequest(identifier: task)
        next.earliestBeginDate = Date(timeIntervalSinceNow: 2 * 3600)
        try? BGTaskScheduler.shared.submit(next)
    }

    static func mayTell() async -> Bool {
        (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])) ?? false
    }
}

struct Notice: Equatable {
    var series: Episodes.Series
    var video, label, text: String

    func show() async {
        try? await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: video, content: await content(), trigger: nil))
    }

    func content() async -> UNNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = series.name
        content.body = text
        content.sound = .default
        content.threadIdentifier = series.id
        content.userInfo = ["id": series.id, "name": series.name, "video": video, "label": label, "poster": series.poster ?? ""]
        // some of Stremio's posters are WebP, which a notice doesn't take
        if let poster = series.poster.flatMap(URL.init), let (data, _) = try? await URLSession.shared.data(from: poster),
           let jpeg = UIImage(data: data)?.jpegData(compressionQuality: 0.9) {
            let file = FileManager.default.temporaryDirectory.appending(path: series.id + ".jpg")
            if (try? jpeg.write(to: file)) != nil, let picture = try? UNNotificationAttachment(identifier: "", url: file) { content.attachments = [picture] }
        }
        return content
    }
}

extension Item {
    /// From a notice that was tapped.
    init?(notice: [AnyHashable: Any]) {
        guard let id = notice["id"] as? String, let name = notice["name"] as? String, let video = notice["video"] as? String else { return nil }
        self.init(type: "series", id: id, name: name, poster: notice["poster"] as? String, video: video, label: notice["label"] as? String)
    }
}
