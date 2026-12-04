import AVFoundation
import CoreGraphics
import CoreMedia
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// Pure Apple ImageIO + AVFoundation + AVMutableComposition implementation of
/// all media operations required by ``core/media_ops.py`` — zero FFmpeg, zero Pillow.
final class MediaEngine {
    static let shared = MediaEngine()

    private init() {}

    func handle(op: String, payload: [String: Any]) -> [String: Any] {
        return autoreleasepool {
            switch op {
            case "image_probe":
                return probeImage(payload: payload)
            case "image_thumbnail":
                return thumbnailBytes(payload: payload)
            case "image_thumbnail_file":
                return thumbnailToFile(payload: payload)
            case "video_probe":
                return probeVideo(payload: payload)
            case "video_cover":
                return extractVideoCover(payload: payload)
            case "video_remux_av":
                return remuxVideoAudio(payload: payload)
            case "video_remux_container":
                return remuxContainer(payload: payload)
            default:
                return ["ok": false, "error": "Unknown media op: \(op)"]
            }
        }
    }

    // MARK: - ImageIO (JPEG / PNG / WebP / GIF / HEIC / AVIF)

    private func makeImageSource(payload: [String: Any]) -> CGImageSource? {
        if let path = payload["path"] as? String, !path.isEmpty {
            let url = URL(fileURLWithPath: path)
            return CGImageSourceCreateWithURL(url as CFURL, nil)
        }
        if let b64 = payload["data_b64"] as? String, let data = Data(base64Encoded: b64) {
            return CGImageSourceCreateWithData(data as CFData, nil)
        }
        return nil
    }

    private func probeImage(payload: [String: Any]) -> [String: Any] {
        guard let src = makeImageSource(payload: payload),
              CGImageSourceGetCount(src) > 0,
              let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any] else {
            return ["ok": false, "valid": false, "width": 0, "height": 0, "format": ""]
        }
        var width = (props[kCGImagePropertyPixelWidth] as? NSNumber)?.intValue ?? 0
        var height = (props[kCGImagePropertyPixelHeight] as? NSNumber)?.intValue ?? 0
        if let orientation = (props[kCGImagePropertyOrientation] as? NSNumber)?.intValue,
           orientation >= 5 && orientation <= 8 {
            swap(&width, &height)
        }
        // Verify the image is actually decodable (downsampled cheap decode to prevent Jetsam on huge images)
        let decodeOpts: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceThumbnailMaxPixelSize: 64,
            kCGImageSourceShouldCacheImmediately: true,
        ]
        guard width > 0, height > 0,
              CGImageSourceCreateThumbnailAtIndex(src, 0, decodeOpts as CFDictionary) != nil else {
            return ["ok": false, "valid": false, "width": 0, "height": 0, "format": ""]
        }
        let uti = (CGImageSourceGetType(src) as String?) ?? ""
        return ["ok": true, "valid": true, "width": width, "height": height, "format": uti]
    }

    private func renderThumbnailJPEG(src: CGImageSource, maxPixel: Int, quality: Int) -> Data? {
        let opts: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(32, maxPixel),
            kCGImageSourceShouldCacheImmediately: true,
        ]
        guard let cgImage = CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary) else {
            return nil
        }
        let outData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(
            outData as CFMutableData,
            UTType.jpeg.identifier as CFString,
            1,
            nil
        ) else {
            return nil
        }
        let q = min(1.0, max(0.1, Double(quality) / 100.0))
        let destProps: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: q]
        CGImageDestinationAddImage(dest, cgImage, destProps as CFDictionary)
        guard CGImageDestinationFinalize(dest) else {
            return nil
        }
        return outData as Data
    }

    private func thumbnailBytes(payload: [String: Any]) -> [String: Any] {
        guard let src = makeImageSource(payload: payload) else {
            return ["ok": false, "error": "Unable to open image source"]
        }
        let maxW = (payload["max_width"] as? NSNumber)?.intValue ?? 950
        let maxH = (payload["max_height"] as? NSNumber)?.intValue ?? 950
        let quality = (payload["quality"] as? NSNumber)?.intValue ?? 84
        guard let jpeg = renderThumbnailJPEG(src: src, maxPixel: max(maxW, maxH), quality: quality) else {
            return ["ok": false, "error": "Thumbnail JPEG encoding failed"]
        }
        return ["ok": true, "jpeg_b64": jpeg.base64EncodedString()]
    }

    private func thumbnailToFile(payload: [String: Any]) -> [String: Any] {
        guard let sourcePath = payload["source"] as? String,
              let destPath = payload["dest"] as? String else {
            return ["ok": false, "error": "Missing source or dest path"]
        }
        let srcURL = URL(fileURLWithPath: sourcePath)
        guard let src = CGImageSourceCreateWithURL(srcURL as CFURL, nil) else {
            return ["ok": false, "error": "Unable to open source image"]
        }
        let maxW = (payload["max_width"] as? NSNumber)?.intValue ?? 480
        let maxH = (payload["max_height"] as? NSNumber)?.intValue ?? 480
        let quality = (payload["quality"] as? NSNumber)?.intValue ?? 85
        guard let jpeg = renderThumbnailJPEG(src: src, maxPixel: max(maxW, maxH), quality: quality) else {
            return ["ok": false, "error": "Thumbnail encoding failed"]
        }
        do {
            let dstURL = URL(fileURLWithPath: destPath)
            try FileManager.default.createDirectory(at: dstURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try jpeg.write(to: dstURL, options: .atomic)
            return ["ok": true]
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
    }

    // MARK: - AVFoundation Video Probing & Cover Extraction

    private func codecName(from formatDescriptions: [CMFormatDescription]) -> String {
        guard let desc = formatDescriptions.first else { return "unknown" }
        let subType = CMFormatDescriptionGetMediaSubType(desc)
        switch subType {
        case kCMVideoCodecType_H264:
            return "h264"
        case kCMVideoCodecType_HEVC:
            return "hevc"
        case kCMVideoCodecType_MPEG4Video:
            return "mpeg4"
        case kCMVideoCodecType_VP9:
            return "vp9"
        default:
            let chars: [UInt8] = [
                UInt8((subType >> 24) & 0xFF),
                UInt8((subType >> 16) & 0xFF),
                UInt8((subType >> 8) & 0xFF),
                UInt8(subType & 0xFF),
            ]
            let raw = String(bytes: chars, encoding: .ascii)?.trimmingCharacters(in: .whitespaces) ?? "unknown"
            if raw == "av01" { return "av1" }
            if raw == "avc1" || raw == "avc3" { return "h264" }
            if raw == "hvc1" || raw == "hev1" { return "hevc" }
            return raw
        }
    }

    private func probeVideo(payload: [String: Any]) -> [String: Any] {
        guard let path = payload["path"] as? String, !path.isEmpty else {
            return ["ok": false, "readable": false]
        }
        let url = URL(fileURLWithPath: path)
        let fileSize = (try? FileManager.default.attributesOfItem(atPath: path)[.size] as? NSNumber)?.intValue ?? 0
        guard fileSize > 0 else {
            return ["ok": false, "readable": false, "bytes": 0]
        }

        let asset = AVURLAsset(url: url)
        let sem = DispatchSemaphore(value: 0)
        var result: [String: Any] = ["ok": false, "readable": false, "bytes": fileSize]

        Task {
            defer { sem.signal() }
            do {
                let tracks = try await asset.loadTracks(withMediaType: .video)
                guard let track = tracks.first else { return }
                let naturalSize = try await track.load(.naturalSize)
                let transform = try await track.load(.preferredTransform)
                let transformed = naturalSize.applying(transform)
                let width = Int(round(abs(transformed.width)))
                let height = Int(round(abs(transformed.height)))
                let fps = Double(try await track.load(.nominalFrameRate))
                let bitrate = Int(try await track.load(.estimatedDataRate))
                let formatDescs = try await track.load(.formatDescriptions)
                let codec = self.codecName(from: formatDescs)
                let readable = width > 0 && height > 0
                result = [
                    "ok": readable,
                    "readable": readable,
                    "width": width,
                    "height": height,
                    "fps": fps,
                    "codec": codec,
                    "bitrate": max(0, bitrate),
                    "bytes": fileSize,
                ]
            } catch {
                result = ["ok": false, "readable": false, "bytes": fileSize, "error": error.localizedDescription]
            }
        }
        _ = sem.wait(timeout: .now() + 20)
        return result
    }

    private func extractVideoCover(payload: [String: Any]) -> [String: Any] {
        guard let videoPath = payload["video"] as? String,
              let coverPath = payload["cover"] as? String else {
            return ["ok": false, "error": "Missing video or cover path"]
        }
        let atSeconds = (payload["at_seconds"] as? NSNumber)?.doubleValue ?? 0.5
        let asset = AVURLAsset(url: URL(fileURLWithPath: videoPath))
        let generator = AVAssetImageGenerator(asset: asset)
        generator.appliesPreferredTrackTransform = true
        generator.requestedTimeToleranceBefore = CMTime(seconds: 0.5, preferredTimescale: 600)
        generator.requestedTimeToleranceAfter = CMTime(seconds: 0.5, preferredTimescale: 600)

        let targetTime = CMTime(seconds: max(0.0, atSeconds), preferredTimescale: 600)
        var cgImage: CGImage?
        do {
            cgImage = try generator.copyCGImage(at: targetTime, actualTime: nil)
        } catch {
            cgImage = try? generator.copyCGImage(at: .zero, actualTime: nil)
        }
        guard let frame = cgImage else {
            return ["ok": false, "error": "Unable to decode video frame"]
        }

        let coverURL = URL(fileURLWithPath: coverPath)
        do {
            try FileManager.default.createDirectory(at: coverURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        } catch {
            return ["ok": false, "error": error.localizedDescription]
        }
        guard let dest = CGImageDestinationCreateWithURL(coverURL as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else {
            return ["ok": false, "error": "Unable to create JPEG destination"]
        }
        let props: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: 0.88]
        CGImageDestinationAddImage(dest, frame, props as CFDictionary)
        guard CGImageDestinationFinalize(dest) else {
            return ["ok": false, "error": "Failed to write cover JPEG"]
        }
        return ["ok": true]
    }

    // MARK: - AVMutableComposition Lossless Remux (Bilibili DASH MP4+M4A & Container Fixup)

    private func exportAsset(_ asset: AVAsset, to outputURL: URL, preset: String) -> (Bool, String?) {
        try? FileManager.default.removeItem(at: outputURL)
        try? FileManager.default.createDirectory(at: outputURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        guard let exporter = AVAssetExportSession(asset: asset, presetName: preset) else {
            return (false, "AVAssetExportSession unavailable for preset \(preset)")
        }
        exporter.outputURL = outputURL
        exporter.outputFileType = .mp4
        exporter.shouldOptimizeForNetworkUse = true

        let sem = DispatchSemaphore(value: 0)
        exporter.exportAsynchronously {
            sem.signal()
        }
        let waited = sem.wait(timeout: .now() + 300)
        if waited == .timedOut {
            exporter.cancelExport()
            return (false, "Export timed out")
        }
        if exporter.status == .completed {
            return (true, nil)
        }
        return (false, exporter.error?.localizedDescription ?? "Export status \(exporter.status.rawValue)")
    }

    private func remuxVideoAudio(payload: [String: Any]) -> [String: Any] {
        guard let videoPath = payload["video"] as? String,
              let audioPath = payload["audio"] as? String,
              let outputPath = payload["output"] as? String else {
            return ["ok": false, "error": "Missing video, audio, or output path"]
        }
        let videoAsset = AVURLAsset(url: URL(fileURLWithPath: videoPath))
        let audioAsset = AVURLAsset(url: URL(fileURLWithPath: audioPath))
        let composition = AVMutableComposition()

        let sem = DispatchSemaphore(value: 0)
        var setupError: String?

        Task {
            defer { sem.signal() }
            do {
                let videoTracks = try await videoAsset.loadTracks(withMediaType: .video)
                let audioTracks = try await audioAsset.loadTracks(withMediaType: .audio)
                guard let vTrack = videoTracks.first else {
                    setupError = "No video track found"
                    return
                }
                let vDuration = try await videoAsset.load(.duration)
                let vRange = CMTimeRange(start: .zero, duration: vDuration)
                if let compVideo = composition.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid) {
                    try compVideo.insertTimeRange(vRange, of: vTrack, at: .zero)
                    compVideo.preferredTransform = try await vTrack.load(.preferredTransform)
                }
                if let aTrack = audioTracks.first,
                   let compAudio = composition.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) {
                    let aDuration = try await audioAsset.load(.duration)
                    let minDuration = CMTimeMinimum(vDuration, aDuration)
                    let aRange = CMTimeRange(start: .zero, duration: minDuration.isValid && minDuration.seconds > 0 ? minDuration : aDuration)
                    try compAudio.insertTimeRange(aRange, of: aTrack, at: .zero)
                }
            } catch {
                setupError = error.localizedDescription
            }
        }
        _ = sem.wait(timeout: .now() + 30)
        if let err = setupError {
            return ["ok": false, "error": err]
        }

        let outURL = URL(fileURLWithPath: outputPath)
        let (okPass, errPass) = exportAsset(composition, to: outURL, preset: AVAssetExportPresetPassthrough)
        if okPass {
            return ["ok": true, "mode": "passthrough"]
        }
        let (okHQ, errHQ) = exportAsset(composition, to: outURL, preset: AVAssetExportPresetHighestQuality)
        if okHQ {
            return ["ok": true, "mode": "highest_quality"]
        }
        return ["ok": false, "error": errHQ ?? errPass ?? "Remux failed"]
    }

    private func remuxContainer(payload: [String: Any]) -> [String: Any] {
        guard let inputPath = payload["input"] as? String,
              let outputPath = payload["output"] as? String else {
            return ["ok": false, "error": "Missing input or output path"]
        }
        let asset = AVURLAsset(url: URL(fileURLWithPath: inputPath))
        let outURL = URL(fileURLWithPath: outputPath)
        let (ok, err) = exportAsset(asset, to: outURL, preset: AVAssetExportPresetPassthrough)
        if ok {
            return ["ok": true]
        }
        return ["ok": false, "error": err ?? "Container remux failed"]
    }
}
