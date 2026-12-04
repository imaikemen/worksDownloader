import Foundation
import Photos
import UIKit

/// Manages persistent app storage (preserved across 7-day IPA re-signings),
/// iOS Files app visibility (``Documents/WorksDownloader``), and System Photos /
/// Live Photo export via ``PHPhotoLibrary``.
final class PhotosAndStorage {
    static let shared = PhotosAndStorage()

    private let lock = NSLock()
    private var exportingCount = 0
    var isPad = false

    private init() {}

    var stateDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        let dir = base.appendingPathComponent("works", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    var archiveDirectory: URL {
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first!
        let dir = docs.appendingPathComponent("WorksDownloader", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    var isExporting: Bool {
        lock.lock()
        defer { lock.unlock() }
        return exportingCount > 0
    }

    func storageStatus() -> [String: Any] {
        let authStatus = PHPhotoLibrary.authorizationStatus(for: .addOnly)
        let photosAuthorized = (authStatus == .authorized || authStatus == .limited)
        let deviceName = isPad ? "我的 iPad" : "我的 iPhone"
        return [
            "label": "文件 App / \(deviceName) / WorksDownloader",
            "path": archiveDirectory.path,
            "filesAppVisible": true,
            "photosAuthorized": photosAuthorized,
            "exporting": isExporting,
            "error": "",
        ]
    }

    /// Exports images, videos, and paired Live Photos into iOS Photos Library.
    func exportToPhotos(items: [[String: Any]]) -> [String: Any] {
        guard !items.isEmpty else {
            return ["ok": false, "error": "没有可导出的媒体文件。"]
        }

        let authSem = DispatchSemaphore(value: 0)
        var granted = false
        PHPhotoLibrary.requestAuthorization(for: .addOnly) { status in
            granted = (status == .authorized || status == .limited)
            authSem.signal()
        }
        _ = authSem.wait(timeout: .now() + 60)
        guard granted else {
            return ["ok": false, "error": "请在 iPhone「设置 → 作品下载助手 → 照片」中允许添加照片。"]
        }

        lock.lock()
        exportingCount += 1
        lock.unlock()
        defer {
            lock.lock()
            exportingCount = max(0, exportingCount - 1)
            lock.unlock()
        }

        var saved = 0
        var failed = 0

        for item in items {
            let kind = (item["kind"] as? String) ?? ""
            if kind == "live_photo",
               let imgPath = item["image"] as? String,
               let vidPath = item["video"] as? String {
                let imgURL = URL(fileURLWithPath: imgPath)
                let vidURL = URL(fileURLWithPath: vidPath)
                if saveLivePhoto(imageURL: imgURL, videoURL: vidURL) {
                    saved += 1
                } else {
                    // Fallback: save still image + motion video separately so media is never lost
                    var anySaved = false
                    if saveSingleAsset(url: imgURL, isVideo: false) { anySaved = true }
                    if saveSingleAsset(url: vidURL, isVideo: true) { anySaved = true }
                    if anySaved { saved += 1 } else { failed += 1 }
                }
            } else if let path = item["path"] as? String {
                let url = URL(fileURLWithPath: path)
                if kind == "image" || kind == "cover_image" {
                    if saveSingleAsset(url: url, isVideo: false) { saved += 1 } else { failed += 1 }
                } else if kind == "video" || kind == "live_motion" || kind == "live_photo_motion" {
                    if saveSingleAsset(url: url, isVideo: true) { saved += 1 } else { failed += 1 }
                }
            }
        }

        return [
            "ok": saved > 0 || failed == 0,
            "saved": saved,
            "failed": failed,
        ]
    }

    private func saveLivePhoto(imageURL: URL, videoURL: URL) -> Bool {
        let sem = DispatchSemaphore(value: 0)
        var success = false
        PHPhotoLibrary.shared().performChanges({
            let req = PHAssetCreationRequest.forAsset()
            let photoOpts = PHAssetResourceCreationOptions()
            photoOpts.shouldMoveFile = false
            let videoOpts = PHAssetResourceCreationOptions()
            videoOpts.shouldMoveFile = false
            req.addResource(with: .photo, fileURL: imageURL, options: photoOpts)
            req.addResource(with: .pairedVideo, fileURL: videoURL, options: videoOpts)
        }, completionHandler: { ok, _ in
            success = ok
            sem.signal()
        })
        _ = sem.wait(timeout: .now() + 60)
        return success
    }

    private func saveSingleAsset(url: URL, isVideo: Bool) -> Bool {
        guard FileManager.default.fileExists(atPath: url.path) else { return false }
        let sem = DispatchSemaphore(value: 0)
        var success = false
        PHPhotoLibrary.shared().performChanges({
            if isVideo {
                PHAssetChangeRequest.creationRequestForAssetFromVideo(atFileURL: url)
            } else {
                PHAssetChangeRequest.creationRequestForAssetFromImage(atFileURL: url)
            }
        }, completionHandler: { ok, _ in
            success = ok
            sem.signal()
        })
        _ = sem.wait(timeout: .now() + 60)
        return success
    }
}
