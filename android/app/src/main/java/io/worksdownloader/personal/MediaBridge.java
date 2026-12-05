package io.worksdownloader.personal;

import android.graphics.Bitmap;
import android.graphics.ImageDecoder;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMetadataRetriever;
import android.media.MediaMuxer;
import android.util.Base64;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.ByteBuffer;

/**
 * Pure Android SDK (API 29+) native media backend implementing all 7 operations
 * required by core/media_ops.py — zero FFmpeg, zero Pillow, zero Node.js.
 */
final class MediaBridge {
    private static final int MUX_BUFFER_BYTES = 4 * 1024 * 1024;

    private MediaBridge() {}

    static String handle(String op, String payloadJson) {
        try {
            JSONObject payload = (payloadJson == null || payloadJson.isEmpty())
                    ? new JSONObject()
                    : new JSONObject(payloadJson);
            JSONObject result = switch (op == null ? "" : op) {
                case "image_probe" -> probeImage(payload);
                case "image_thumbnail" -> thumbnailBytes(payload);
                case "image_thumbnail_file" -> thumbnailToFile(payload);
                case "video_probe" -> probeVideo(payload);
                case "video_cover" -> extractVideoCover(payload);
                case "video_remux_av" -> remuxVideoAudio(payload);
                case "video_remux_container" -> remuxContainer(payload);
                default -> new JSONObject().put("ok", false).put("error", "Unknown media op: " + op);
            };
            return result.toString();
        } catch (Throwable err) {
            try {
                return new JSONObject()
                        .put("ok", false)
                        .put("error", err.getMessage() != null ? err.getMessage() : err.getClass().getSimpleName())
                        .toString();
            } catch (Exception ignored) {
                return "{\"ok\":false,\"error\":\"media_bridge_error\"}";
            }
        }
    }

    // MARK: - ImageDecoder (JPEG / PNG / WebP / GIF / HEIC / AVIF on Android 12+)

    private static ImageDecoder.Source makeImageSource(JSONObject payload) {
        String path = payload.optString("path", "");
        if (!path.isEmpty()) {
            File file = new File(path);
            if (!file.isFile()) return null;
            return ImageDecoder.createSource(file);
        }
        String b64 = payload.optString("data_b64", "");
        if (!b64.isEmpty()) {
            byte[] raw = Base64.decode(b64, Base64.DEFAULT);
            return ImageDecoder.createSource(ByteBuffer.wrap(raw));
        }
        return null;
    }

    private static JSONObject probeImage(JSONObject payload) throws Exception {
        ImageDecoder.Source source = makeImageSource(payload);
        if (source == null) {
            return new JSONObject().put("ok", false).put("valid", false).put("width", 0).put("height", 0).put("format", "");
        }
        final int[] dims = new int[]{0, 0};
        final String[] mime = new String[]{""};
        Bitmap bmp = null;
        try {
            bmp = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> {
                dims[0] = info.getSize().getWidth();
                dims[1] = info.getSize().getHeight();
                mime[0] = info.getMimeType() != null ? info.getMimeType() : "";
                int maxSide = Math.max(dims[0], dims[1]);
                if (maxSide > 64) {
                    int tw = Math.max(1, (int) Math.round(dims[0] * (64.0 / maxSide)));
                    int th = Math.max(1, (int) Math.round(dims[1] * (64.0 / maxSide)));
                    decoder.setTargetSize(tw, th);
                }
                decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            });
            boolean valid = bmp != null && dims[0] > 0 && dims[1] > 0;
            return new JSONObject()
                    .put("ok", valid)
                    .put("valid", valid)
                    .put("width", dims[0])
                    .put("height", dims[1])
                    .put("format", mime[0]);
        } catch (Throwable err) {
            return new JSONObject().put("ok", false).put("valid", false).put("width", 0).put("height", 0).put("format", "");
        } finally {
            if (bmp != null && !bmp.isRecycled()) bmp.recycle();
        }
    }

    private static byte[] renderThumbnailJpeg(ImageDecoder.Source source, int maxW, int maxH, int quality) throws Exception {
        Bitmap bmp = null;
        try {
            bmp = ImageDecoder.decodeBitmap(source, (decoder, info, src) -> {
                int w = info.getSize().getWidth();
                int h = info.getSize().getHeight();
                if (w > 0 && h > 0 && (w > maxW || h > maxH)) {
                    double scale = Math.min((double) maxW / w, (double) maxH / h);
                    int tw = Math.max(1, (int) Math.round(w * scale));
                    int th = Math.max(1, (int) Math.round(h * scale));
                    decoder.setTargetSize(tw, th);
                }
                decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
            });
            if (bmp == null) return null;
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            int clampedQ = Math.max(10, Math.min(100, quality));
            if (!bmp.compress(Bitmap.CompressFormat.JPEG, clampedQ, out)) {
                return null;
            }
            return out.toByteArray();
        } finally {
            if (bmp != null && !bmp.isRecycled()) bmp.recycle();
        }
    }

    private static JSONObject thumbnailBytes(JSONObject payload) throws Exception {
        ImageDecoder.Source source = makeImageSource(payload);
        if (source == null) {
            return new JSONObject().put("ok", false).put("error", "Unable to open image source");
        }
        int maxW = Math.max(32, payload.optInt("max_width", 950));
        int maxH = Math.max(32, payload.optInt("max_height", 950));
        int quality = payload.optInt("quality", 84);
        byte[] jpeg = renderThumbnailJpeg(source, maxW, maxH, quality);
        if (jpeg == null || jpeg.length == 0) {
            return new JSONObject().put("ok", false).put("error", "Thumbnail JPEG encoding failed");
        }
        return new JSONObject()
                .put("ok", true)
                .put("jpeg_b64", Base64.encodeToString(jpeg, Base64.NO_WRAP));
    }

    private static JSONObject thumbnailToFile(JSONObject payload) throws Exception {
        String sourcePath = payload.optString("source", "");
        String destPath = payload.optString("dest", "");
        if (sourcePath.isEmpty() || destPath.isEmpty()) {
            return new JSONObject().put("ok", false).put("error", "Missing source or dest path");
        }
        File srcFile = new File(sourcePath);
        if (!srcFile.isFile()) {
            return new JSONObject().put("ok", false).put("error", "Source image missing");
        }
        int maxW = Math.max(32, payload.optInt("max_width", 480));
        int maxH = Math.max(32, payload.optInt("max_height", 480));
        int quality = payload.optInt("quality", 85);
        byte[] jpeg = renderThumbnailJpeg(ImageDecoder.createSource(srcFile), maxW, maxH, quality);
        if (jpeg == null || jpeg.length == 0) {
            return new JSONObject().put("ok", false).put("error", "Thumbnail encoding failed");
        }
        File dstFile = new File(destPath);
        File parent = dstFile.getParentFile();
        if (parent != null) parent.mkdirs();
        File tmp = new File(parent, "." + dstFile.getName() + ".tmp");
        try (FileOutputStream fos = new FileOutputStream(tmp)) {
            fos.write(jpeg);
            fos.flush();
        }
        if (dstFile.exists()) dstFile.delete();
        if (!tmp.renameTo(dstFile)) {
            tmp.delete();
            return new JSONObject().put("ok", false).put("error", "Failed to save thumbnail");
        }
        return new JSONObject().put("ok", true);
    }

    // MARK: - MediaMetadataRetriever + MediaExtractor Video Probe & Cover

    private static String normalizeCodec(String mime) {
        if (mime == null) return "unknown";
        return switch (mime.toLowerCase()) {
            case MediaFormat.MIMETYPE_VIDEO_AVC -> "h264";
            case MediaFormat.MIMETYPE_VIDEO_HEVC -> "hevc";
            case "video/av01" -> "av1";
            case MediaFormat.MIMETYPE_VIDEO_VP9 -> "vp9";
            case MediaFormat.MIMETYPE_VIDEO_MPEG4 -> "mpeg4";
            default -> mime;
        };
    }

    private static JSONObject probeVideo(JSONObject payload) throws Exception {
        String path = payload.optString("path", "");
        File file = new File(path);
        if (path.isEmpty() || !file.isFile() || file.length() <= 0) {
            return new JSONObject().put("ok", false).put("readable", false).put("bytes", 0);
        }
        long fileSize = file.length();
        int width = 0;
        int height = 0;
        int rotation = 0;
        int bitrate = 0;
        double fps = 0.0;
        String codec = null;

        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        try {
            retriever.setDataSource(path);
            width = parseIntSafe(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH));
            height = parseIntSafe(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT));
            rotation = parseIntSafe(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION));
            bitrate = parseIntSafe(retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_BITRATE));
            String capFps = retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_CAPTURE_FRAMERATE);
            if (capFps != null && !capFps.isEmpty()) {
                try { fps = Double.parseDouble(capFps); } catch (NumberFormatException ignored) {}
            }
        } catch (Throwable ignored) {
            // Fall through to MediaExtractor check
        } finally {
            try { retriever.release(); } catch (Throwable ignored) {}
        }

        MediaExtractor extractor = new MediaExtractor();
        try {
            extractor.setDataSource(path);
            for (int i = 0; i < extractor.getTrackCount(); i++) {
                MediaFormat fmt = extractor.getTrackFormat(i);
                String mime = fmt.getString(MediaFormat.KEY_MIME);
                if (mime != null && mime.startsWith("video/")) {
                    codec = normalizeCodec(mime);
                    if (width <= 0 && fmt.containsKey(MediaFormat.KEY_WIDTH)) {
                        width = fmt.getInteger(MediaFormat.KEY_WIDTH);
                    }
                    if (height <= 0 && fmt.containsKey(MediaFormat.KEY_HEIGHT)) {
                        height = fmt.getInteger(MediaFormat.KEY_HEIGHT);
                    }
                    if (fps <= 0.0 && fmt.containsKey(MediaFormat.KEY_FRAME_RATE)) {
                        try {
                            fps = fmt.getInteger(MediaFormat.KEY_FRAME_RATE);
                        } catch (ClassCastException e) {
                            fps = fmt.getFloat(MediaFormat.KEY_FRAME_RATE);
                        }
                    }
                    break;
                }
            }
        } catch (Throwable ignored) {
        } finally {
            extractor.release();
        }

        if (rotation == 90 || rotation == 270) {
            int tmp = width;
            width = height;
            height = tmp;
        }
        boolean readable = width > 0 && height > 0;
        return new JSONObject()
                .put("ok", readable)
                .put("readable", readable)
                .put("width", width)
                .put("height", height)
                .put("fps", fps)
                .put("codec", codec != null ? codec : JSONObject.NULL)
                .put("bitrate", Math.max(0, bitrate))
                .put("bytes", fileSize);
    }

    private static JSONObject extractVideoCover(JSONObject payload) throws Exception {
        String videoPath = payload.optString("video", "");
        String coverPath = payload.optString("cover", "");
        double atSeconds = payload.optDouble("at_seconds", 0.5);
        if (videoPath.isEmpty() || coverPath.isEmpty()) {
            return new JSONObject().put("ok", false).put("error", "Missing video or cover path");
        }
        MediaMetadataRetriever retriever = new MediaMetadataRetriever();
        Bitmap frame = null;
        try {
            retriever.setDataSource(videoPath);
            long timeUs = (long) (Math.max(0.0, atSeconds) * 1_000_000.0);
            frame = retriever.getFrameAtTime(timeUs, MediaMetadataRetriever.OPTION_CLOSEST_SYNC);
            if (frame == null) {
                frame = retriever.getFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC);
            }
            if (frame == null) {
                return new JSONObject().put("ok", false).put("error", "Unable to decode video frame");
            }
            File dst = new File(coverPath);
            File parent = dst.getParentFile();
            if (parent != null) parent.mkdirs();
            try (FileOutputStream fos = new FileOutputStream(dst)) {
                if (!frame.compress(Bitmap.CompressFormat.JPEG, 88, fos)) {
                    return new JSONObject().put("ok", false).put("error", "Failed to encode cover JPEG");
                }
                fos.flush();
            }
            return new JSONObject().put("ok", dst.isFile() && dst.length() > 100);
        } finally {
            if (frame != null && !frame.isRecycled()) frame.recycle();
            try { retriever.release(); } catch (Throwable ignored) {}
        }
    }

    // MARK: - MediaExtractor + MediaMuxer Lossless Remux (Bilibili DASH MP4+M4A & Container Fixup)

    private static int findFirstTrack(MediaExtractor extractor, String mimePrefix) {
        for (int i = 0; i < extractor.getTrackCount(); i++) {
            MediaFormat fmt = extractor.getTrackFormat(i);
            String mime = fmt.getString(MediaFormat.KEY_MIME);
            if (mime != null && mime.startsWith(mimePrefix)) {
                return i;
            }
        }
        return -1;
    }

    private static void copyTrackSamples(MediaExtractor extractor, MediaMuxer muxer, int muxTrackIndex, ByteBuffer buf) {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        long lastValidPts = 0;
        while (true) {
            buf.clear();
            int sampleSize = extractor.readSampleData(buf, 0);
            if (sampleSize < 0) break;
            long pts = extractor.getSampleTime();
            if (pts < 0) {
                pts = lastValidPts;
            } else {
                lastValidPts = pts;
            }
            int sampleFlags = extractor.getSampleFlags();
            info.offset = 0;
            info.size = sampleSize;
            info.presentationTimeUs = pts;
            info.flags = ((sampleFlags & MediaExtractor.SAMPLE_FLAG_SYNC) != 0)
                    ? MediaCodec.BUFFER_FLAG_KEY_FRAME
                    : 0;
            muxer.writeSampleData(muxTrackIndex, buf, info);
            extractor.advance();
        }
    }

    private static JSONObject remuxVideoAudio(JSONObject payload) throws Exception {
        String videoPath = payload.optString("video", "");
        String audioPath = payload.optString("audio", "");
        String outputPath = payload.optString("output", "");
        if (videoPath.isEmpty() || audioPath.isEmpty() || outputPath.isEmpty()) {
            return new JSONObject().put("ok", false).put("error", "Missing video, audio, or output path");
        }
        File outFile = new File(outputPath);
        File parent = outFile.getParentFile();
        if (parent != null) parent.mkdirs();
        if (outFile.exists()) outFile.delete();

        MediaExtractor videoEx = new MediaExtractor();
        MediaExtractor audioEx = new MediaExtractor();
        MediaMuxer muxer = null;
        boolean started = false;
        try {
            videoEx.setDataSource(videoPath);
            int vIdx = findFirstTrack(videoEx, "video/");
            if (vIdx < 0) {
                return new JSONObject().put("ok", false).put("error", "No video track found");
            }
            MediaFormat vFmt = videoEx.getTrackFormat(vIdx);
            videoEx.selectTrack(vIdx);

            int aIdx = -1;
            MediaFormat aFmt = null;
            if (new File(audioPath).isFile()) {
                audioEx.setDataSource(audioPath);
                aIdx = findFirstTrack(audioEx, "audio/");
                if (aIdx >= 0) {
                    aFmt = audioEx.getTrackFormat(aIdx);
                    audioEx.selectTrack(aIdx);
                }
            }

            muxer = new MediaMuxer(outputPath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            if (vFmt.containsKey(MediaFormat.KEY_ROTATION)) {
                muxer.setOrientationHint(vFmt.getInteger(MediaFormat.KEY_ROTATION));
            }
            int muxV = muxer.addTrack(vFmt);
            int muxA = (aFmt != null) ? muxer.addTrack(aFmt) : -1;
            muxer.start();
            started = true;

            ByteBuffer buffer = ByteBuffer.allocateDirect(MUX_BUFFER_BYTES);
            copyTrackSamples(videoEx, muxer, muxV, buffer);
            if (muxA >= 0) {
                copyTrackSamples(audioEx, muxer, muxA, buffer);
            }
            muxer.stop();
            started = false;
            return new JSONObject().put("ok", outFile.isFile() && outFile.length() > 0);
        } catch (Throwable err) {
            if (outFile.exists()) outFile.delete();
            return new JSONObject().put("ok", false).put("error", err.getMessage() != null ? err.getMessage() : "Remux failed");
        } finally {
            videoEx.release();
            audioEx.release();
            if (muxer != null) {
                if (started) {
                    try { muxer.stop(); } catch (Throwable ignored) {}
                }
                try { muxer.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static JSONObject remuxContainer(JSONObject payload) throws Exception {
        String inputPath = payload.optString("input", "");
        String outputPath = payload.optString("output", "");
        if (inputPath.isEmpty() || outputPath.isEmpty()) {
            return new JSONObject().put("ok", false).put("error", "Missing input or output path");
        }
        File outFile = new File(outputPath);
        File parent = outFile.getParentFile();
        if (parent != null) parent.mkdirs();
        if (outFile.exists()) outFile.delete();

        MediaExtractor extractor = new MediaExtractor();
        MediaMuxer muxer = null;
        boolean started = false;
        try {
            extractor.setDataSource(inputPath);
            int vIdx = findFirstTrack(extractor, "video/");
            int aIdx = findFirstTrack(extractor, "audio/");
            if (vIdx < 0 && aIdx < 0) {
                return new JSONObject().put("ok", false).put("error", "No media tracks found");
            }
            muxer = new MediaMuxer(outputPath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            int muxV = -1;
            int muxA = -1;
            if (vIdx >= 0) {
                MediaFormat vFmt = extractor.getTrackFormat(vIdx);
                if (vFmt.containsKey(MediaFormat.KEY_ROTATION)) {
                    muxer.setOrientationHint(vFmt.getInteger(MediaFormat.KEY_ROTATION));
                }
                muxV = muxer.addTrack(vFmt);
            }
            if (aIdx >= 0) {
                muxA = muxer.addTrack(extractor.getTrackFormat(aIdx));
            }
            muxer.start();
            started = true;

            ByteBuffer buffer = ByteBuffer.allocateDirect(MUX_BUFFER_BYTES);
            if (vIdx >= 0 && muxV >= 0) {
                extractor.selectTrack(vIdx);
                copyTrackSamples(extractor, muxer, muxV, buffer);
                extractor.unselectTrack(vIdx);
                extractor.seekTo(0, MediaExtractor.SEEK_TO_CLOSEST_SYNC);
            }
            if (aIdx >= 0 && muxA >= 0) {
                extractor.selectTrack(aIdx);
                copyTrackSamples(extractor, muxer, muxA, buffer);
            }
            muxer.stop();
            started = false;
            return new JSONObject().put("ok", outFile.isFile() && outFile.length() > 0);
        } catch (Throwable err) {
            if (outFile.exists()) outFile.delete();
            return new JSONObject().put("ok", false).put("error", err.getMessage() != null ? err.getMessage() : "Container remux failed");
        } finally {
            extractor.release();
            if (muxer != null) {
                if (started) {
                    try { muxer.stop(); } catch (Throwable ignored) {}
                }
                try { muxer.release(); } catch (Throwable ignored) {}
            }
        }
    }

    private static int parseIntSafe(String raw) {
        if (raw == null || raw.isEmpty()) return 0;
        try {
            return Integer.parseInt(raw.trim());
        } catch (NumberFormatException ignored) {
            return 0;
        }
    }
}
