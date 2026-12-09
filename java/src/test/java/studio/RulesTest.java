package studio;

import java.awt.image.BufferedImage;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Map;
import javax.imageio.ImageIO;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RulesTest {
    @TempDir
    Path root;

    private Path brief(String text) throws IOException {
        return Files.write(root.resolve("brief.tsv"), text.getBytes(StandardCharsets.UTF_8));
    }

    @Test
    void readsBomAndKeepsOrderAndInternalSpaces() throws IOException {
        Path file = brief("\ufeffcode\ttitle\tformat\r\n B \t\u00a0Синий  лес\u202f\tPNG \r\nA\tFall\tJPEG\r\n");
        Map<String, Brief.Item> rows = Brief.read(file);
        assertEquals(Arrays.asList("B", "A"), new ArrayList<>(rows.keySet()));
        assertEquals(new Brief.Item("Синий  лес", "PNG"), rows.get("B"));
    }

    @Test
    void rejectsWrongHeader() throws IOException {
        Path file = brief("title\tcode\tformat\nFrame\tX\tPNG");
        assertThrows(IllegalArgumentException.class, () -> Brief.read(file));
    }

    @Test
    void rejectsEmptyBrief() throws IOException {
        Path file = brief("code\ttitle\tformat\n\n \n");
        assertThrows(IllegalArgumentException.class, () -> Brief.read(file));
    }

    @ParameterizedTest
    @ValueSource(strings = {" X \tNew\tJPEG", "B\tNew\tBMP", "B\tNew\tPNG\textra", "B\t\u202f\tPNG"})
    void rejectsInvalidThirdRow(String row) throws IOException {
        Path file = brief("code\ttitle\tformat\nX\tFrame\tPNG\n" + row);
        IllegalArgumentException error = assertThrows(IllegalArgumentException.class, () -> Brief.read(file));
        assertTrue(error.getMessage().contains("row 3"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "x", "A/B", "A B", "_A", "A12345678901234567890123456789012"})
    void rejectsInvalidCodes(String code) {
        assertThrows(IllegalArgumentException.class, () -> Brief.checkedCode(code));
    }

    @Test
    void acceptsBoundaryValues() {
        String code = "A12345678901234567890123456789_-";
        assertEquals(code, Brief.checkedCode(code));
        assertEquals(1, Brief.checkedRevision("1"));
        assertEquals(Integer.MAX_VALUE, Brief.checkedRevision("2147483647"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"0", "-1", "01", "+2", "1.5", "2147483648"})
    void rejectsInvalidRevision(String value) {
        assertThrows(IllegalArgumentException.class, () -> Brief.checkedRevision(value));
    }

    @Test
    void checksExtensionAndContents() throws IOException {
        Path file = root.resolve("frame.PNG");
        BufferedImage image = new BufferedImage(320, 240, BufferedImage.TYPE_INT_RGB);
        assertTrue(ImageIO.write(image, "png", file.toFile()));
        assertTrue(FileFormat.fromName("PNG").matches(file));
        assertFalse(FileFormat.fromName("JPEG").matches(file));
        assertTrue(ImageIO.write(image, "jpeg", file.toFile()));
        assertFalse(FileFormat.fromName("PNG").matches(file));
        assertThrows(IllegalArgumentException.class, () -> FileFormat.fromName("BMP"));
    }

    @Test
    void removesOnlyNewEmptyFoldersOnRollback() throws IOException {
        Path order = Files.createDirectory(root.resolve("ORDER"));
        Path keep = Files.createDirectory(order.resolve("KEEP"));
        Path empty = Files.createDirectory(order.resolve("EMPTY"));
        Path artwork = Files.write(keep.resolve("one.png"), new byte[] {1});
        Workspace.undoPreparation(Arrays.asList(keep, empty), new IOException());
        assertTrue(Files.isRegularFile(artwork));
        assertFalse(Files.exists(empty));
        assertTrue(Files.isDirectory(order));
    }
}
