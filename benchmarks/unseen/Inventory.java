import java.util.*;

public class Main {
    static class Item {
        final String name; int count; final long price;
        Item(String name, int count, long price) { this.name = name; this.count = count; this.price = price; }
        long worth() { return count * price; }
        @Override public String toString() { return name + "x" + count; }
    }
    private final List<Item> items = new ArrayList<>();
    void add(String name, int count, long price) {
        for (Item i : items) if (i.name.equals(name)) { i.count += count; return; }
        items.add(new Item(name, count, price));
    }
    long total() { long t = 0; for (Item i : items) t += i.worth(); return t; }
    Item best() { Item b = items.get(0); for (Item i : items) if (i.worth() > b.worth()) b = i; return b; }
    public static void main(String[] args) {
        Main inv = new Main();
        inv.add("nut", 10, 5); inv.add("bolt", 3, 40); inv.add("nut", 7, 5);
        System.out.println(inv.total() + " " + inv.best());
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < inv.items.size(); i++) { if (i > 0) sb.append(", "); sb.append(inv.items.get(i)); }
        System.out.println(sb);
        System.out.printf("%5d|%-6s|%.2f%n", 42, "ab", 2.5);
    }
}
