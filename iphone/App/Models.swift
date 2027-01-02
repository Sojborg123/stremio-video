import Foundation

/// What Stremio shows right now, as the PC tells it. What it doesn't know is missing.
struct Playing: Decodable, Equatable {
    struct Track: Decodable, Equatable, Identifiable { var id, name: String; var on: Bool }
    struct Chapter: Decodable, Equatable { var at: Double; var name: String }
    struct Next: Decodable, Equatable { var title: String? }

    var screen = "page"   // "player", "page" or "closed"
    var paused, buffering, muted: Bool?
    var position, duration, speed, volume: Double?
    var title, subtitle, type, id, video, picture, poster, logo, skip: String?
    var audio, subs: [Track]?
    var next: Next?
    var chapters: [Chapter]?

    /// When `position` was right. The PC tells it only now and then, in between the iPhone counts on.
    var at = Date()

    enum CodingKeys: CodingKey {
        case screen, paused, buffering, muted, position, duration, speed, volume, title, subtitle, type, id, video
        case picture, poster, logo, skip, audio, subs, next, chapters
    }

    func position(at now: Date) -> Double? {
        guard let position else { return nil }
        let runs = paused != true && buffering != true
        let moved = position + (runs ? max(0, now.timeIntervalSince(at)) * (speed ?? 1) : 0)
        return min(max(moved, 0), duration ?? .greatestFiniteMagnitude)
    }

    func chapter(at position: Double) -> Chapter? {
        chapters?.last { $0.at <= position + 0.01 }
    }
}

/// A film or series in a list.
struct Item: Decodable, Equatable {
    var type, id, name: String
    var poster, year, video, label: String?
    var progress: Double?
    var new: Int?

    var key: String { type + id }

    /// What plays when it is tapped: where the owner was, the film, or the first episode of a series nobody has started.
    var start: String? {
        if let video { return video }
        if type == "movie" { return id }
        return id.hasPrefix("tt") ? id + ":1:1" : nil
    }
}

struct Home: Decodable, Equatable {
    var `continue`: [Item] = []
    var library: [Item] = []
}

/// Everything the remote can ask of Stremio.
enum Command: Equatable {
    enum Key: String { case up, down, left, right, enter, back, home }

    case play, pause, next, skip, stop, fullscreen
    case seek(Double), step(Double), volume(Double), mute(Bool), audio(String), subs(String)
    case key(Key), type(String), open(Item, video: String?)

    var body: [String: Any] {
        switch self {
        case .play, .pause, .next, .skip, .stop, .fullscreen: ["do": name]
        case .seek(let to): ["do": name, "to": to.rounded()]
        case .step(let by): ["do": name, "by": by]
        case .volume(let to): ["do": name, "to": to.rounded()]
        case .mute(let on): ["do": name, "on": on]
        case .audio(let id), .subs(let id): ["do": name, "id": id]
        case .key(let key): ["do": name, "key": key.rawValue]
        case .type(let text): ["do": name, "text": text]
        case .open(let item, nil): ["do": name, "type": item.type, "id": item.id]
        case .open(let item, let video?): ["do": name, "type": item.type, "id": item.id, "video": video, "play": true]
        }
    }

    var name: String {
        switch self {
        case .play: "play"
        case .pause: "pause"
        case .next: "next"
        case .skip: "skip"
        case .stop: "stop"
        case .fullscreen: "fullscreen"
        case .seek: "seek"
        case .step: "step"
        case .volume: "volume"
        case .mute: "mute"
        case .audio: "audio"
        case .subs: "subs"
        case .key: "key"
        case .type: "type"
        case .open: "open"
        }
    }

    /// While a finger drags or types, only the newest value is worth sending.
    var onlyNewest: Bool {
        switch self {
        case .seek, .volume, .type: true
        default: false
        }
    }

    /// What the screen shows at once, before Stremio has answered. Nothing for what can't be foreseen.
    func foresee(_ playing: inout Playing, since: Date) {
        switch self {
        case .play, .pause:
            playing.position = playing.position(at: since)
            playing.at = since
            playing.paused = self == .pause
        case .seek(let to):
            playing.position = to
            playing.at = since
        case .volume(let to): playing.volume = to
        case .mute(let on): playing.muted = on
        case .audio(let id): playing.audio = playing.audio?.map { .init(id: $0.id, name: $0.name, on: $0.id == id) }
        case .subs(let id): playing.subs = playing.subs?.map { .init(id: $0.id, name: $0.name, on: $0.id == id) }
        default: break
        }
    }
}

extension String {
    /// Without what the PC doesn't take in a text: line breaks and signs that can't be seen.
    var printable: String {
        String(String.UnicodeScalarView(unicodeScalars.compactMap { sign -> Unicode.Scalar? in
            switch sign.properties.generalCategory {
            case .spaceSeparator: " "
            case .control, .format, .surrogate, .privateUse, .unassigned, .lineSeparator, .paragraphSeparator: nil
            default: sign
            }
        }))
    }
}
