import SwiftUI

// Stremio's colours, letters and shapes, as its own style sheets have them.

extension Color {
    init(_ hex: UInt32) {
        self.init(red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
    }

    static let chosen = Color(0x7B5BF5)
    static let go = Color(0x22B365)
    static let danger = Color(0xE5484D)
    static let sheet = Color(0x0F0D20)
    static let words = Color.white.opacity(0.9)
    static let quiet = Color.white.opacity(0.62)
    static let surface = Color.white.opacity(0.09)
}

extension Font {
    static func medium(_ size: CGFloat, _ style: TextStyle = .body) -> Font { .custom("PlusJakartaSans-Medium", size: size, relativeTo: style) }
    static func strong(_ size: CGFloat, _ style: TextStyle = .body) -> Font { .custom("PlusJakartaSans-SemiBold", size: size, relativeTo: style) }
}

struct Night: View {
    var body: some View {
        LinearGradient(colors: [Color(0x0C0B11), Color(0x1A173E)], startPoint: .bottomLeading, endPoint: .topTrailing).ignoresSafeArea()
    }
}

/// One of Stremio's icons.
struct Icon: View {
    let name: String
    var size: CGFloat = 24

    init(_ name: String, _ size: CGFloat = 24) { (self.name, self.size) = (name, size) }

    var body: some View {
        Image(name).resizable().scaledToFit().frame(width: size, height: size).accessibilityHidden(true)
    }
}

/// Every button: gives in a little, and can be felt the moment the thumb is on it.
struct Press: ButtonStyle {
    var scale = 0.95

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .contentShape(.rect)
            .scaleEffect(configuration.isPressed ? scale : 1)
            .animation(.easeOut(duration: 0.1), value: configuration.isPressed)
            .onChange(of: configuration.isPressed) { _, pressed in if pressed { Feel.press() } }
    }
}

/// Stremio's pill, for the one thing to do on a page.
struct Pill: View {
    let words: String
    var icon: String?
    var color = Color.go
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 10) {
                if let icon { Icon(icon, 22) }
                Text(words).font(.strong(17))
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 24)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(color, in: .capsule)
        }
        .buttonStyle(Press())
    }
}

/// Purple and turning, as in Stremio's player.
struct Arc: View {
    var width: CGFloat = 4
    @State private var turns = false

    var body: some View {
        Circle()
            .trim(from: 0, to: 0.28)
            .stroke(Color.chosen, style: StrokeStyle(lineWidth: width, lineCap: .round))
            .rotationEffect(.degrees(turns ? 360 : 0))
            .onAppear { withAnimation(.linear(duration: 0.9).repeatForever(autoreverses: false)) { turns = true } }
            .accessibilityHidden(true)
    }
}

/// What the thumb feels.
@MainActor
enum Feel {
    private static let knock = UIImpactFeedbackGenerator(style: .medium)
    private static let notch = UISelectionFeedbackGenerator()
    private static let word = UINotificationFeedbackGenerator()

    static func press() {
        knock.impactOccurred()
        knock.prepare()
    }

    static func tick() {
        notch.selectionChanged()
        notch.prepare()
    }

    static func done() { word.notificationOccurred(.success) }
    static func failed() { word.notificationOccurred(.error) }
}

/// Follows a finger. `gone` comes in the end, also when iOS takes the finger away (a call, the swipe home): SwiftUI doesn't tell `onEnded` then.
struct Finger: ViewModifier {
    var after: CGFloat = 2   // points it has to move first
    let moved: (DragGesture.Value) -> Void
    let lifted: (DragGesture.Value) -> Void
    let gone: () -> Void
    @GestureState private var down = false

    func body(content: Content) -> some View {
        content
            .gesture(DragGesture(minimumDistance: after).updating($down) { _, down, _ in down = true }.onChanged(moved).onEnded { lifted($0); gone() })
            .onChange(of: down) { if !down { gone() } }
    }
}

/// A picture from the internet. Once loaded it stays at hand, so that lists don't blink.
struct Picture<Empty: View>: View {
    let address: String?
    var width: CGFloat?            // in points, when a smaller copy is enough
    var mode = ContentMode.fill
    @ViewBuilder var empty: () -> Empty
    @State private var loaded: (address: String, image: UIImage)?

    var body: some View {
        ZStack {
            if let image = address.flatMap({ loaded?.address == $0 ? loaded?.image : Pictures.kept($0) }) {
                Image(uiImage: image).resizable().aspectRatio(contentMode: mode).transition(.opacity)
            } else {
                empty()
            }
        }
        .animation(.easeOut(duration: 0.25), value: loaded?.address)
        .task(id: address) {
            guard let address, let image = await Pictures.load(address, width: width) else { return }
            loaded = (address, image)
        }
    }
}

@MainActor
enum Pictures {
    private static let all: NSCache<NSString, UIImage> = {
        let all = NSCache<NSString, UIImage>()
        all.totalCostLimit = 120 << 20
        return all
    }()

    static func kept(_ address: String) -> UIImage? { all.object(forKey: address as NSString) }

    static func load(_ address: String, width: CGFloat?) async -> UIImage? {
        if let image = kept(address) { return image }
        guard let url = URL(string: address), let (data, _) = try? await URLSession.shared.data(from: url), let full = UIImage(data: data), full.size.width > 0 else { return nil }
        let image: UIImage?
        if let width {
            let wide = width * UIScreen.main.scale
            image = await full.byPreparingThumbnail(ofSize: CGSize(width: wide, height: wide * full.size.height / full.size.width))
        } else {
            image = await full.byPreparingForDisplay()
        }
        guard let image else { return nil }
        all.setObject(image, forKey: address as NSString, cost: Int(image.size.width * image.size.height * image.scale * image.scale * 4))
        return image
    }
}

/// A title as Stremio shows it in its rows: how far it was watched at the bottom, new episodes at the top.
struct Poster: View {
    let item: Item

    var body: some View {
        VStack(spacing: 4) {
            Color.surface
                .aspectRatio(1 / 1.464, contentMode: .fit)
                .overlay {
                    Picture(address: item.poster, width: 140) {
                        Icon(item.type == "series" ? "series" : "movies", 36).foregroundStyle(Color.quiet.opacity(0.5))
                    }
                }
                .overlay(alignment: .bottom) { if let progress = item.progress { watched(progress) } }
                .clipShape(.rect(cornerRadius: 12))
                .overlay(alignment: .topTrailing) { if let new = item.new, new > 0 { badge(new) } }
                .padding(.bottom, 4)
            Text(item.name)
                .font(.strong(13, .footnote))
                .foregroundStyle(Color.words)
                .lineLimit(2)
            if let more = item.label ?? item.year {
                Text(more).font(.medium(12, .caption)).foregroundStyle(Color.quiet).lineLimit(1)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity, alignment: .top)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private func watched(_ part: Double) -> some View {
        GeometryReader { box in
            Capsule().fill(.white.opacity(0.35))
                .overlay(alignment: .leading) { Capsule().fill(.white).frame(width: max(5, box.size.width * min(part, 1))) }
        }
        .frame(height: 5)
        .padding(.horizontal, 10)
        .padding(.vertical, 10)
        .background(LinearGradient(colors: [.clear, .black.opacity(0.5)], startPoint: .top, endPoint: .bottom))
    }

    private func badge(_ new: Int) -> some View {
        Text("+\(new)")
            .font(.strong(13, .footnote))
            .foregroundStyle(.white)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .background(Color.chosen, in: .capsule)
            .padding(6)
    }

    private var spoken: String {
        [item.name, item.label ?? item.year, item.new.map { $0 == 1 ? "1 new episode" : "\($0) new episodes" }, item.progress.map { "\(Int(($0 * 100).rounded())) percent watched" }]
            .compactMap { $0 }.joined(separator: ", ")
    }
}

/// Titles side by side. A tap plays, a long press asks.
struct Posters: View {
    @Environment(Remote.self) private var remote
    let items: [Item]
    @State private var asking: Item?

    var body: some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12, alignment: .top), count: 3), spacing: 18) {
            ForEach(items, id: \.key) { item in
                Button { play(item) } label: { Poster(item: item) }
                    .buttonStyle(Press())
                    .contextMenu {
                        Button("Play", image: .play) { play(item) }
                        Button("Show in Stremio", image: .deviceTv) { remote.open(item, play: false) }
                    }
            }
        }
        .alert("Play \(asking?.name ?? "")?", isPresented: Binding(presenting: $asking), presenting: asking) { item in
            Button("Play") { remote.open(item) }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("\(remote.playing.title ?? "What is on now") stops. Stremio remembers where you were.")
        }
    }

    /// What is on is not thrown out by a slip of the thumb.
    private func play(_ item: Item) {
        if remote.playing.screen == "player", remote.trouble == nil { asking = item } else { remote.open(item) }
    }
}
