package studio;

import java.io.IOException;
import java.nio.file.NoSuchFileException;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

final class StudioService {
    static final class Delivery {
        final List<String> issues = new ArrayList<>();
        final List<String> files = new ArrayList<>();
    }

    private final OrderStore store;

    StudioService(OrderStore store) {
        this.store = store;
    }

    int prepare(Path root, String order, String client, String title, Path brief) throws IOException, SQLException {
        Brief.checkedCode(order);
        client = Brief.clean(client);
        title = Brief.clean(title);
        if (client.isEmpty() || title.isEmpty()) {
            throw new IllegalArgumentException("Enter both client and order title");
        }
        Map<String, Brief.Item> items = Brief.read(brief);
        store.prepare(order, client, title, items, new Workspace(root));
        return items.size();
    }

    void record(Path root, String order, String item, int revision, String name) throws IOException, SQLException {
        Path path = new Workspace(root).artwork(order, item, name);
        store.record(order, item, revision, path, Workspace.digest(path));
    }

    Delivery checkDelivery(Path root, String order) throws IOException, SQLException {
        Brief.checkedCode(order);
        Workspace workspace = new Workspace(root);
        Delivery result = new Delivery();
        for (OrderStore.DeliveryRow row : store.deliveryRows(order)) {
            String problem = deliveryProblem(workspace, order, row);
            if (problem != null) {
                result.issues.add(String.join("\t", "BLOCKED", row.code, problem));
            } else {
                String path = String.join("/", order, row.code, row.file);
                result.files.add(String.join("\t", "FILE", row.code, row.revision.toString(), path, row.hash));
            }
        }
        return result;
    }

    private static String deliveryProblem(Workspace workspace, String order, OrderStore.DeliveryRow row)
            throws IOException {
        if (row.revision == null) {
            return "NOT_APPROVED";
        }
        try {
            Path path = workspace.artwork(order, row.code, row.file);
            if (!FileFormat.fromName(row.format).matches(path)) {
                return "BAD_FORMAT";
            }
            return row.hash.equals(Workspace.digest(path)) ? null : "CHANGED_FILE";
        } catch (NoSuchFileException missing) {
            return "MISSING_FILE";
        }
    }
}
