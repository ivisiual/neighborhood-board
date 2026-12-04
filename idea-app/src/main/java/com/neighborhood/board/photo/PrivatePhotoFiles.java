package com.neighborhood.board.photo;

import com.neighborhood.board.security.ApiException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;

import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.MemoryCacheImageInputStream;
import java.awt.Color;
import java.awt.RenderingHints;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.channels.Channels;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.FileAttribute;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.Locale;
import java.util.Set;

@Component
public class PrivatePhotoFiles {
    static final int MAX_BYTES = 8 * 1024 * 1024;
    private static final int THUMB_EDGE = 320;
    private static final long MAX_PIXELS = 24_000_000;
    private final Path root;

    public PrivatePhotoFiles(@Value("${app.photos.root}") Path root) {
        this.root = root.toAbsolutePath().normalize();
    }

    public record Thumbnail(String originalExtension, byte[] jpeg) {}
    public record Content(MediaType mediaType, byte[] bytes) {}

    static ApiException tooLarge() { return ApiException.status(413, "PHOTO_TOO_LARGE", "图片超过上传上限。"); }
    static ApiException unsupported() { return ApiException.status(415, "UNSUPPORTED_MEDIA_TYPE", "文件格式不支持。"); }

    public Thumbnail thumbnail(byte[] bytes) {
        try (var input = new MemoryCacheImageInputStream(new ByteArrayInputStream(bytes))) {
            var readers = ImageIO.getImageReaders(input);
            if (!readers.hasNext()) throw unsupported();
            ImageReader reader = readers.next();
            try {
                String extension = switch (reader.getFormatName().toLowerCase(Locale.ROOT)) {
                    case "jpeg", "jpg" -> "jpg";
                    case "png" -> "png";
                    case "webp" -> "webp";
                    default -> throw unsupported();
                };
                reader.setInput(input, true, true);
                int w = reader.getWidth(0);
                int h = reader.getHeight(0);
                if (w <= 0 || h <= 0) throw unsupported();
                if ((long) w * h > MAX_PIXELS || Math.max(w, h) > 16384) throw tooLarge();
                // Downsample at decode time; a large phone photograph needs only a small preview.
                int sample = Math.max(1, Math.max(w, h) / THUMB_EDGE);
                var options = reader.getDefaultReadParam();
                options.setSourceSubsampling(sample, sample, 0, 0);
                BufferedImage decoded = reader.read(0, options);
                double scale = Math.min(1d, (double) THUMB_EDGE / Math.max(w, h));
                var thumb = new BufferedImage(Math.max(1, (int) Math.round(w * scale)),
                        Math.max(1, (int) Math.round(h * scale)), BufferedImage.TYPE_INT_RGB);
                var g = thumb.createGraphics();
                try {
                    g.setColor(Color.WHITE);
                    g.fillRect(0, 0, thumb.getWidth(), thumb.getHeight());
                    g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
                    g.drawImage(decoded, 0, 0, thumb.getWidth(), thumb.getHeight(), null);
                } finally {
                    g.dispose();
                    decoded.flush();
                }
                var output = new ByteArrayOutputStream();
                ImageIO.write(thumb, "jpeg", output);
                return new Thumbnail(extension, output.toByteArray());
            } finally {
                reader.dispose();
            }
        } catch (IOException | IllegalArgumentException | IndexOutOfBoundsException e) {
            throw unsupported();
        }
    }

    private Path path(String key) {
        Path target = root.resolve(key).normalize();
        if (!target.startsWith(root) || target.equals(root)) throw ApiException.notFound();
        return target;
    }

    public void write(String key, byte[] bytes) {
        Path target = path(key);
        try {
            Files.createDirectories(target.getParent(), permissions("rwx------"));
            try (var channel = Files.newByteChannel(target, Set.of(StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE),
                    permissions("rw-------"))) {
                Channels.newOutputStream(channel).write(bytes);
            }
        } catch (IOException e) {
            throw new UncheckedIOException("无法写入私有图片卷", e);
        }
    }

    private FileAttribute<?>[] permissions(String mode) {
        if (!root.getFileSystem().supportedFileAttributeViews().contains("posix")) return new FileAttribute<?>[0];
        return new FileAttribute<?>[]{PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString(mode))};
    }

    public void delete(String key) {
        try {
            Files.deleteIfExists(path(key));
        } catch (IOException e) {
            throw new UncheckedIOException("无法清理私有图片卷", e);
        }
    }

    public Content read(String key) {
        var target = path(key);
        try {
            if (!Files.isRegularFile(target)) throw ApiException.notFound();
            String name = target.getFileName().toString().toLowerCase(Locale.ROOT);
            MediaType media = name.endsWith(".png") ? MediaType.IMAGE_PNG :
                    name.endsWith(".webp") ? MediaType.valueOf("image/webp") : MediaType.IMAGE_JPEG;
            return new Content(media, Files.readAllBytes(target));
        } catch (IOException e) {
            throw new UncheckedIOException("无法读取私有图片卷", e);
        }
    }
}
