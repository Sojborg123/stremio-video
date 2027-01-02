import SwiftUI

/// Why there is nothing to control, and what helps.
struct TroubleView: View {
    @Environment(Remote.self) private var remote
    @Environment(\.openURL) private var openURL
    @State private var scanning = false
    let trouble: Trouble

    var body: some View {
        let name = remote.pc?.name ?? "the PC"
        ScrollView {
            VStack(spacing: 14) {
                if trouble == .looking {
                    Arc(width: 5).frame(width: 64, height: 64).padding(.bottom, 14)
                } else {
                    Icon(says(name).icon, 72).foregroundStyle(Color.quiet).padding(.bottom, 8)
                }
                Text(says(name).title).font(.strong(24, .title2)).foregroundStyle(Color.words)
                Text(says(name).help).font(.medium(17)).foregroundStyle(Color.quiet).lineSpacing(3)
            }
            .multilineTextAlignment(.center)
            .frame(maxWidth: 400)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 32)
            .padding(.top, 110)
            .padding(.bottom, 24)
        }
        .scrollBounceBehavior(.basedOnSize)
        .safeAreaInset(edge: .bottom) {
            Group {
                switch trouble {
                case .looking: EmptyView()
                case .notAllowed: Pill(words: "Open Settings", icon: "settings") { openURL(URL(string: UIApplication.openSettingsURLString)!) }
                case .forgotten: Pill(words: "Scan the code", icon: "link") { scanning = true }
                default: Pill(words: "Try again", color: .surface) { remote.again() }
                }
            }
            .frame(maxWidth: 400)
            .padding(.horizontal, 32)
            .padding(.bottom, 24)
        }
        .fullScreenCover(isPresented: $scanning) { Scanner() }
    }

    private func says(_ name: String) -> (icon: String, title: String, help: String) {
        switch trouble {
        case .looking: ("", "Connecting to \(name)", "If the iPhone asks about devices in your network, tap Allow.")
        case .noWifi: ("network", "No Wi-Fi", "Connect this iPhone to the same Wi-Fi as \(name).")
        case .otherWifi: ("network", "Another network", "This iPhone and \(name) are not in the same network. Use the same Wi-Fi for both.")
        case .notAllowed: ("lock", "Local network is off", "Turn on Local Network for this app in the iPhone's settings. Without it the remote can't reach Stremio.")
        case .off: ("cloud-off", "\(name) doesn't answer", "Turn the PC on or wake it, and open Stremio. Phone remote has to be on in Stremio's settings.")
        case .closed: ("device-tv", "Stremio is closed", "Open Stremio on \(name). The remote comes back by itself.")
        case .forgotten: ("link", "Pair again", "\(name) has a new code. You find it in Stremio's settings, under Remote control.")
        }
    }
}
