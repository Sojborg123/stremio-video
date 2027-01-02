import SwiftUI

/// What is on the big screen, and everything to do with it.
struct NowView: View {
    @Environment(Remote.self) private var remote

    var body: some View {
        ZStack {
            Night()
            if let trouble = remote.trouble {
                TroubleView(trouble: trouble)
            } else if let item = remote.starting {
                Starting(item: item)
            } else if remote.playing.screen == "player" {
                Player()
            } else {
                Quiet()
            }
        }
        .animation(.easeInOut(duration: 0.25), value: remote.starting)
        .animation(.easeInOut(duration: 0.25), value: remote.playing.screen)
    }
}

/// Tapped on the phone, and not on the big screen yet.
private struct Starting: View {
    @Environment(Remote.self) private var remote
    let item: Item

    var body: some View {
        VStack(spacing: 12) {
            Color.surface
                .aspectRatio(1 / 1.464, contentMode: .fit)
                .frame(maxWidth: 160)
                .overlay { Picture(address: item.poster, width: 140) { Color.clear } }
                .clipShape(.rect(cornerRadius: 12))
                .padding(.bottom, 12)
            Text(item.name).font(.strong(22, .title2)).foregroundStyle(Color.words)
            if let label = item.label { Text(label).font(.medium(16)).foregroundStyle(Color.quiet) }
            Arc().frame(width: 36, height: 36).padding(.top, 20)
            Text("Starting on \(remote.pc?.name ?? "the big screen")").font(.medium(15, .subheadline)).foregroundStyle(Color.quiet)
        }
        .multilineTextAlignment(.center)
        .padding(32)
        .accessibilityElement(children: .combine)
    }
}

/// Nothing plays: what the owner was watching is one tap away.
private struct Quiet: View {
    @Environment(Remote.self) private var remote

    var body: some View {
        let items = Array((remote.home?.continue ?? []).prefix(12))
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Nothing is playing").font(.strong(28, .title)).foregroundStyle(Color.words)
                    Text(items.isEmpty ? "Choose something in your library." : "Go on where you stopped.")
                        .font(.medium(16)).foregroundStyle(Color.quiet)
                }
                .padding(.top, 20)
                if items.isEmpty {
                    Pill(words: "Library", icon: "library") { remote.page = .library }.padding(.top, 12)
                } else {
                    Posters(items: items)
                }
            }
            .padding(.horizontal, 20)
            .padding(.bottom, 24)
        }
        .refreshable { await remote.refresh() }
    }
}

private struct Player: View {
    @Environment(Remote.self) private var remote
    @State private var drag: Double?      // where the finger on the timeline is, in seconds
    @State private var choosing: Tracks.Kind?
    @Environment(\.dynamicTypeSize) private var letters

    var body: some View {
        GeometryReader { box in
            let short = box.size.height < 640
            let all = VStack(spacing: 0) {
                hero.frame(minHeight: letters.isAccessibilitySize ? 240 : 0, maxHeight: box.size.width * 1.1).layoutPriority(1)
                VStack(spacing: short ? 8 : 16) {
                    SeekBar(drag: $drag)
                    Transport(size: short ? 92 : 112)
                    VolumeBar()
                    HStack(spacing: 10) {
                        extra("Subtitles", "subtitles", enabled: (playing.subs?.count ?? 0) > 1) { choosing = .subs }
                        extra("Audio", "audio-tracks", enabled: (playing.audio?.count ?? 0) > 1) { choosing = .audio }
                        if playing.type != "movie" { extra("Next", "next", enabled: playing.next != nil, spoken: next) { remote.press(.next) } }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.bottom, short ? 10 : 20)
            }
            if letters.isAccessibilitySize {
                ScrollView { all.frame(minHeight: box.size.height) }
            } else {
                all
            }
        }
        .sheet(item: $choosing) { Tracks(kind: $0) }
    }

    private var playing: Playing { remote.playing }
    private var next: String { ["Next episode", playing.next?.title].compactMap { $0 }.joined(separator: ", ") }

    private var hero: some View {
        Color.clear
            .overlay {
                Picture(address: playing.picture ?? playing.poster) { Color.clear }
            }
            .clipped()
            .overlay {
                LinearGradient(stops: [.init(color: .black.opacity(0.45), location: 0), .init(color: .clear, location: 0.3)], startPoint: .top, endPoint: .bottom)
            }
            .mask {
                LinearGradient(stops: [.init(color: .black, location: 0.45), .init(color: .black.opacity(0.35), location: 0.75), .init(color: .clear, location: 1)], startPoint: .top, endPoint: .bottom)
            }
            .ignoresSafeArea(edges: .top)
            .accessibilityHidden(true)
            .overlay(alignment: .topTrailing) {
                HStack(spacing: 10) {
                    small("Full screen", "maximize") { remote.press(.fullscreen) }
                    small("Stop", "close") { remote.press(.stop) }
                }
                .padding(.trailing, 20)
                .padding(.top, 8)
                .opacity(drag == nil ? 1 : 0)
            }
            .overlay(alignment: .bottom) {
                Group {
                    if let drag { target(drag) } else { titles }
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 12)
            }
            .animation(.easeOut(duration: 0.15), value: drag == nil)
    }

    private var titles: some View {
        let row = letters.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(alignment: .bottom, spacing: 12))
        return row {
            VStack(alignment: .leading, spacing: 8) {
                Picture(address: playing.logo, mode: .fit) {
                    Text(playing.title ?? "Loading").font(.strong(26, .title)).foregroundStyle(Color.words).lineLimit(2).minimumScaleFactor(0.7)
                }
                .frame(maxWidth: 210, maxHeight: 72, alignment: .bottomLeading)
                .fixedSize(horizontal: false, vertical: true)
                .shadow(color: .black.opacity(0.5), radius: 8)
                if let subtitle = playing.subtitle {
                    Text(subtitle).font(.medium(16)).foregroundStyle(Color.words.opacity(0.8)).lineLimit(2)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel([playing.title, playing.subtitle].compactMap { $0 }.joined(separator: ", "))
            .accessibilityAddTraits(.isHeader)
            .frame(maxWidth: .infinity, alignment: .leading)
            if let skip = playing.skip {
                Button { remote.press(.skip) } label: {
                    HStack(spacing: 8) {
                        Icon("skip-forward", 22)
                        Text(skip).font(.strong(16)).lineLimit(1).fixedSize()
                    }
                    .foregroundStyle(Color.words)
                    .padding(.horizontal, 18)
                    .frame(minHeight: 54)
                    .background(.ultraThinMaterial, in: .capsule)
                    .background(Color.chosen.opacity(0.55), in: .capsule)
                }
                .buttonStyle(Press())
                .transition(.scale(scale: 0.9).combined(with: .opacity))
            }
        }
        .animation(.snappy, value: playing.skip)
    }

    /// Large, so that it can be read with the phone in the lap.
    private func target(_ at: Double) -> some View {
        VStack(spacing: 2) {
            Text(SeekBar.clock(at)).font(.strong(46, .largeTitle)).monospacedDigit().foregroundStyle(.white)
            Text(playing.chapter(at: at)?.name ?? " ").font(.medium(16)).foregroundStyle(Color.words.opacity(0.8)).lineLimit(1)
        }
        .shadow(color: .black.opacity(0.6), radius: 10)
        .frame(maxWidth: .infinity)
    }

    private func small(_ name: String, _ icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Icon(icon, 20).foregroundStyle(.white).frame(width: 46, height: 46).background(.black.opacity(0.45), in: .circle)
        }
        .buttonStyle(Press(scale: 0.9))
        .accessibilityLabel(name)
    }

    private func extra(_ name: String, _ icon: String, enabled: Bool, spoken: String? = nil, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 5) {
                Icon(icon, 24)
                Text(name).font(.medium(13, .footnote)).lineLimit(1).minimumScaleFactor(0.5)
            }
            .foregroundStyle(Color.words)
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, minHeight: 62)
            .background(Color.surface, in: .rect(cornerRadius: 16))
            .opacity(enabled ? 1 : 0.35)
        }
        .buttonStyle(Press())
        .disabled(!enabled)
        .accessibilityLabel(spoken ?? name)
    }
}

/// Ten seconds back, play or pause, ten seconds on: each a third of the width, so that the thumb finds it in the dark.
private struct Transport: View {
    @Environment(Remote.self) private var remote
    let size: CGFloat

    var body: some View {
        let paused = remote.playing.paused == true
        HStack(spacing: 0) {
            side("Back 10 seconds", "10-back", -10)
            Button { remote.press(paused ? .play : .pause) } label: {
                Icon(paused ? "play" : "pause", size * 0.48)
                    .foregroundStyle(.white)
                    .contentTransition(.opacity)
                    .frame(width: size, height: size)
                    .background(paused ? Color.go : .white.opacity(0.14), in: .circle)
                    .overlay { if waits { Arc().padding(-5) } }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .buttonStyle(Press(scale: 0.93))
            .accessibilityLabel(paused ? "Play" : "Pause")
            .accessibilityValue(waits ? "Loading" : "")
            side("Forward 10 seconds", "10-forward", 10)
        }
        .frame(minHeight: size + 8, maxHeight: 170)
    }

    private var waits: Bool { remote.playing.buffering == true || remote.playing.duration == nil }

    private func side(_ name: String, _ icon: String, _ by: Double) -> some View {
        Button { remote.press(.step(by)) } label: {
            Icon(icon, size / 2).foregroundStyle(Color.words).frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .buttonStyle(Press(scale: 0.9))
        .accessibilityLabel(name)
    }
}

/// Drag from anywhere on it: the film moves with the finger and doesn't jump to it. Further up the steps get smaller.
private struct SeekBar: View {
    @Environment(Remote.self) private var remote
    @Binding var drag: Double?
    @State private var x: CGFloat = 0
    @AppStorage("right") private var right = 0   // length, what is left, or the time it ends, as in Stremio's player

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { time in
            let at = drag ?? remote.playing.position(at: time.date) ?? 0
            let length = remote.playing.duration ?? 0
            VStack(spacing: 2) {
                GeometryReader { box in
                    let part = length > 0 ? at / length : 0
                    track(part, box.size, length)
                        .contentShape(.rect)
                        .gesture(DragGesture(minimumDistance: 2).onChanged { move($0, box.size.width, length, at) }.onEnded { _ in end() })
                }
                .frame(height: 40)
                .accessibilityElement()
                .accessibilityLabel("Position")
                .accessibilityValue("\(Self.spoken(at)) of \(Self.spoken(length))")
                .accessibilityAdjustableAction { remote.press(.step($0 == .increment ? 30 : -30)) }
                HStack {
                    Text(Self.clock(at))
                    Spacer()
                    Button { right = (right + 1) % 3 } label: {
                        Text(ending(at, length, time.date)).frame(minWidth: 90, minHeight: 30, alignment: .trailing)
                    }
                    .buttonStyle(Press(scale: 1))
                    .accessibilityHint("Changes between length, time left and end")
                }
                .font(.medium(14, .footnote))
                .monospacedDigit()
                .foregroundStyle(Color.quiet)
            }
            .opacity(length > 0 ? 1 : 0.35)
            .disabled(length <= 0)
        }
    }

    private func track(_ part: Double, _ size: CGSize, _ length: Double) -> some View {
        let done = size.width * part
        return ZStack(alignment: .leading) {
            Capsule().fill(.white.opacity(0.18)).frame(height: 7)
            Capsule().fill(Color.chosen).frame(width: max(7, done), height: 7)
            ForEach(Array((remote.playing.chapters ?? []).dropFirst().enumerated()), id: \.offset) { _, chapter in
                if length > 0 { Rectangle().fill(Color(0x14122A)).frame(width: 2.5, height: 7).offset(x: size.width * chapter.at / length) }
            }
            Circle().fill(Color.chosen)
                .overlay { Circle().strokeBorder(.white.opacity(0.9), lineWidth: drag == nil ? 3 : 4) }
                .frame(width: drag == nil ? 22 : 32, height: drag == nil ? 22 : 32)
                .position(x: done, y: size.height / 2)
        }
        .frame(height: size.height)
        .animation(.snappy(duration: 0.15), value: drag == nil)
    }

    private func move(_ move: DragGesture.Value, _ width: CGFloat, _ length: Double, _ at: Double) {
        if drag == nil { (drag, x) = (at, move.startLocation.x) }
        guard let before = drag else { return }
        let away = max(0, -move.location.y)
        let after = min(max(before + (move.location.x - x) / width * length / (1 + away / 40), 0), length)
        if remote.playing.chapter(at: before) != remote.playing.chapter(at: after) { Feel.tick() }
        (drag, x) = (after, move.location.x)
    }

    private func end() {
        guard let to = drag else { return }
        remote.press(.seek(to))
        Feel.press()
        drag = nil
    }

    private func ending(_ at: Double, _ length: Double, _ now: Date) -> String {
        switch right {
        case 1: "-" + Self.clock(length - at)
        case 2: "Ends at " + now.addingTimeInterval((length - at) / (remote.playing.speed ?? 1)).formatted(date: .omitted, time: .shortened)
        default: Self.clock(length)
        }
    }

    static func clock(_ seconds: Double) -> String {
        let all = Int(max(0, seconds))
        return String(format: "%02d:%02d:%02d", all / 3600, all / 60 % 60, all % 60)
    }

    private static func spoken(_ seconds: Double) -> String {
        Duration.seconds(Int(seconds)).formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide))
    }
}

/// Drag from anywhere on it: louder or quieter from where it is, never a jump to full volume.
private struct VolumeBar: View {
    @Environment(Remote.self) private var remote
    @State private var drag: Double?
    @State private var x: CGFloat = 0

    var body: some View {
        let muted = remote.playing.muted == true
        let level = drag ?? min(remote.playing.volume ?? 0, 100)
        HStack(spacing: 4) {
            Button { remote.press(.mute(!muted)) } label: {
                Icon(muted || level == 0 ? "volume-mute" : level < 30 ? "volume-low" : level < 70 ? "volume-medium" : "volume-high", 28)
                    .foregroundStyle(muted ? Color.danger : Color.words)
                    .frame(width: 52, height: 52)
            }
            .buttonStyle(Press(scale: 0.9))
            .accessibilityLabel(muted ? "Unmute" : "Mute")
            GeometryReader { box in
                ZStack(alignment: .leading) {
                    Capsule().fill(.white.opacity(0.18))
                    Capsule().fill(.white.opacity(muted ? 0.3 : 0.9)).frame(width: box.size.width * level / 100)
                }
                .frame(height: drag == nil ? 7 : 14)
                .clipShape(.capsule)
                .frame(maxHeight: .infinity)
                .contentShape(.rect)
                .gesture(DragGesture(minimumDistance: 2).onChanged { move($0, box.size.width) }.onEnded { _ in drag = nil })
                .animation(.snappy(duration: 0.15), value: drag == nil)
            }
            .frame(height: 52)
            .padding(.trailing, 6)
            .accessibilityElement()
            .accessibilityLabel("Volume")
            .accessibilityValue("\(Int(level)) percent")
            .accessibilityAdjustableAction { set($0 == .increment ? level + 5 : level - 5) }
        }
    }

    private func move(_ move: DragGesture.Value, _ width: CGFloat) {
        if drag == nil {
            (drag, x) = (min(remote.playing.volume ?? 0, 100), move.startLocation.x)
            if remote.playing.muted == true { remote.press(.mute(false)) }
        }
        guard let before = drag else { return }
        let after = min(max(before + (move.location.x - x) / width * 100, 0), 100)
        (drag, x) = (after, move.location.x)
        if Int(before) != Int(after) { set(after) }
        if Int(before / 5) != Int(after / 5) { Feel.tick() }
    }

    private func set(_ level: Double) { remote.press(.volume(min(max(level, 0), 100))) }
}

/// Subtitles or sound of what is on.
struct Tracks: View {
    enum Kind: String, Identifiable {
        case subs = "Subtitles", audio = "Audio"
        var id: Self { self }
    }

    @Environment(Remote.self) private var remote
    @Environment(\.dismiss) private var dismiss
    let kind: Kind

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 4) {
                Text(kind.rawValue).font(.strong(22, .title2)).foregroundStyle(Color.words)
                    .padding(.horizontal, 16).padding(.top, 28).padding(.bottom, 10)
                    .accessibilityAddTraits(.isHeader)
                ForEach((kind == .subs ? remote.playing.subs : remote.playing.audio) ?? []) { track in
                    Button {
                        remote.press(kind == .subs ? .subs(track.id) : .audio(track.id))
                        dismiss()
                    } label: {
                        HStack {
                            Text(track.name).font(.medium(17)).foregroundStyle(Color.words.opacity(track.on ? 1 : 0.8)).multilineTextAlignment(.leading)
                            Spacer(minLength: 12)
                            if track.on { Circle().fill(Color.go).frame(width: 9, height: 9) }
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 8)
                        .frame(minHeight: 58)
                        .background(track.on ? Color.surface : .clear, in: .rect(cornerRadius: 12))
                    }
                    .buttonStyle(Press(scale: 0.98))
                    .accessibilityAddTraits(track.on ? .isSelected : [])
                }
            }
            .padding(.horizontal, 12)
            .padding(.bottom, 20)
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(32)
        .presentationBackground(Color.sheet)
    }
}
