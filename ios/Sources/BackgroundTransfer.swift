import Foundation
import UIKit

/// Keeps active downloads alive across brief background transitions via
/// ``beginBackgroundTask`` and provides a background ``URLSession`` helper
/// for large media downloads managed by iOS out-of-process.
final class BackgroundTransfer: NSObject, URLSessionDownloadDelegate {
    static let shared = BackgroundTransfer()

    private let lock = NSLock()
    private var bgTaskId: UIBackgroundTaskIdentifier = .invalid
    private var idleWatcher: Timer?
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
    }

    func keepWorking() {
        DispatchQueue.main.async {
            if UIApplication.shared.applicationState == .active {
                UIApplication.shared.isIdleTimerDisabled = true
            }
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
            self.idleWatcher?.invalidate()
            self.idleWatcher = nil
            // Acquire a fresh background assertion only while actually entering background,
            // and always release it promptly before iOS watchdog expiration.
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
                    // When idle, release Python garbage & idle sockets immediately, then end the
                    // background task cleanly so iOS suspends the process instead of killing it.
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
            self.endBackgroundTask()
            DispatchQueue.global(qos: .utility).async { [weak self] in
                let busy = PythonRunner.shared().isBusy() || PhotosAndStorage.shared.isExporting
                if busy {
                    self?.keepWorking()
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
}
