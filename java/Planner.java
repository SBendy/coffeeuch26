import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/** Object-oriented implementation of batch selection. */
public final class Planner {
    record Lot(long id, LocalDate received, LocalDate expiry, long free) {}
    record Pick(long id, long quantity) {}
    record Plan(List<Pick> picks, long shortage) {}

    interface SelectionPolicy {
        boolean accepts(Lot lot, LocalDate day);
        Comparator<Lot> priority();
    }

    abstract static class BatchPolicy implements SelectionPolicy {
        static final Comparator<Lot> RECEIPT_ORDER =
                Comparator.comparing(Lot::received).thenComparingLong(Lot::id);

        final boolean available(Lot lot, LocalDate day) {
            return lot.free() > 0 && !lot.received().isAfter(day);
        }
    }

    static final class FefoPolicy extends BatchPolicy {
        public boolean accepts(Lot lot, LocalDate day) {
            return available(lot, day) && lot.expiry() != null
                    && !lot.expiry().isBefore(day);
        }

        public Comparator<Lot> priority() {
            return Comparator.comparing(Lot::expiry).thenComparing(RECEIPT_ORDER);
        }
    }

    static final class FifoPolicy extends BatchPolicy {
        public boolean accepts(Lot lot, LocalDate day) {
            return available(lot, day) && lot.expiry() == null;
        }

        public Comparator<Lot> priority() {
            return RECEIPT_ORDER;
        }
    }

    private final SelectionPolicy policy;

    Planner(SelectionPolicy policy) {
        this.policy = policy;
    }

    Plan select(long quantity, List<Lot> lots, LocalDate day) {
        if (quantity <= 0) {
            throw new IllegalArgumentException("Quantity must be positive");
        }
        List<Lot> eligible = new ArrayList<>();
        for (Lot lot : lots) {
            if (policy.accepts(lot, day)) {
                eligible.add(lot);
            }
        }
        eligible.sort(policy.priority());
        List<Pick> picks = new ArrayList<>();
        long remaining = quantity;
        for (Lot lot : eligible) {
            long take = Math.min(remaining, lot.free());
            picks.add(new Pick(lot.id(), take));
            remaining -= take;
            if (remaining == 0) {
                break;
            }
        }
        return new Plan(List.copyOf(picks), remaining);
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 3) {
            throw new IllegalArgumentException("Usage: Planner COFFEE|EQUIPMENT quantity date");
        }
        SelectionPolicy policy = switch (args[0]) {
            case "COFFEE" -> new FefoPolicy();
            case "EQUIPMENT" -> new FifoPolicy();
            default -> throw new IllegalArgumentException("Unknown product kind");
        };
        List<Lot> lots = new ArrayList<>();
        try (BufferedReader input = new BufferedReader(
                new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            String row;
            while ((row = input.readLine()) != null) {
                String[] fields = row.split("\t", -1);
                LocalDate expiry = fields[2].isEmpty() ? null : LocalDate.parse(fields[2]);
                lots.add(new Lot(Long.parseLong(fields[0]), LocalDate.parse(fields[1]),
                        expiry, Long.parseLong(fields[3])));
            }
        }
        Plan plan = new Planner(policy).select(Long.parseLong(args[1]), lots, LocalDate.parse(args[2]));
        for (Pick pick : plan.picks()) {
            System.out.printf("%d\t%d%n", pick.id(), pick.quantity());
        }
        System.out.printf("SHORTAGE\t%d%n", plan.shortage());
    }
}

