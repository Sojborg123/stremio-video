import SwiftUI
import UserNotifications

@main
struct RemoteApp: App {
    @UIApplicationDelegateAdaptor private var delegate: Delegate
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Main()
                .environment(delegate.remote)
                .onOpenURL { delegate.remote.pair($0) }
        }
        .onChange(of: phase, initial: true) { _, phase in
            if phase == .active {
                delegate.remote.start()
                Task { await delegate.remote.look() }
            }
            if phase == .background { delegate.remote.stop() }
        }
        .backgroundTask(.appRefresh(Episodes.task)) { await delegate.remote.look(now: true) }
    }
}

/// Here from the first moment, so that a tap on a notice is heard while the app is still starting.
final class Delegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    let remote = Remote()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void) {
        remote.offered = Item(notice: response.notification.request.content.userInfo)
        done()
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler show: @escaping (UNNotificationPresentationOptions) -> Void) {
        show([.banner, .list])
    }
}

struct Main: View {
    @Environment(Remote.self) private var remote

    var body: some View {
        @Bindable var remote = remote
        Group {
            if remote.pc == nil {
                PairView()
            } else {
                TabView(selection: $remote.page) {
                    tab("Now", "play", .now) { NowView() }
                    tab("Move", "remote", .move) { MoveView() }
                    tab("Library", "library", .library) { LibraryView() }
                    tab("Settings", "settings", .settings) { SettingsView() }
                }
                .tint(.chosen)
            }
        }
        .overlay(alignment: .top) { Said(words: remote.note) }
        .preferredColorScheme(.dark)
        .alert("Another PC", isPresented: Binding(presenting: $remote.asked), presenting: remote.asked) { new in
            Button("Use \(new.pc.name)") { remote.use(new) }
            Button("Cancel", role: .cancel) {}
        } message: { new in
            Text("This iPhone is paired with \(remote.pc?.name ?? "another PC"). Use it with \(new.pc.name) instead?")
        }
        .alert(remote.offered?.name ?? "", isPresented: Binding(presenting: $remote.offered), presenting: remote.offered) { item in
            Button("Play") { remote.open(item) }
            Button("Show in Stremio") { remote.open(item, play: false) }
            Button("Cancel", role: .cancel) {}
        } message: { item in
            Text("Play \(item.label ?? "it") on the big screen?")
        }
    }

    private func tab(_ name: String, _ icon: String, _ page: Remote.Page, @ViewBuilder _ content: () -> some View) -> some View {
        content()
            .tabItem { Label(name, image: remote.page == page || icon == "remote" ? icon : icon + "-outline") }
            .tag(page)
    }
}

/// A few words at the top, in the way of Stremio's own.
private struct Said: View {
    let words: String?

    var body: some View {
        ZStack {
            if let words {
                Text(words)
                    .font(.strong(15, .subheadline))
                    .foregroundStyle(Color.words)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 20)
                    .padding(.vertical, 14)
                    .background(Color.sheet, in: .rect(cornerRadius: 24))
                    .shadow(color: .black.opacity(0.5), radius: 24, y: 8)
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .accessibilityHidden(true)   // VoiceOver has just read it
            }
        }
        .animation(.snappy, value: words)
        .allowsHitTesting(false)
    }
}

extension Binding where Value == Bool {
    /// Open as long as there is something to show.
    init<Shown>(presenting shown: Binding<Shown?>) {
        self.init(get: { shown.wrappedValue != nil }, set: { if !$0 { shown.wrappedValue = nil } })
    }
}
