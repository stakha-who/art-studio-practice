package studio;

import java.io.IOException;
import java.io.PrintStream;
import java.io.UnsupportedEncodingException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Paths;
import java.sql.SQLException;
import java.util.Arrays;

public final class Main {
    private Main() {
    }

    public static void main(String[] args) throws UnsupportedEncodingException {
        if (System.console() == null) {
            System.setOut(new PrintStream(System.out, true, StandardCharsets.UTF_8.name()));
            System.setErr(new PrintStream(System.err, true, StandardCharsets.UTF_8.name()));
        }
        System.exit(run(args));
    }

    private static int run(String[] args) {
        if (args.length == 0) {
            System.err.println("ERROR: Missing command");
            return 1;
        }
        if ("--help".equals(args[0]) || "-h".equals(args[0])) {
            printUsage();
            return 0;
        }
        if (args.length > 1 && !"init".equals(args[0]) && "--".equals(args[1])) {
            String command = args[0];
            args = Arrays.copyOfRange(args, 1, args.length);
            args[0] = command;
        }
        try {
            validateArgumentCount(args);
            try (OrderStore store = new PostgresOrderStore()) {
                StudioService service = new StudioService(store);
                switch (args[0]) {
                    case "init":
                        store.initialize(Paths.get("database", "schema.sql"));
                        System.out.println("INITIALIZED");
                        return 0;
                    case "prepare":
                        int count = service.prepare(Paths.get(args[1]), args[2], args[3], args[4],
                            Paths.get(args[5]));
                        System.out.printf("PREPARED\t%s\t%d%n", args[2], count);
                        return 0;
                    case "add-version":
                        int revision = Brief.checkedRevision(args[4]);
                        service.record(Paths.get(args[1]), args[2], args[3], revision, args[5]);
                        System.out.printf("RECORDED\t%s\t%d%n", args[3], revision);
                        return 0;
                    case "approve-version":
                        int approved = Brief.checkedRevision(args[3]);
                        store.approve(Brief.checkedCode(args[1]), Brief.checkedCode(args[2]), approved);
                        System.out.printf("APPROVED\t%s\t%d%n", args[2], approved);
                        return 0;
                    default:
                        StudioService.Delivery delivery = service.checkDelivery(Paths.get(args[1]), args[2]);
                        if (!delivery.issues.isEmpty()) {
                            delivery.issues.forEach(System.out::println);
                            return 2;
                        }
                        System.out.printf("READY\t%s\t%d%n", args[2], delivery.files.size());
                        delivery.files.forEach(System.out::println);
                        return 0;
                }
            }
        } catch (IOException | IllegalArgumentException | SQLException error) {
            System.err.println("ERROR: " + error.getMessage());
            return 1;
        }
    }

    private static void validateArgumentCount(String[] args) {
        int expected;
        switch (args[0]) {
            case "init":
                expected = 1;
                break;
            case "prepare":
            case "add-version":
                expected = 6;
                break;
            case "approve-version":
                expected = 4;
                break;
            case "check-delivery":
                expected = 3;
                break;
            default:
                throw new IllegalArgumentException("Unknown command: " + args[0]);
        }
        if (args.length != expected) {
            throw new IllegalArgumentException("Wrong number of arguments");
        }
    }

    private static void printUsage() {
        System.out.println("init");
        System.out.println("prepare ROOT ORDER CLIENT TITLE BRIEF");
        System.out.println("add-version ROOT ORDER ITEM REVISION FILE");
        System.out.println("approve-version ORDER ITEM REVISION");
        System.out.println("check-delivery ROOT ORDER");
    }
}
