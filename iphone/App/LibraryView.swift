import SwiftUI

/// Stremio's Continue watching, library and search. A tap plays on the big screen.
struct LibraryView: View {
    @Environment(Remote.self) private var remote
    @State private var words = ""
    @State private var found: [Item]?
    @State private var failed: String?
    @FocusState private var focus: Bool

    var body: some View {
        ZStack {
            Night()
            if let trouble = remote.trouble {
                TroubleView(trouble: trouble)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if words.isEmpty { home } else { results }
                    }
                    .padding(.horizontal, 20)
                    .padding(.vertical, 20)
                }
                .scrollDismissesKeyboard(.immediately)
                .refreshable { await remote.refresh() }
                .safeAreaInset(edge: .bottom, spacing: 0) { field }   // down here the thumb reaches it
            }
        }
        .task(id: words) { await search() }
        .task { await remote.refresh() }
    }

    @ViewBuilder private var home: some View {
        if let home = remote.home {
            if !home.continue.isEmpty {
                title("Continue watching")
                Posters(items: home.continue).padding(.bottom, 16)
            }
            if home.library.isEmpty {
                message("Your library is empty", "What you add in Stremio shows up here.")
            } else {
                title("Library")
                Posters(items: home.library)
            }
        } else {
            waiting
        }
    }

    @ViewBuilder private var results: some View {
        if let failed {
            message(failed, "")
        } else if let found {
            if found.isEmpty { message("No results were found", "Try the title in another language, or fewer words.") } else { Posters(items: found) }
        } else {
            waiting
        }
    }

    private var waiting: some View {
        Arc().frame(width: 36, height: 36).frame(maxWidth: .infinity).padding(.top, 140)
    }

    private func title(_ words: String) -> some View {
        Text(words).font(.strong(24, .title2)).foregroundStyle(Color.words).accessibilityAddTraits(.isHeader)
    }

    private func message(_ words: String, _ more: String) -> some View {
        VStack(spacing: 8) {
            Text(words).font(.strong(19, .title3)).foregroundStyle(Color.words)
            Text(more).font(.medium(16)).foregroundStyle(Color.quiet)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(.top, 120)
    }

    private var field: some View {
        HStack(spacing: 12) {
            Icon("search", 22).foregroundStyle(Color.quiet)
            TextField("", text: $words, prompt: Text("Search").foregroundStyle(Color.quiet))
                .font(.medium(17))
                .foregroundStyle(Color.words)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .focused($focus)
            if !words.isEmpty {
                Button { (words, focus) = ("", true) } label: { Icon("close", 20).foregroundStyle(Color.quiet).frame(width: 44, height: 52) }
                    .accessibilityLabel("Clear")
            }
        }
        .padding(.leading, 20)
        .padding(.trailing, words.isEmpty ? 20 : 6)
        .frame(minHeight: 54)
        .background(.ultraThinMaterial, in: .capsule)
        .contentShape(.capsule)
        .onTapGesture { focus = true }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
    }

    private func search() async {
        (found, failed) = (nil, nil)
        let words = words.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return }
        do {
            try await Task.sleep(for: .milliseconds(450))   // not for every letter
            let items = try await remote.search(words)
            try Task.checkCancellation()
            found = items
        } catch let Line.Refused.said(words) {
            failed = words
        } catch {
            if !Task.isCancelled { failed = "Stremio doesn't answer." }
        }
    }
}
