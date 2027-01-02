import SwiftUI

/// Moves through Stremio's pages like a controller: tap a side, swipe, or stay on it. The middle is OK.
struct MoveView: View {
    @Environment(Remote.self) private var remote
    @State private var typing = false

    var body: some View {
        ZStack {
            Night()
            if let trouble = remote.trouble {
                TroubleView(trouble: trouble)
            } else {
                VStack(spacing: 20) {
                    Spacer(minLength: 0)
                    Pad().frame(maxWidth: 420).layoutPriority(1)
                    Spacer(minLength: 0).frame(maxHeight: 48)   // on a tall iPhone the thumb reaches no higher
                    if !typing {
                        HStack(spacing: 10) {
                            key("Back", "chevron-back") { remote.press(.key(.back)) }
                            key("Home", "home") { remote.press(.key(.home)) }
                            key("Keyboard", "keyboard") { typing = true }
                        }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
                .safeAreaInset(edge: .bottom) { if typing { Typing(open: $typing) } }
            }
        }
    }

    private func key(_ name: String, _ icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 6) {
                Icon(icon, 26)
                Text(name).font(.medium(13, .footnote)).lineLimit(1).minimumScaleFactor(0.5)
            }
            .foregroundStyle(Color.words)
            .padding(.horizontal, 8)
            .frame(maxWidth: .infinity, minHeight: 76)
            .background(Color.surface, in: .rect(cornerRadius: 18))
        }
        .buttonStyle(Press())
    }
}

private struct Pad: View {
    @Environment(Remote.self) private var remote
    @State private var finger: CGPoint?
    @State private var last: CGPoint = .zero       // where the last step of a swipe was made
    @State private var swiped = false
    @State private var held: Task<Void, Never>?

    var body: some View {
        GeometryReader { box in
            let size = min(box.size.width, box.size.height)
            ZStack {
                Circle().fill(Color.surface)
                if let finger {
                    Circle()
                        .fill(RadialGradient(colors: [Color.chosen.opacity(0.75), .clear], center: .center, startRadius: 0, endRadius: size * 0.3))
                        .frame(width: size * 0.6, height: size * 0.6)
                        .position(finger)
                        .transition(.opacity)
                }
                Circle().fill(.white.opacity(0.1)).frame(width: size * 0.36, height: size * 0.36)
                side(.enter, "OK", size) { Text("OK").font(.strong(22, .title3)) }
                side(.up, "Up", size) { Icon("chevron-up", 34) }.offset(y: -size * 0.35)
                side(.down, "Down", size) { Icon("chevron-down", 34) }.offset(y: size * 0.35)
                side(.left, "Left", size) { Icon("chevron-back", 34) }.offset(x: -size * 0.35)
                side(.right, "Right", size) { Icon("chevron-forward", 34) }.offset(x: size * 0.35)
            }
            .frame(width: size, height: size)
            .clipShape(.circle)
            .contentShape(.circle)
            .gesture(DragGesture(minimumDistance: 0).onChanged { touch($0, size) }.onEnded { lift($0, size) })
            .position(x: box.size.width / 2, y: box.size.height / 2)
            .animation(.easeOut(duration: 0.2), value: finger == nil)
        }
        .aspectRatio(1, contentMode: .fit)
        .onDisappear { held?.cancel() }
    }

    /// For the eye only a sign, for VoiceOver a button.
    private func side(_ key: Command.Key, _ name: String, _ size: CGFloat, @ViewBuilder _ sign: () -> some View) -> some View {
        sign()
            .foregroundStyle(Color.words)
            .frame(width: size * 0.3, height: size * 0.3)
            .accessibilityElement()
            .accessibilityLabel(name)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { remote.press(.key(key)) }
    }

    private func touch(_ move: DragGesture.Value, _ size: CGFloat) {
        if finger == nil {
            (last, swiped) = (move.startLocation, false)
            Feel.press()
            let key = place(move.startLocation, size)
            // staying on a side goes on and on
            held = Task {
                guard key != .enter else { return }
                try? await Task.sleep(for: .milliseconds(420))
                while !Task.isCancelled {
                    swiped = true   // the lifted finger must not add one more
                    remote.again(key)
                    Feel.tick()
                    try? await Task.sleep(for: .milliseconds(170))
                }
            }
        }
        finger = move.location
        let (x, y) = (move.location.x - last.x, move.location.y - last.y)
        guard max(abs(x), abs(y)) > (swiped ? 46 : 30) else { return }
        held?.cancel()
        (last, swiped) = (move.location, true)
        remote.press(.key(abs(x) > abs(y) ? (x > 0 ? .right : .left) : (y > 0 ? .down : .up)))
        Feel.tick()
    }

    private func lift(_ move: DragGesture.Value, _ size: CGFloat) {
        held?.cancel()
        if !swiped { remote.press(.key(place(move.startLocation, size))) }
        finger = nil
    }

    private func place(_ point: CGPoint, _ size: CGFloat) -> Command.Key {
        let (x, y) = (point.x - size / 2, point.y - size / 2)
        if hypot(x, y) < size * 0.19 { return .enter }
        return abs(x) > abs(y) ? (x > 0 ? .right : .left) : (y > 0 ? .down : .up)
    }
}

/// What is typed here stands in the text field on the big screen right away.
private struct Typing: View {
    @Environment(Remote.self) private var remote
    @Binding var open: Bool
    @State private var words = ""
    @FocusState private var focus: Bool

    var body: some View {
        HStack(spacing: 10) {
            TextField("", text: $words, prompt: Text("Type in Stremio").foregroundStyle(Color.quiet))
                .font(.medium(17))
                .foregroundStyle(Color.words)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .submitLabel(.go)
                .focused($focus)
                .onSubmit {
                    if !words.isEmpty { remote.press(.key(.enter)) }   // sends off a search
                    open = false
                }
                .padding(.horizontal, 20)
                .frame(minHeight: 52)
                .background(Color.surface, in: .capsule)
            Button { open = false } label: {
                Icon("close", 22).foregroundStyle(Color.words).frame(width: 52, height: 52).background(Color.surface, in: .circle)
            }
            .buttonStyle(Press(scale: 0.9))
            .accessibilityLabel("Close")
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
        .onAppear { focus = true }
        .onChange(of: words) {
            let text = String(words.printable.prefix(256))
            if !text.isEmpty { remote.press(.type(text)) }   // the PC takes no empty text
        }
    }
}
