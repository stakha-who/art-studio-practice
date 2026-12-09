package studio;

import java.io.IOException;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;

interface OrderStore extends AutoCloseable {
    final class DeliveryRow {
        final String code;
        final String format;
        final Integer revision;
        final String file;
        final String hash;

        DeliveryRow(String code, String format, Integer revision, String file, String hash) {
            this.code = code;
            this.format = format;
            this.revision = revision;
            this.file = file;
            this.hash = hash;
        }
    }

    void initialize(Path schema) throws IOException, SQLException;
    void prepare(String code, String client, String title, Map<String, Brief.Item> items,
                 Workspace workspace) throws IOException, SQLException;
    void record(String order, String item, int revision, Path path, String hash) throws SQLException;
    void approve(String order, String item, int revision) throws SQLException;
    List<DeliveryRow> deliveryRows(String order) throws SQLException;
    void close() throws SQLException;
}
