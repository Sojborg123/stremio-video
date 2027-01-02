import AVFoundation
import SwiftUI
import VisionKit

/// The first page: how this iPhone and Stremio find each other.
struct PairView: View {
    @State private var scanning = false

    var body: some View {
        ZStack {
            Night()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Image("Ring").resizable().scaledToFit().frame(width: 132, height: 132).padding(.bottom, 12).accessibilityHidden(true)
                    Text("Your iPhone is the remote").font(.strong(30, .largeTitle)).foregroundStyle(Color.words)
                        .accessibilityAddTraits(.isHeader)
                    Text("In Stremio on your PC, open Settings and turn on Phone remote. Stremio then shows a code. Scan it with this iPhone.")
                        .font(.medium(17)).foregroundStyle(Color.quiet).lineSpacing(4)
                    Text("Both have to be in the same Wi-Fi.").font(.medium(17)).foregroundStyle(Color.quiet)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 28)
                .padding(.top, 56)
                .padding(.bottom, 24)
            }
            .scrollBounceBehavior(.basedOnSize)
            .safeAreaInset(edge: .bottom) {
                Pill(words: "Scan the code") { scanning = true }
                    .frame(maxWidth: 420)
                    .padding(.horizontal, 28)
                    .padding(.bottom, 20)
            }
        }
        .fullScreenCover(isPresented: $scanning) { Scanner() }
    }
}

/// The camera, until it sees Stremio's code.
struct Scanner: View {
    enum Camera { case asking, on, refused, missing }

    @Environment(Remote.self) private var remote
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State var camera = Camera.asking
    @State private var wrong = false

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if camera == .on { Eye(seen: seen).ignoresSafeArea() }
            switch camera {
            case .asking: EmptyView()
            case .on: frame
            case .refused: message("The camera is off for this app", "Turn it on in the iPhone's settings. Or scan the code with the Camera app, and tap the link it shows.")
            case .missing: message("No camera here", "Scan the code with another app, and tap the link it shows.")
            }
        }
        .overlay(alignment: .topTrailing) {
            Button { dismiss() } label: {
                Icon("close", 22).foregroundStyle(.white).frame(width: 48, height: 48).background(.black.opacity(0.5), in: .circle)
            }
            .buttonStyle(Press(scale: 0.9))
            .accessibilityLabel("Close")
            .padding(16)
        }
        .preferredColorScheme(.dark)
        .task {
            guard camera == .asking else { return }
            if !DataScannerViewController.isSupported { camera = .missing }
            else { camera = await AVCaptureDevice.requestAccess(for: .video) ? .on : .refused }
        }
    }

    private var frame: some View {
        VStack(spacing: 28) {
            RoundedRectangle(cornerRadius: 32).strokeBorder(.white, lineWidth: 4).frame(width: 250, height: 250)
            Text(wrong ? "That is another code. Scan the one in Stremio's settings." : "Point at the code on Stremio's screen")
                .font(.strong(17))
                .foregroundStyle(.white)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 22)
                .padding(.vertical, 14)
                .background(.black.opacity(0.6), in: .rect(cornerRadius: 24))
        }
        .padding(.horizontal, 32)
    }

    private func message(_ words: String, _ more: String) -> some View {
        VStack(spacing: 14) {
            Text(words).font(.strong(22, .title2)).foregroundStyle(Color.words)
            Text(more).font(.medium(17)).foregroundStyle(Color.quiet).lineSpacing(3)
            if camera == .refused {
                Pill(words: "Open Settings", icon: "settings") { openURL(URL(string: UIApplication.openSettingsURLString)!) }.padding(.top, 20)
            }
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 32)
    }

    private func seen(_ text: String) -> Bool {
        guard let link = URL(string: text), let new = Pairing(link) else {
            if !wrong { Feel.failed() }
            wrong = true
            return false
        }
        remote.use(new)
        dismiss()
        return true
    }
}

/// Apple's own code reader.
private struct Eye: UIViewControllerRepresentable {
    let seen: (String) -> Bool

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let eye = DataScannerViewController(recognizedDataTypes: [.barcode(symbologies: [.qr])], qualityLevel: .accurate, isHighlightingEnabled: true)
        eye.delegate = context.coordinator
        return eye
    }

    func updateUIViewController(_ eye: DataScannerViewController, context: Context) {
        try? eye.startScanning()
    }

    func makeCoordinator() -> Coordinator { Coordinator(seen) }

    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        private let seen: (String) -> Bool
        private var done = false

        init(_ seen: @escaping (String) -> Bool) { self.seen = seen }

        func dataScanner(_ eye: DataScannerViewController, didAdd added: [RecognizedItem], allItems: [RecognizedItem]) {
            for case .barcode(let code) in added where !done {
                guard let text = code.payloadStringValue else { continue }
                done = seen(text)
                if done { eye.stopScanning() }
            }
        }
    }
}
