package studio;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;

final class PostgresOrderStore implements OrderStore {
    private final Connection connection;

    PostgresOrderStore() throws SQLException {
        String url = "jdbc:postgresql://" + environment("PGHOST", "127.0.0.1")
            + ":" + environment("PGPORT", "5432") + "/" + environment("PGDATABASE", "studio_practice");
        Properties properties = new Properties();
        properties.setProperty("user", environment("PGUSER", "postgres"));
        properties.setProperty("password", environment("PGPASSWORD", ""));
        properties.setProperty("connectTimeout", "5");
        connection = DriverManager.getConnection(url, properties);
    }

    private static String environment(String key, String fallback) {
        String value = System.getenv(key);
        return value == null ? fallback : value;
    }

    @Override
    public void initialize(Path schema) throws IOException, SQLException {
        String ddl = new String(Files.readAllBytes(schema), StandardCharsets.UTF_8);
        try (Statement statement = connection.createStatement()) {
            statement.execute(ddl);
        }
    }

    private PreparedStatement statement(String sql, Object... parameters) throws SQLException {
        PreparedStatement prepared = connection.prepareStatement(sql);
        try {
            for (int index = 0; index < parameters.length; index++) {
                prepared.setObject(index + 1, parameters[index]);
            }
            return prepared;
        } catch (SQLException error) {
            prepared.close();
            throw error;
        }
    }

    private boolean exists(String sql, Object... parameters) throws SQLException {
        try (PreparedStatement prepared = statement(sql, parameters);
             ResultSet rows = prepared.executeQuery()) {
            return rows.next();
        }
    }

    private void update(String sql, Object... parameters) throws SQLException {
        try (PreparedStatement prepared = statement(sql, parameters)) {
            prepared.executeUpdate();
        }
    }

    private void lockItem(String order, String item) throws SQLException {
        if (!exists("SELECT 1 FROM deliverable WHERE order_code = ? AND code = ? FOR UPDATE", order, item)) {
            throw new IllegalArgumentException("Unknown deliverable");
        }
    }

    @Override
    public void prepare(String code, String client, String title, Map<String, Brief.Item> items,
                        Workspace workspace) throws IOException, SQLException {
        List<Path> created = new ArrayList<>();
        connection.setAutoCommit(false);
        try {
            exists("SELECT pg_advisory_xact_lock(hashtext(?))", code);
            try (PreparedStatement query = statement("SELECT client, title FROM studio_order WHERE code = ?", code);
                 ResultSet rows = query.executeQuery()) {
                if (rows.next()) {
                    if (!client.equals(rows.getString(1)) || !title.equals(rows.getString(2))
                            || !items.equals(savedItems(code))) {
                        throw new IllegalArgumentException("Order already exists with a different brief");
                    }
                } else {
                    update("INSERT INTO studio_order (code, client, title) VALUES (?, ?, ?)", code, client, title);
                    insertItems(code, items);
                }
            }
            workspace.prepare(code, items.keySet(), created);
            connection.commit();
        } catch (IOException | SQLException | RuntimeException error) {
            Workspace.undoPreparation(created, error);
            connection.rollback();
            throw error;
        } finally {
            connection.setAutoCommit(true);
        }
    }

    private Map<String, Brief.Item> savedItems(String order) throws SQLException {
        Map<String, Brief.Item> saved = new HashMap<>();
        try (PreparedStatement query = statement(
                "SELECT code, title, required_format FROM deliverable WHERE order_code = ?", order);
             ResultSet rows = query.executeQuery()) {
            while (rows.next()) {
                saved.put(rows.getString(1), new Brief.Item(rows.getString(2), rows.getString(3)));
            }
        }
        return saved;
    }

    private void insertItems(String order, Map<String, Brief.Item> items) throws SQLException {
        try (PreparedStatement insert = connection.prepareStatement(
                "INSERT INTO deliverable (order_code, code, title, required_format) VALUES (?, ?, ?, ?)")) {
            for (Map.Entry<String, Brief.Item> entry : items.entrySet()) {
                insert.setString(1, order);
                insert.setString(2, entry.getKey());
                insert.setString(3, entry.getValue().title);
                insert.setString(4, entry.getValue().format);
                insert.addBatch();
            }
            insert.executeBatch();
        }
    }

    @FunctionalInterface
    private interface DatabaseAction {
        void run() throws SQLException;
    }

    private void transaction(DatabaseAction action) throws SQLException {
        connection.setAutoCommit(false);
        try {
            action.run();
            connection.commit();
        } catch (SQLException | RuntimeException error) {
            connection.rollback();
            throw error;
        } finally {
            connection.setAutoCommit(true);
        }
    }

    private void ensureNewFile(String order, String item, Path path) throws SQLException {
        try (PreparedStatement query = statement(
                "SELECT file_name FROM artwork_version WHERE order_code = ? AND deliverable_code = ?", order, item);
             ResultSet rows = query.executeQuery()) {
            while (rows.next()) {
                String previous = rows.getString(1);
                Path prior = path.resolveSibling(previous);
                if (previous.equalsIgnoreCase(path.getFileName().toString())
                        || (Files.exists(prior) && Files.isSameFile(prior, path))) {
                    throw new IllegalArgumentException("This file already belongs to a revision");
                }
            }
        } catch (IOException error) {
            throw new SQLException("Cannot compare revision files", error);
        }
    }

    @Override
    public void record(String order, String item, int revision, Path path, String hash) throws SQLException {
        String name = path.getFileName().toString();
        transaction(() -> {
            lockItem(order, item);
            try (PreparedStatement query = statement(
                    "SELECT file_name, sha256 FROM artwork_version "
                    + "WHERE order_code = ? AND deliverable_code = ? AND revision = ?", order, item, revision);
                 ResultSet rows = query.executeQuery()) {
                if (rows.next()) {
                    if (!name.equals(rows.getString(1)) || !hash.equals(rows.getString(2))) {
                        throw new IllegalArgumentException("Revision already exists with different content");
                    }
                } else {
                    ensureNewFile(order, item, path);
                    update("INSERT INTO artwork_version (order_code, deliverable_code, revision, file_name, sha256) "
                        + "VALUES (?, ?, ?, ?, ?)", order, item, revision, name, hash);
                }
            }
        });
    }

    @Override
    public void approve(String order, String item, int revision) throws SQLException {
        transaction(() -> {
            lockItem(order, item);
            if (!exists("SELECT 1 FROM artwork_version WHERE order_code = ? AND deliverable_code = ? AND revision = ?",
                    order, item, revision)) {
                throw new IllegalArgumentException("Unknown artwork revision");
            }
            update("UPDATE artwork_version SET state = 'superseded' WHERE order_code = ? "
                + "AND deliverable_code = ? AND state = 'approved' AND revision <> ?", order, item, revision);
            update("UPDATE artwork_version SET state = 'approved' "
                + "WHERE order_code = ? AND deliverable_code = ? AND revision = ?", order, item, revision);
        });
    }

    @Override
    public List<DeliveryRow> deliveryRows(String order) throws SQLException {
        List<DeliveryRow> result = new ArrayList<>();
        try (PreparedStatement query = statement(
                "SELECT d.code, d.required_format, v.revision, v.file_name, v.sha256 "
                + "FROM deliverable d LEFT JOIN artwork_version v ON v.order_code = d.order_code "
                + "AND v.deliverable_code = d.code AND v.state = 'approved' "
                + "WHERE d.order_code = ? ORDER BY d.code COLLATE \"C\"", order);
             ResultSet rows = query.executeQuery()) {
            while (rows.next()) {
                result.add(new DeliveryRow(rows.getString(1), rows.getString(2),
                    (Integer) rows.getObject(3), rows.getString(4), rows.getString(5)));
            }
        }
        if (result.isEmpty()) {
            throw new IllegalArgumentException("Unknown order or empty delivery: " + order);
        }
        return result;
    }

    @Override
    public void close() throws SQLException {
        connection.close();
    }
}
