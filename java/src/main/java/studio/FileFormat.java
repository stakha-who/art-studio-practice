package studio;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.Iterator;
import java.util.zip.CRC32;
import java.util.zip.DataFormatException;
import java.util.zip.Inflater;
import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.FileImageInputStream;

abstract class FileFormat {
    private static final FileFormat PNG = new PngFormat();
    private static final FileFormat JPEG = new JpegFormat();

    private final List<String> extensions;

    FileFormat(String... extensions) {
        this.extensions = Arrays.asList(extensions);
    }

    static boolean supported(String name) {
        return "PNG".equals(name) || "JPEG".equals(name);
    }

    static FileFormat fromName(String name) {
        switch (name) {
            case "PNG":
                return PNG;
            case "JPEG":
                return JPEG;
            default:
                throw new IllegalArgumentException("Unsupported format: " + name);
        }
    }

    final boolean matches(Path path) throws IOException {
        String name = path.getFileName().toString().toLowerCase(Locale.ROOT);
        int dot = name.lastIndexOf('.');
        if (dot < 1 || !extensions.contains(name.substring(dot))) {
            return false;
        }
        if (!matchesSignature(path)) {
            return false;
        }
        try (FileImageInputStream stream = new FileImageInputStream(path.toFile())) {
            Iterator<ImageReader> readers = ImageIO.getImageReaders(stream);
            if (!readers.hasNext()) {
                return false;
            }
            ImageReader reader = readers.next();
            boolean[] warning = {false};
            try {
                reader.addIIOReadWarningListener((source, message) -> warning[0] = true);
                reader.setInput(stream);
                return reader.read(0) != null && !warning[0];
            } catch (IOException | RuntimeException invalid) {
                return false;
            } finally {
                reader.dispose();
            }
        }
    }

    abstract boolean matchesSignature(Path path) throws IOException;
}

final class PngFormat extends FileFormat {
    private static final int[][] FULL_IMAGE = {{0, 0, 1, 1}};
    private static final int[][] ADAM7 = {
        {0, 0, 8, 8}, {4, 0, 8, 8}, {0, 4, 4, 8}, {2, 0, 4, 4},
        {0, 2, 2, 4}, {1, 0, 2, 2}, {0, 1, 1, 2}
    };

    PngFormat() {
        super(".png");
    }

    @Override
    boolean matchesSignature(Path path) throws IOException {
        Inflater decoder = new Inflater();
        try (RandomAccessFile file = new RandomAccessFile(path.toFile(), "r")) {
            long remaining = readHeader(file);
            return remaining >= 0 && readChunks(file, decoder, remaining);
        } catch (DataFormatException | EOFException | ArithmeticException invalid) {
            return false;
        } finally {
            decoder.end();
        }
    }

    private static int bitsPerPixel(int color, int depth) {
        switch (color) {
            case 0:
                return depth == 1 || depth == 2 || depth == 4 || depth == 8 || depth == 16 ? depth : 0;
            case 2:
                return depth == 8 || depth == 16 ? depth * 3 : 0;
            case 3:
                return depth == 1 || depth == 2 || depth == 4 || depth == 8 ? depth : 0;
            case 4:
                return depth == 8 || depth == 16 ? depth * 2 : 0;
            case 6:
                return depth == 8 || depth == 16 ? depth * 4 : 0;
            default:
                return 0;
        }
    }

    private static long readHeader(RandomAccessFile file) throws IOException {
        if (file.readLong() != 0x89504E470D0A1A0AL || file.readInt() != 13) {
            return -1;
        }
        byte[] header = new byte[17];
        file.readFully(header);
        CRC32 crc = new CRC32();
        crc.update(header);
        if ((int) crc.getValue() != file.readInt()) {
            return -1;
        }
        ByteBuffer values = ByteBuffer.wrap(header);
        if (values.getInt() != 0x49484452) {
            return -1;
        }
        int width = values.getInt();
        int height = values.getInt();
        int depth = values.get() & 255;
        int color = values.get() & 255;
        int compression = values.get() & 255;
        int filtering = values.get() & 255;
        int interlace = values.get() & 255;
        int bits = bitsPerPixel(color, depth);
        if (width <= 0 || height <= 0 || bits == 0 || compression != 0 || filtering != 0 || interlace > 1) {
            return -1;
        }
        long bytes = 0;
        for (int[] pass : interlace == 0 ? FULL_IMAGE : ADAM7) {
            long columns = ((long) width - pass[0] + pass[2] - 1) / pass[2];
            long rows = ((long) height - pass[1] + pass[3] - 1) / pass[3];
            if (columns > 0 && rows > 0) {
                long rowBytes = (columns * bits + 7) / 8 + 1;
                bytes = Math.addExact(bytes, Math.multiplyExact(rows, rowBytes));
            }
        }
        return bytes;
    }

    private static boolean readChunks(RandomAccessFile file, Inflater decoder, long remaining)
            throws IOException, DataFormatException {
        byte[] buffer = new byte[8192];
        byte[] output = new byte[65536];
        boolean started = false;
        boolean closed = false;
        boolean padded = false;
        while (file.length() - file.getFilePointer() >= 12) {
            int length = file.readInt();
            if (length < 0 || length > file.length() - file.getFilePointer() - 8) {
                return false;
            }
            CRC32 crc = new CRC32();
            file.readFully(buffer, 0, 4);
            crc.update(buffer, 0, 4);
            String kind = new String(buffer, 0, 4, StandardCharsets.US_ASCII);
            boolean data = "IDAT".equals(kind);
            if ("IHDR".equals(kind) || (data && (closed || padded))) {
                return false;
            }
            if (data) {
                started = true;
            } else if (started) {
                closed = true;
            }
            for (int unread = length; unread > 0;) {
                int size = Math.min(unread, buffer.length);
                file.readFully(buffer, 0, size);
                crc.update(buffer, 0, size);
                unread -= size;
                if (data) {
                    if (decoder.finished()) {
                        padded = true;
                    } else {
                        decoder.setInput(buffer, 0, size);
                        remaining = inflate(decoder, output, remaining);
                        if (remaining < 0) {
                            return false;
                        }
                        padded = decoder.finished() && decoder.getRemaining() != 0;
                    }
                }
            }
            if ((int) crc.getValue() != file.readInt()) {
                return false;
            }
            if ("IEND".equals(kind)) {
                return length == 0 && decoder.finished() && remaining == 0 && file.getFilePointer() == file.length();
            }
        }
        return false;
    }

    private static long inflate(Inflater decoder, byte[] output, long remaining) throws DataFormatException {
        while (!decoder.finished()) {
            int count = decoder.inflate(output);
            remaining -= count;
            if (remaining < 0 || decoder.needsDictionary()) {
                return -1;
            }
            if (count == 0) {
                return decoder.finished() || decoder.needsInput() ? remaining : -1;
            }
        }
        return remaining;
    }
}

final class JpegFormat extends FileFormat {
    JpegFormat() {
        super(".jpg", ".jpeg");
    }

    @Override
    boolean matchesSignature(Path path) throws IOException {
        try (DataInputStream file = new DataInputStream(new BufferedInputStream(Files.newInputStream(path)))) {
            if (file.readUnsignedShort() != 0xFFD8) {
                return false;
            }
            boolean inScan = false;
            boolean sawScan = false;
            while (true) {
                int marker = nextMarker(file, inScan);
                if (marker <= 0 || marker == 0xD8 || isRestart(marker)) {
                    return false;
                }
                if (marker == 0xD9) {
                    return sawScan && file.read() == -1;
                }
                if (marker == 0x01) {
                    continue;
                }
                int length = file.readUnsignedShort();
                if (length < 2 || file.skipBytes(length - 2) != length - 2) {
                    return false;
                }
                inScan = marker == 0xDA;
                sawScan |= inScan;
            }
        } catch (EOFException invalid) {
            return false;
        }
    }

    private static boolean isRestart(int marker) {
        return marker >= 0xD0 && marker <= 0xD7;
    }

    private static int nextMarker(DataInputStream file, boolean inScan) throws IOException {
        while (true) {
            int value = file.read();
            if (inScan) {
                while (value >= 0 && value != 0xFF) {
                    value = file.read();
                }
            }
            if (value != 0xFF) {
                return -1;
            }
            do {
                value = file.read();
            } while (value == 0xFF);
            if (!inScan || (value != 0 && !isRestart(value))) {
                return value;
            }
        }
    }
}
