import Darwin
import Foundation
import UIKit

/// Central router connecting Python's ``ctypes.CDLL(None)`` C calls to native
/// iOS UI, storage, Photos, background transfer, and MediaEngine services.
final class NativeBridge {
    static let shared = NativeBridge()

    weak var mainController: MainViewController?

    private init() {}

    func handleBridge(action: String, payload: [String: Any]) -> [String: Any] {
        switch action {
        case "storage_status":
            return PhotosAndStorage.shared.storageStatus()

        case "enqueue_export":
            // Files are already written directly into Documents/WorksDownloader (visible in Files app).
            // Keep hook ready for optional automatic Photos sync or notifications.
            return ["ok": true]

        case "export_photos":
            let items = (payload["items"] as? [[String: Any]]) ?? []
            return PhotosAndStorage.shared.exportToPhotos(items: items)

        case "keep_working":
            BackgroundTransfer.shared.keepWorking()
            return ["ok": true]

        case "set_keep_alive_mode":
            let mode = (payload["mode"] as? String) ?? "smart"
            let applied = BackgroundTransfer.shared.setKeepAliveMode(mode)
            return ["ok": true, "mode": applied]

        case "get_keep_alive_mode":
            return ["ok": true, "mode": BackgroundTransfer.shared.keepAliveMode]

        case "background_download":
            let url = (payload["url"] as? String) ?? ""
            let dest = (payload["dest"] as? String) ?? ""
            let headers = (payload["headers"] as? [String: String]) ?? [:]
            return BackgroundTransfer.shared.backgroundDownload(urlString: url, destPath: dest, headers: headers)

        case "choose_folder":
            DispatchQueue.main.async {
                self.mainController?.showFilesAppInfo()
            }
            return ["ok": true]

        case "open_login":
            let platform = (payload["platform"] as? String) ?? ""
            let title = (payload["title"] as? String) ?? "电脑版登录"
            let url = (payload["url"] as? String) ?? ""
            DispatchQueue.main.async {
                self.mainController?.openLogin(platform: platform, title: title, urlString: url)
            }
            return ["ok": true]

        case "open_browser_login":
            let url = (payload["url"] as? String) ?? ""
            DispatchQueue.main.async {
                self.mainController?.openExternalBrowser(urlString: url)
            }
            return ["ok": true]

        case "offer_clipboard":
            let automatic = (payload["automatic"] as? Bool) ?? false
            DispatchQueue.main.async {
                self.mainController?.offerClipboard(automatic: automatic)
            }
            return ["ok": true]

        case "open_archive":
            let path = (payload["path"] as? String) ?? ""
            DispatchQueue.main.async {
                self.mainController?.openArchive(path: path)
            }
            return ["ok": true]

        case "finish_screen":
            DispatchQueue.main.async {
                self.mainController?.handleExitRequest()
            }
            return ["ok": true]

        default:
            return ["ok": false, "error": "Unknown bridge action: \(action)"]
        }
    }
}

private func parsePayloadJSON(_ raw: UnsafePointer<CChar>?) -> [String: Any] {
    guard let raw = raw else { return [:] }
    let str = String(cString: raw)
    guard let data = str.data(using: .utf8),
          let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        return [:]
    }
    return obj
}

private func serializeJSONToCString(_ dict: [String: Any]) -> UnsafeMutablePointer<CChar>? {
    guard let data = try? JSONSerialization.data(withJSONObject: dict, options: []),
          let str = String(data: data, encoding: .utf8) else {
        return strdup("{\"ok\":false,\"error\":\"JSON serialization failed\"}")
    }
    return strdup(str)
}

@_cdecl("works_ios_bridge_call")
public func works_ios_bridge_call(
    _ actionPtr: UnsafePointer<CChar>?,
    _ payloadPtr: UnsafePointer<CChar>?
) -> UnsafeMutablePointer<CChar>? {
    let action = actionPtr.map { String(cString: $0) } ?? ""
    let payload = parsePayloadJSON(payloadPtr)
    let result = NativeBridge.shared.handleBridge(action: action, payload: payload)
    return serializeJSONToCString(result)
}

@_cdecl("works_ios_media_call")
public func works_ios_media_call(
    _ opPtr: UnsafePointer<CChar>?,
    _ payloadPtr: UnsafePointer<CChar>?
) -> UnsafeMutablePointer<CChar>? {
    let op = opPtr.map { String(cString: $0) } ?? ""
    let payload = parsePayloadJSON(payloadPtr)
    let result = MediaEngine.shared.handle(op: op, payload: payload)
    return serializeJSONToCString(result)
}

@_cdecl("works_ios_free_str")
public func works_ios_free_str(_ ptr: UnsafeMutablePointer<CChar>?) {
    if let ptr = ptr {
        free(ptr)
    }
}
