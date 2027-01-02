import SwiftUI

struct SettingsView: View {
    @Environment(Remote.self) private var remote
    @Environment(\.openURL) private var openURL
    @State private var scanning = false
    @State private var forgetting = false
    @State private var refused = false

    var body: some View {
        Form {
            Section {
                HStack(spacing: 14) {
                    Icon("device-tv", 28).foregroundStyle(Color.words)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(remote.pc?.name ?? "").font(.strong(18)).foregroundStyle(Color.words)
                        HStack(spacing: 7) {
                            Circle().fill(remote.trouble == nil ? Color.go : Color.quiet).frame(width: 8, height: 8)
                            Text(state).font(.medium(15, .subheadline)).foregroundStyle(Color.quiet)
                        }
                    }
                }
                .padding(.vertical, 6)
                .accessibilityElement(children: .combine)
                row("Pair again") { scanning = true }
                row("Forget this PC", Color.danger) { forgetting = true }
            } header: { header("Your PC") }
            .listRowBackground(Color.surface)

            Section {
                Toggle(isOn: Binding { remote.episodes.on } set: { on in Task { refused = await !remote.follow(on) } }) {
                    Text("New episodes").font(.medium(17)).foregroundStyle(Color.words)
                }
                .tint(.go)
                .frame(minHeight: 36)
                if refused {
                    row("Notifications are off for this app. Open Settings", Color.chosen) { openURL(URL(string: UIApplication.openNotificationSettingsURLString)!) }
                }
            } header: { header("Notifications") } footer: {
                footer("Tells you when a series in your library has a new episode, also when the PC is off. iOS decides when this app may look, so it can be hours late. It can't look at all after you swipe the app away." + looked)
            }
            .listRowBackground(Color.surface)

            Section {
                footer("Remote for Stremio \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")\nA hobby project, not made by Stremio. It talks to your PC in your home network. Pictures and new episodes come from the same places as in Stremio.\n\nIcons: Stremio (MIT). Letters: Plus Jakarta Sans (SIL Open Font License).")
                    .listRowBackground(Color.clear)
            } header: { header("About") }
        }
        .scrollContentBackground(.hidden)
        .background { Night() }
        .alert("Forget \(remote.pc?.name ?? "this PC")?", isPresented: $forgetting) {
            Button("Forget", role: .destructive) { remote.forget() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("To use the remote again you scan the code in Stremio once more.")
        }
        .fullScreenCover(isPresented: $scanning) { Scanner() }
    }

    private var state: String {
        switch remote.trouble {
        case nil: "Connected"
        case .looking: "Connecting"
        case .closed: "Stremio is closed"
        case .forgotten: "Has to be paired again"
        default: "Not connected"
        }
    }

    private var looked: String {
        guard remote.episodes.on, let looked = remote.episodes.looked else { return "" }
        return "\n\nLast looked " + looked.formatted(.relative(presentation: .named)) + "."
    }

    private func header(_ words: String) -> some View {
        Text(words).font(.strong(22, .title3)).foregroundStyle(Color.words).textCase(nil).padding(.top, 8).padding(.bottom, 4)
    }

    private func footer(_ words: String) -> some View {
        Text(words).font(.medium(14, .footnote)).foregroundStyle(Color.quiet).lineSpacing(3).padding(.top, 4)
    }

    private func row(_ words: String, _ color: Color = .words, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(words).font(.medium(17)).foregroundStyle(color).frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
        }
    }
}
