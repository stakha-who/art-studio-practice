package studio;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.List;

final class Workspace {
    private static final char[] HEX = "0123456789abcdef".toCharArray();
    private final Path root;

    Workspace(Path root) {
        this.root = root;
    }

    void prepare(String order, Iterable<String> items, List<Path> created) throws IOException {
        Files.createDirectories(root);
        List<Path> directories = new ArrayList<>();
        directories.add(root.toRealPath().resolve(Brief.checkedCode(order)));
        for (String item : items) {
            directories.add(directory(order, item));
        }
        for (Path target : directories) {
            if (Files.notExists(target, LinkOption.NOFOLLOW_LINKS)) {
                Files.createDirectory(target);
                created.add(target);
            } else if (!Files.isDirectory(target, LinkOption.NOFOLLOW_LINKS)) {
                throw new IOException("Invalid work directory: " + target);
            }
        }
    }

    static void undoPreparation(List<Path> created, Exception failure) {
        for (int index = created.size() - 1; index >= 0; index--) {
            Path directory = created.get(index);
            try {
                if (Files.isDirectory(directory, LinkOption.NOFOLLOW_LINKS)) {
                    Files.delete(directory);
                }
            } catch (IOException error) {
                failure.addSuppressed(error);
            }
        }
    }

    Path artwork(String order, String item, String name) throws IOException {
        if (name.isEmpty() || name.endsWith(".") || name.endsWith(" ")
                || name.matches("(?s).*[\\\\/:*?\"<>|\\p{Cntrl}].*")) {
            throw new IllegalArgumentException("Expected a plain artwork file name");
        }
        Path directory = directory(order, item);
        Path path = directory.resolve(name);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)
                || !path.toRealPath().getParent().equals(directory)) {
            throw new NoSuchFileException(name);
        }
        return path;
    }

    private Path directory(String order, String item) throws IOException {
        Path directory = root.toRealPath();
        for (String part : new String[] {order, item}) {
            directory = directory.resolve(Brief.checkedCode(part));
            if (Files.exists(directory, LinkOption.NOFOLLOW_LINKS)) {
                if (!Files.isDirectory(directory, LinkOption.NOFOLLOW_LINKS) || !directory.toRealPath().equals(directory)) {
                    throw new IllegalArgumentException("Invalid work directory: " + part);
                }
            }
        }
        return directory;
    }

    static String digest(Path path) throws IOException {
        MessageDigest hash;
        try {
            hash = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
        try (InputStream stream = Files.newInputStream(path)) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = stream.read(buffer)) != -1) {
                hash.update(buffer, 0, read);
            }
        }
        StringBuilder result = new StringBuilder(64);
        for (byte value : hash.digest()) {
            result.append(HEX[(value & 0xff) >>> 4]);
            result.append(HEX[value & 0x0f]);
        }
        return result.toString();
    }
}
