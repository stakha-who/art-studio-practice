package studio;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Pattern;

final class Brief {
    private static final Pattern CODE = Pattern.compile("[A-Z0-9][A-Z0-9_-]{0,31}");

    static String clean(String value) {
        int start = 0;
        int end = value.length();
        while (start < end && isPadding(value.charAt(start))) {
            start++;
        }
        while (end > start && isPadding(value.charAt(end - 1))) {
            end--;
        }
        return value.substring(start, end);
    }

    private static boolean isPadding(char c) {
        return Character.isWhitespace(c) || Character.isSpaceChar(c) || c == '\u0085';
    }

    static final class Item {
        final String title;
        final String format;

        Item(String title, String format) {
            this.title = title;
            this.format = format;
        }

        @Override
        public boolean equals(Object other) {
            if (!(other instanceof Item)) {
                return false;
            }
            Item item = (Item) other;
            return title.equals(item.title) && format.equals(item.format);
        }

        @Override
        public int hashCode() {
            return Objects.hash(title, format);
        }
    }

    static String checkedCode(String code) {
        if (!CODE.matcher(code).matches()) {
            throw new IllegalArgumentException("Invalid code: " + code);
        }
        return code;
    }

    static int checkedRevision(String number) {
        if (!number.matches("[1-9][0-9]{0,9}") || Long.parseLong(number) > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("Revision must be between 1 and 2147483647");
        }
        return Integer.parseInt(number);
    }

    static Map<String, Item> read(Path path) throws IOException {
        List<String> lines = Files.readAllLines(path, StandardCharsets.UTF_8);
        if (lines.isEmpty() || !lines.get(0).replaceFirst("^\uFEFF", "").equals("code\ttitle\tformat")) {
            throw new IllegalArgumentException("Expected TSV header: code, title, format");
        }
        Map<String, Item> items = new LinkedHashMap<>();
        for (int index = 1; index < lines.size(); index++) {
            int number = index + 1;
            String line = lines.get(index);
            if (line.indexOf('\t') < 0 && clean(line).isEmpty()) {
                continue;
            }
            String[] fields = line.split("\t", -1);
            if (fields.length != 3 || line.indexOf('\0') >= 0) {
                throw new IllegalArgumentException("Invalid brief row " + number);
            }
            String code = clean(fields[0]);
            String title = clean(fields[1]);
            String format = clean(fields[2]);
            if (!CODE.matcher(code).matches() || items.containsKey(code) || title.isEmpty()
                    || !FileFormat.supported(format)) {
                throw new IllegalArgumentException("Invalid or duplicate deliverable in row " + number + ": " + code);
            }
            items.put(code, new Item(title, format));
        }
        if (items.isEmpty()) {
            throw new IllegalArgumentException("Brief has no deliverables");
        }
        return items;
    }
}
