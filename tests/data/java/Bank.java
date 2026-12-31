import java.util.*;
import java.util.function.*;
import java.util.stream.*;

public class Bank {
    enum Kind { DEPOSIT, WITHDRAW, TRANSFER; boolean moves() { return this == TRANSFER; } }
    sealed interface Event permits Dep, Wd, Tr {}
    record Dep(String to, long cents) implements Event { Dep { if (cents <= 0) throw new IllegalArgumentException("bad amount " + cents); } }
    record Wd(String from, long cents) implements Event {}
    record Tr(String from, String to, long cents) implements Event { static Tr of(String s) { String[] p = s.split(">"); return new Tr(p[0], p[1], Long.parseLong(p[2])); } }
    static class InsufficientFunds extends Exception {
        private final long missing;
        InsufficientFunds(String who, long missing) { super(who + " is short by " + fmt(missing)); this.missing = missing; }
        long getMissing() { return missing; }
    }
    static String fmt(long c) { return (c < 0 ? "-" : "") + "$" + Math.abs(c) / 100 + "." + String.format("%02d", Math.abs(c) % 100); }
    private final Map<String, Long> accounts = new LinkedHashMap<>();
    private final List<Event> log = new LinkedList<>();
    private final EnumMap<Kind, Integer> stats = new EnumMap<>(Kind.class);
    private final List<Consumer<Event>> listeners = new ArrayList<>();
    void listen(Consumer<Event> c) { listeners.add(c); }
    private void take(String who, long c) throws InsufficientFunds {
        long have = accounts.getOrDefault(who, 0L);
        if (have < c) throw new InsufficientFunds(who, c - have);
        accounts.put(who, have - c);
    }
    void apply(Event e) throws InsufficientFunds {
        Kind k;
        if (e instanceof Dep d) { accounts.merge(d.to(), d.cents(), Long::sum); k = Kind.DEPOSIT; }
        else if (e instanceof Wd w) { take(w.from(), w.cents()); k = Kind.WITHDRAW; }
        else { Tr t = (Tr) e; take(t.from(), t.cents()); accounts.merge(t.to(), t.cents(), Long::sum); k = Kind.TRANSFER; }
        log.add(e); stats.merge(k, 1, Integer::sum);
        listeners.forEach(l -> l.accept(e));
    }
    public static void main(String[] args) {
        Bank b = new Bank(); int[] seen = {0}; b.listen(e -> seen[0]++); b.listen(e -> { if (e instanceof Tr) System.out.println("  moved " + e); });
        List<Supplier<Event>> todo = List.of(() -> new Dep("ann", 10050), () -> new Dep("bob", 500), () -> Tr.of("ann>bob>2575"), () -> new Wd("bob", 99999), () -> new Dep("cy", -5), () -> Tr.of("ann>zed"), () -> Tr.of("ann>zed>1x"), () -> new Wd("ann", 7475));
        for (Supplier<Event> s : todo) {
            try { b.apply(s.get()); }
            catch (InsufficientFunds ex) { System.out.println(ex.getMessage() + " / " + ex.getMissing()); }
            catch (IllegalArgumentException | ArrayIndexOutOfBoundsException ex) { System.out.println(ex); }
        }
        System.out.println(b.accounts + " " + b.stats + " " + seen[0] + " " + b.log.size() + " " + b.log.get(1));
        System.out.println(b.accounts.entrySet().stream().sorted(Map.Entry.<String, Long>comparingByValue().reversed()).map(e -> e.getKey() + "=" + fmt(e.getValue())).collect(Collectors.joining(", ", "[", "]")));
        System.out.println(Arrays.stream(Kind.values()).filter(Kind::moves).map(Enum::name).findFirst().orElse("none") + fmt(-1234));
        Map<Boolean, List<Long>> parts = b.accounts.values().stream().collect(Collectors.partitioningBy(v -> v > 0)); System.out.println(parts);
        Optional<Event> big = b.log.stream().filter(e -> e instanceof Dep d && d.cents() > 1000).findAny(); System.out.println(big.map(Object::toString).orElseGet(() -> "?") + " " + big.isPresent());
    }
}
