import AVFoundation
import Foundation
import UIKit

/// Manages iOS background survival (preventing premature tombstone/Jetsam kills
/// while switching between Douyin/XHS/Weibo/Files or during active downloads)
/// and provides a background ``URLSession`` helper for out-of-process downloads.
final class BackgroundTransfer: NSObject, URLSessionDownloadDelegate {
    static let shared = BackgroundTransfer()

    /// User-configurable background survival modes:
    /// - "smart": Keep alive via silent mixed audio while busy + 10-minute idle grace window, then suspend cleanly.
    /// - "always": Keep alive via silent mixed audio in background until manually closed.
    /// - "off": Standard iOS suspension + brief beginBackgroundTask only.
    private static let keepAliveModeKey = "works_ios_keep_alive_mode"
    private static let smartIdleGraceSeconds: TimeInterval = 600 // 10 minutes

    private let lock = NSLock()
    private var bgTaskId: UIBackgroundTaskIdentifier = .invalid
    private var idleWatcher: Timer?
    private var silentPlayer: AVAudioPlayer?
    private var keepAliveActive = false
    private var idleSinceInBackground: Date?
    private var backgroundSessionCompletionHandler: (() -> Void)?
    private var pendingDownloads: [Int: (dest: URL, sem: DispatchSemaphore, result: [String: Any]?)] = [:]
    private lazy var backgroundSession: URLSession = {
        let cfg = URLSessionConfiguration.background(withIdentifier: "io.worksdownloader.ios.bgdownload")
        cfg.isDiscretionary = false
        cfg.sessionSendsLaunchEvents = true
        cfg.waitsForConnectivity = true
        return URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
    }()

    private override init() {
        super.init()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(handleAudioInterruption(_:)),
            name: AVAudioSession.interruptionNotification,
            object: nil
        )
    }

    var keepAliveMode: String {
        let raw = UserDefaults.standard.string(forKey: Self.keepAliveModeKey) ?? "smart"
        return ["smart", "always", "off"].contains(raw) ? raw : "smart"
    }

    func setKeepAliveMode(_ mode: String) -> String {
        let normalized = ["smart", "always", "off"].contains(mode) ? mode : "smart"
        UserDefaults.standard.set(normalized, forKey: Self.keepAliveModeKey)
        DispatchQueue.main.async {
            if normalized == "off" {
                self.stopSilentKeepAlive()
            } else if UIApplication.shared.applicationState == .background {
                self.idleSinceInBackground = nil
                self.startSilentKeepAlive()
            }
        }
        return normalized
    }

    func registerBackgroundSessionCompletion(_ handler: @escaping () -> Void) {
        lock.lock()
        backgroundSessionCompletionHandler = handler
        lock.unlock()
        // Touch lazy backgroundSession so URLSession reconnects and delivers pending events.
        _ = backgroundSession
    }

    func keepWorking() {
        DispatchQueue.main.async {
            if UIApplication.shared.applicationState == .active {
                UIApplication.shared.isIdleTimerDisabled = true
            }
            self.idleSinceInBackground = nil
            if self.idleWatcher == nil {
                self.idleWatcher = Timer.scheduledTimer(withTimeInterval: 5.0, repeats: true) { [weak self] _ in
                    self?.pollBusyState()
                }
            }
        }
    }

    func applicationDidEnterBackground() {
        DispatchQueue.main.async {
            UIApplication.shared.isIdleTimerDisabled = false
            URLCache.shared.removeAllCachedResponses()
            self.idleWatcher?.invalidate()
            self.idleWatcher = nil
            self.idleSinceInBackground = nil

            let mode = self.keepAliveMode
            if mode == "smart" || mode == "always" {
                self.endBackgroundTask()
                self.startSilentKeepAlive()
                if mode == "smart" {
                    self.idleWatcher = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
                        self?.pollBackgroundSmartKeepAlive()
                    }
                }
                return
            }

            // Mode == "off": standard short background assertion + immediate idle GC so iOS suspends cleanly.
            self.endBackgroundTask()
            self.bgTaskId = UIApplication.shared.beginBackgroundTask(withName: "WorksDownloaderBackground") { [weak self] in
                DispatchQueue.global(qos: .utility).async {
                    PythonRunner.shared().onEnterBackground()
                }
                self?.endBackgroundTask()
            }
            DispatchQueue.global(qos: .utility).async { [weak self] in
                let busy = PythonRunner.shared().isBusy() || PhotosAndStorage.shared.isExporting
                if !busy {
                    PythonRunner.shared().onEnterBackground()
                    DispatchQueue.main.async {
                        self?.endBackgroundTask()
                    }
                    return
                }
                DispatchQueue.main.async {
                    guard let self = self, self.bgTaskId != .invalid else { return }
                    self.idleWatcher = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: true) { [weak self] _ in
                        self?.pollBusyState()
                    }
                }
            }
        }
    }

    func applicationWillEnterForeground() {
        DispatchQueue.main.async {
            self.idleSinceInBackground = nil
            self.stopSilentKeepAlive()
            self.endBackgroundTask()
            self.idleWatcher?.invalidate()
            self.idleWatcher = nil
            DispatchQueue.global(qos: .utility).async { [weak self] in
                let busy = PythonRunner.shared().isBusy() || PhotosAndStorage.shared.isExporting
                if busy {
                    self?.keepWorking()
                }
            }
        }
    }

    private func pollBackgroundSmartKeepAlive() {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let self = self else { return }
            let busy = PythonRunner.shared().isBusy() || PhotosAndStorage.shared.isExporting
            DispatchQueue.main.async {
                guard UIApplication.shared.applicationState == .background else {
                    self.stopSilentKeepAlive()
                    self.idleWatcher?.invalidate()
                    self.idleWatcher = nil
                    return
                }
                if self.keepAliveMode == "always" {
                    self.idleSinceInBackground = nil
                    return
                }
                if busy {
                    self.idleSinceInBackground = nil
                    if !self.keepAliveActive {
                        self.startSilentKeepAlive()
                    }
                    return
                }
                let now = Date()
                if self.idleSinceInBackground == nil {
                    self.idleSinceInBackground = now
                }
                if let since = self.idleSinceInBackground,
                   now.timeIntervalSince(since) >= Self.smartIdleGraceSeconds {
                    self.idleWatcher?.invalidate()
                    self.idleWatcher = nil
                    DispatchQueue.global(qos: .utility).async {
                        PythonRunner.shared().onEnterBackground()
                        DispatchQueue.main.async {
                            self.stopSilentKeepAlive()
                        }
                    }
                }
            }
        }
    }

    private func pollBusyState() {
        DispatchQueue.global(qos: .utility).async {
            let busy = PythonRunner.shared().isBusy() || PhotosAndStorage.shared.isExporting
            if !busy {
                DispatchQueue.main.async {
                    self.idleWatcher?.invalidate()
                    self.idleWatcher = nil
                    UIApplication.shared.isIdleTimerDisabled = false
                    if UIApplication.shared.applicationState == .background {
                        DispatchQueue.global(qos: .utility).async { [weak self] in
                            PythonRunner.shared().onEnterBackground()
                            self?.endBackgroundTask()
                        }
                    } else {
                        self.endBackgroundTask()
                    }
                }
            }
        }
    }

    private func endBackgroundTask() {
        let end = {
            if self.bgTaskId != .invalid {
                UIApplication.shared.endBackgroundTask(self.bgTaskId)
                self.bgTaskId = .invalid
            }
        }
        if Thread.isMainThread {
            end()
        } else {
            DispatchQueue.main.async(execute: end)
        }
    }

    // MARK: - Silent Mixed Audio Keep-Alive (No interruption to Douyin / Music / Calls)

    private static func makeSilentWAVData() -> Data {
        // 1.0 second of 8000 Hz 16-bit mono PCM silence (16,044 bytes total)
        let sampleRate: UInt32 = 8000
        let channels: UInt16 = 1
        let bitsPerSample: UInt16 = 16
        let byteRate: UInt32 = sampleRate * UInt32(channels) * UInt32(bitsPerSample / 8)
        let blockAlign: UInt16 = channels * (bitsPerSample / 8)
        let dataSize: UInt32 = byteRate
        let chunkSize: UInt32 = 36 + dataSize

        var wav = Data(capacity: Int(44 + dataSize))
        func appendLE<T: FixedWidthInteger>(_ value: T) {
            var le = value.littleEndian
            withUnsafeBytes(of: &le) { wav.append(contentsOf: $0) }
        }
        wav.append(contentsOf: [0x52, 0x49, 0x46, 0x46]) // "RIFF"
        appendLE(chunkSize)
        wav.append(contentsOf: [0x57, 0x41, 0x56, 0x45]) // "WAVE"
        wav.append(contentsOf: [0x66, 0x6D, 0x74, 0x20]) // "fmt "
        appendLE(UInt32(16))
        appendLE(UInt16(1)) // PCM
        appendLE(channels)
        appendLE(sampleRate)
        appendLE(byteRate)
        appendLE(blockAlign)
        appendLE(bitsPerSample)
        wav.append(contentsOf: [0x64, 0x61, 0x74, 0x61]) // "data"
        appendLE(dataSize)
        wav.append(Data(count: Int(dataSize)))
        return wav
    }

    private func startSilentKeepAlive() {
        guard !keepAliveActive else {
            if let player = silentPlayer, !player.isPlaying {
                player.play()
            }
            return
        }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playback, mode: .default, options: [.mixWithOthers])
            try session.setActive(true)
            let player: AVAudioPlayer
            if let existing = silentPlayer {
                player = existing
            } else {
                player = try AVAudioPlayer(data: Self.makeSilentWAVData(), fileTypeHint: AVFileType.wav.rawValue)
                player.numberOfLoops = -1
                player.volume = 0.0
                player.prepareToPlay()
                silentPlayer = player
            }
            if player.play() {
                keepAliveActive = true
            }
        } catch {
            keepAliveActive = false
        }
    }

    private func stopSilentKeepAlive() {
        keepAliveActive = false
        if let player = silentPlayer, player.isPlaying {
            player.stop()
        }
        try? AVAudioSession.sharedInstance().setActive(false)
    }

    @objc private func handleAudioInterruption(_ notification: Notification) {
        guard let info = notification.userInfo,
              let rawType = info[AVAudioSessionInterruptionTypeKey] as? UInt,
              let type = AVAudioSession.InterruptionType(rawValue: rawType) else {
            return
        }
        if type == .ended {
            DispatchQueue.main.async {
                if UIApplication.shared.applicationState == .background && self.keepAliveActive {
                    self.keepAliveActive = false
                    self.startSilentKeepAlive()
                }
            }
        }
    }

    // MARK: - Out-of-process Background URLSession Download

    func backgroundDownload(urlString: String, destPath: String, headers: [String: String]) -> [String: Any] {
        guard let url = URL(string: urlString), url.scheme?.lowercased() == "https" else {
            return ["ok": false, "error": "Invalid HTTPS download URL"]
        }
        let destURL = URL(fileURLWithPath: destPath)
        var req = URLRequest(url: url)
        for (k, v) in headers {
            req.setValue(v, forHTTPHeaderField: k)
        }
        let sem = DispatchSemaphore(value: 0)
        let task = backgroundSession.downloadTask(with: req)
        lock.lock()
        pendingDownloads[task.taskIdentifier] = (dest: destURL, sem: sem, result: nil)
        lock.unlock()
        task.resume()

        let waited = sem.wait(timeout: .now() + 600)
        lock.lock()
        let entry = pendingDownloads.removeValue(forKey: task.taskIdentifier)
        lock.unlock()
        if waited == .timedOut {
            task.cancel()
            return ["ok": false, "error": "Background download timed out"]
        }
        return entry?.result ?? ["ok": false, "error": "Download did not complete"]
    }

    // MARK: - URLSessionDownloadDelegate

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        lock.lock()
        let destURL = pendingDownloads[downloadTask.taskIdentifier]?.dest
        lock.unlock()

        var outcome: [String: Any]
        if let dest = destURL {
            do {
                try FileManager.default.createDirectory(at: dest.deletingLastPathComponent(), withIntermediateDirectories: true)
                if FileManager.default.fileExists(atPath: dest.path) {
                    try FileManager.default.removeItem(at: dest)
                }
                try FileManager.default.moveItem(at: location, to: dest)
                let size = (try? FileManager.default.attributesOfItem(atPath: dest.path)[.size] as? NSNumber)?.intValue ?? 0
                outcome = ["ok": true, "path": dest.path, "bytes": size]
            } catch {
                outcome = ["ok": false, "error": error.localizedDescription]
            }
        } else {
            outcome = ["ok": false, "error": "Missing download destination"]
        }

        lock.lock()
        if var entry = pendingDownloads[downloadTask.taskIdentifier] {
            entry.result = outcome
            pendingDownloads[downloadTask.taskIdentifier] = entry
        }
        lock.unlock()
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        guard var entry = pendingDownloads[task.taskIdentifier] else {
            lock.unlock()
            return
        }
        if let error = error {
            entry.result = ["ok": false, "error": error.localizedDescription]
            pendingDownloads[task.taskIdentifier] = entry
        }
        let sem = entry.sem
        lock.unlock()
        sem.signal()
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        lock.lock()
        let handler = backgroundSessionCompletionHandler
        backgroundSessionCompletionHandler = nil
        lock.unlock()
        if let handler = handler {
            DispatchQueue.main.async {
                handler()
            }
        }
    }
}
