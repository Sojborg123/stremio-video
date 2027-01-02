import Accessibility
import Network
import SwiftUI

/// The remote itself: what Stremio shows, and what the thumb asks of it.
@MainActor @Observable
final class Remote {
    enum Page { case now, move, library, settings }

    var page = Page.now
    var asked: Pairing?            // a link for another PC than the one in use
    var offered: Item?             // the episode of a notice that was tapped
    private(set) var pc: PC?
    private(set) var playing = Playing()
    var trouble: Trouble? = .looking
    private(set) var home: Home?
    private(set) var starting: Item?   // tapped, and not on the big screen yet
    private(set) var note: String?     // why the last press did nothing
    private(set) var episodes = Episodes.kept { didSet { Episodes.kept = episodes } }

    @ObservationIgnored private var line: Line?
    @ObservationIgnored private var heard = Playing()   // the last state from the PC
    @ObservationIgnored private var foreseen: [String: (command: Command, at: Date)] = [:]
    @ObservationIgnored private var listening: Task<Void, Never>?
    @ObservationIgnored private var queue: Task<Void, Never>?
    @ObservationIgnored private var waiting = 0
    @ObservationIgnored private var round = 0
    @ObservationIgnored private var newest: [String: Int] = [:]
    @ObservationIgnored private var searching: Task<[Item], Error>?
    @ObservationIgnored private var hiding: Task<Void, Never>?
    @ObservationIgnored private var wifi = true
    @ObservationIgnored private let network = NWPathMonitor(prohibitedInterfaceTypes: [.cellular])

    init() {
        if let kept = UserDefaults.standard.data(forKey: "pc"), let pc = try? JSONDecoder().decode(PC.self, from: kept), let key = Keychain.read() {
            self.pc = pc
            line = Line(pc, key: key)
        }
        network.pathUpdateHandler = { path in
            Task { @MainActor [weak self] in self?.changed(wifi: path.status == .satisfied) }
        }
        network.start(queue: .main)
    }

    // MARK: Pairing

    /// From a link. The camera calls `use` itself: whoever scans a code means it.
    func pair(_ link: URL) {
        guard let new = Pairing(link) else { return tell("That code is not for this remote.") }
        if let pc, pc.hosts.allSatisfy({ !new.pc.hosts.contains($0) }) { asked = new } else { use(new) }
    }

    func use(_ new: Pairing) {
        guard Keychain.keep(new.key) else { return tell("The iPhone could not keep the key. Try once more.") }
        stop()
        keep(new.pc)
        line = Line(new.pc, key: new.key)
        (playing, heard, home, starting, trouble, page) = (Playing(), Playing(), nil, nil, .looking, .now)
        foreseen = [:]
        Feel.done()
        start()
    }

    func forget() {
        stop()
        Keychain.forget()
        UserDefaults.standard.removeObject(forKey: "pc")
        episodes = Episodes()
        (pc, line, home) = (nil, nil, nil)
    }

    private func keep(_ pc: PC) {
        self.pc = pc
        UserDefaults.standard.set(try? JSONEncoder().encode(pc), forKey: "pc")
    }

    // MARK: Listening

    func start() {
        guard let line, listening == nil else { return }
        listening = Task { await listen(line) }
    }

    func stop() {
        listening?.cancel()
        listening = nil
    }

    func again() {
        stop()
        start()
    }

    private func changed(wifi: Bool) {
        let before = self.wifi
        self.wifi = wifi
        if before != wifi, listening != nil { again() }
    }

    private func listen(_ line: Line) async {
        while !Task.isCancelled {
            var problem: Error?
            for host in pc?.hosts ?? [] {
                do {
                    let events = try await within(4) { try await line.events(at: host) }
                    problem = nil
                    if var pc, pc.hosts.first != host {
                        pc.hosts = [host] + pc.hosts.filter { $0 != host }
                        keep(pc)
                    }
                    do {
                        for try await state in Line.states(events) { hear(state) }
                    } catch {}   // cut off: ask again at once, and only then say that something is wrong
                    break
                } catch Line.Refused.key {
                    (trouble, listening) = (.forgotten, nil)
                    return
                } catch {
                    problem = error
                }
            }
            if Task.isCancelled { return }
            if let problem, let pc {
                let trouble = await Trouble.find(problem, pc, wifi: wifi)
                if Task.isCancelled { return }
                self.trouble = trouble
            }
            try? await Task.sleep(for: .seconds(problem == nil ? 0.3 : 2.5))
        }
    }

    private func hear(_ state: Playing) {
        let before = heard.screen, back = trouble != nil
        heard = state
        foreseen = foreseen.filter { _, one in
            var same = state
            one.command.foresee(&same, since: state.at)
            return same != state && one.at.timeIntervalSinceNow > -4
        }
        if let item = starting, state.screen == "player", state.video == item.start || state.video == nil && state.id == item.id { starting = nil }
        if before == "page", state.screen == "player", page == .move { page = .now }   // OK on a film: its buttons come by themselves
        show()
        trouble = state.screen == "closed" ? .closed : nil
        // what was watched has moved in Continue watching
        if trouble == nil, back || before == "player" && state.screen == "page" { Task { await refresh() } }
    }

    private func show() {
        var next = heard
        for one in foreseen.values.sorted(by: { $0.at < $1.at }) { one.command.foresee(&next, since: one.at) }
        if next != playing { playing = next }
    }

    // MARK: Asking

    func press(_ command: Command) {
        guard let line, let host = pc?.hosts.first else { return }
        let kind = foresee(command)
        let turn = newest[command.name, default: 0] + 1
        newest[command.name] = turn
        waiting += 1
        // one after the other: two directions must not overtake each other
        queue = Task { [before = queue, then = round] in
            await before?.value
            defer { waiting -= 1 }
            guard then == round, !command.onlyNewest || newest[command.name] == turn else { return }
            do {
                let answer: Answer = try await line.ask("/v1/do", command.body, at: host)
                if answer.ok != true { throw Line.Refused.said(answer.error ?? "Stremio could not do that.") }
            } catch { failed(kind, error) }
        }
    }

    private struct Answer: Decodable { var ok: Bool?; var error: String? }

    /// A finger that stays on a direction. What the PC can't keep up with is left out.
    func again(_ key: Command.Key) {
        if waiting < 2 { press(.key(key)) }
    }

    private func foresee(_ command: Command) -> String? {
        let now = Date()
        var (command, kind) = (command, command.name)
        switch command {
        case .play, .pause: kind = "paused"
        case .seek: kind = "position"
        case .step(let by):
            guard let at = playing.position(at: now) else { return nil }
            (command, kind) = (.seek(min(max(at + by, 0), playing.duration ?? .greatestFiniteMagnitude)), "position")
        case .volume, .mute, .audio, .subs: break
        default: return nil
        }
        foreseen[kind] = (command, now)
        show()
        // after that only what the PC says counts
        Task {
            try? await Task.sleep(for: .seconds(4.1))
            foreseen = foreseen.filter { $0.value.at.timeIntervalSinceNow > -4 }
            show()
        }
        return kind
    }

    private func failed(_ kind: String?, _ error: Error) {
        if let kind { foreseen[kind] = nil }
        show()
        starting = nil
        Feel.failed()
        switch error {
        case Line.Refused.key:
            stop()
            trouble = .forgotten
        case Line.Refused.said(let words): tell(words)
        default:
            round += 1   // what still waits would come too late
            tell("\(pc?.name ?? "The PC") doesn't answer.")
            again()
        }
    }

    /// Plays on the big screen, or only shows the page of the title there.
    func open(_ item: Item, play: Bool = true) {
        let video = play ? item.start : nil
        if video == nil {
            page = .move
            tell("Look at the big screen: the page of \(item.name) is open.")
        } else {
            (starting, page) = (item, .now)
            Task {
                try? await Task.sleep(for: .seconds(25))
                if starting == item { starting = nil }
            }
        }
        press(.open(item, video: video))
    }

    func refresh() async {
        guard let line, let host = pc?.hosts.first else { return }
        if let new: Home = try? await line.ask("/v1/home", at: host) { home = new }
    }

    private struct Found: Decodable { var items: [Item]?; var error: String? }

    /// Stremio's own search. It takes one question after the other, so a new one waits for the last.
    func search(_ words: String) async throws -> [Item] {
        _ = try? await searching?.value
        try Task.checkCancellation()
        guard let line, let host = pc?.hosts.first else { return [] }
        let words = String(words.printable.prefix(100)).addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
        let task = Task {
            let found: Found = try await line.ask("/v1/search?q=\(words)", at: host)
            guard let items = found.items else { throw Line.Refused.said(found.error ?? "Try searching again.") }
            return items
        }
        searching = task
        return try await task.value
    }

    func tell(_ words: String) {
        note = words
        AccessibilityNotification.Announcement(words).post()
        hiding?.cancel()
        hiding = Task {
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { note = nil }
        }
    }

    // MARK: New episodes

    /// Returns false when the iPhone doesn't let this app show notices.
    func follow(_ on: Bool) async -> Bool {
        guard on else {
            episodes.on = false
            return true
        }
        guard await Episodes.mayTell() else { return false }
        episodes.on = true
        episodes.since = .now
        await look(now: true)
        return true
    }

    private struct Followed: Decodable { var series: [Episodes.Series] }

    /// Once an hour is enough, however often the app is opened.
    func look(now: Bool = false) async {
        guard episodes.on else { return }
        Episodes.plan()
        if !now, let looked = episodes.looked, looked.timeIntervalSinceNow > -3600 { return }
        if let line, let host = pc?.hosts.first, let new: Followed = try? await within(5, { try await line.ask("/v1/follow", at: host) }) {
            episodes.series = new.series
        }
        guard let shows = await Episodes.ask(episodes.series.map(\.id)) else { return }
        for notice in episodes.news(in: shows) { await notice.show() }
        episodes.looked = .now
    }
}
