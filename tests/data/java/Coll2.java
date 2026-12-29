import java.util.*;
import java.util.stream.*;

public class Coll2 {
    static class LRU<K, V> extends LinkedHashMap<K, V> {
        private final int cap;
        LRU(int cap) { super(16, 0.75f, true); this.cap = cap; }
        @Override protected boolean removeEldestEntry(Map.Entry<K, V> e) { return size() > cap; }
    }
    record Emp(String name, String dept, double pay, int age) {}
    public static void main(String[] args) {
        Map<String, Integer> m = new HashMap<>();
        for (String w : "the quick brown fox jumps over the lazy dog and runs away from the angry bear today".split(" ")) m.merge(w, 1, Integer::sum);
        System.out.println(m);
        for (Map.Entry<String, Integer> e : m.entrySet()) if (e.getValue() > 1) e.setValue(e.getValue() * 100);
        System.out.println(m.get("the") + " " + m.keySet() + " " + m.values());
        Map<Character, List<String>> byC = new TreeMap<>(Comparator.reverseOrder());
        for (String w : m.keySet()) byC.computeIfAbsent(w.charAt(0), k -> new ArrayList<>()).add(w);
        byC.values().forEach(Collections::sort);
        System.out.println(byC);
        LRU<Integer, String> lru = new LRU<>(3);
        for (int i = 0; i < 5; i++) { lru.put(i, "v" + i); lru.get(2); }
        System.out.println(lru + " " + lru.size());
        Set<Long> ls = new HashSet<>();
        for (long i = 1; i < 1L << 40; i *= 37) ls.add(i);
        System.out.println(ls + " " + ls.contains(37L) + " " + ls.contains(37));
        List<Integer> li = new ArrayList<>(List.of(5, 3, 8, 1, 9, 2));
        li.remove(Integer.valueOf(8)); li.remove(0);
        System.out.println(li + " " + li.indexOf(9) + " " + li.subList(1, 3));
        li.subList(1, 3).clear();
        System.out.println(li);
        try { for (Integer x : li) if (x == 3) li.add(4); } catch (ConcurrentModificationException e) { System.out.println("CME " + e.getMessage()); }
        PriorityQueue<int[]> pq = new PriorityQueue<>((a, b) -> a[1] != b[1] ? Integer.compare(a[1], b[1]) : b[0] - a[0]);
        for (int i = 0; i < 8; i++) pq.offer(new int[]{i, (i * 7) % 4});
        StringBuilder sb = new StringBuilder();
        while (!pq.isEmpty()) { int[] t = pq.poll(); sb.append(t[0]).append(':').append(t[1]).append(' '); }
        System.out.println(sb.toString().trim());
        PriorityQueue<Integer> pi = new PriorityQueue<>(Arrays.asList(9, 4, 7, 1, 8, 2)); pi.add(0); pi.remove(7);
        System.out.println(pi);
        Deque<Character> st = new ArrayDeque<>();
        for (char c : "a{b[c]}".toCharArray()) { if ("{[".indexOf(c) >= 0) st.push(c); else if ("}]".indexOf(c) >= 0) System.out.print(st.pop() + "" + c + " "); }
        System.out.println(st.isEmpty());
        List<Emp> es = List.of(new Emp("Ann", "eng", 120.5, 30), new Emp("Bob", "ops", 80, 45), new Emp("Cid", "eng", 99.25, 28), new Emp("Dee", "hr", 70, 51), new Emp("Eve", "ops", 85, 33));
        System.out.println(es.stream().collect(Collectors.groupingBy(Emp::dept, Collectors.averagingDouble(Emp::pay))));
        TreeMap<String, String> gt = es.stream().collect(Collectors.groupingBy(Emp::dept, TreeMap::new, Collectors.mapping(Emp::name, Collectors.joining("|", "<", ">")))); System.out.println(gt);
        System.out.println(es.stream().collect(Collectors.partitioningBy(e -> e.age() > 32, Collectors.counting())));
        System.out.println(es.stream().sorted(Comparator.comparing(Emp::dept).thenComparing(Emp::pay, Comparator.reverseOrder())).map(Emp::name).collect(Collectors.toList()));
        System.out.println(es.stream().mapToDouble(Emp::pay).sum() + " " + es.stream().mapToInt(Emp::age).summaryStatistics());
        System.out.println(es.stream().max(Comparator.comparingInt(Emp::age)).get());
        System.out.println(IntStream.rangeClosed(1, 5).mapToObj(i -> "x".repeat(i)).collect(Collectors.joining(",")));
        System.out.println(Stream.iterate(1, x -> x * 3).limit(8).map(String::valueOf).collect(Collectors.toList()) + " " + IntStream.of(3, 1, 2).boxed().sorted(Collections.reverseOrder()).toList());
        System.out.println(Arrays.stream(new int[]{1, 2, 3, 4}).filter(x -> x % 2 == 0).average().getAsDouble() + " " + Stream.of("b", "a", "c").reduce("", String::concat) + " " + "hello".chars().filter(c -> c == 'l').count());
        TreeMap<Integer, String> tm = new TreeMap<>(Map.of(1, "a", 5, "e", 9, "i"));
        System.out.println(tm.floorKey(6) + " " + tm.ceilingEntry(6) + " " + tm.headMap(5) + " " + tm.tailMap(5) + " " + tm.descendingMap() + " " + tm.firstEntry().getValue() + " " + tm.higherKey(9));
        List<List<Integer>> tri = new ArrayList<>();
        for (int i = 0; i < 5; i++) { List<Integer> row = new ArrayList<>(); for (int j = 0; j <= i; j++) row.add(j == 0 || j == i ? 1 : tri.get(i - 1).get(j - 1) + tri.get(i - 1).get(j)); tri.add(row); }
        System.out.println(tri);
        Integer[] boxed = {3, 1, 2}; Arrays.sort(boxed, (a, b) -> b - a); System.out.println(Arrays.toString(boxed));
        String[] words = {"pear", "Apple", "fig"}; Arrays.sort(words, String.CASE_INSENSITIVE_ORDER); System.out.println(String.join(",", words));
        Iterator<Integer> it = li.iterator(); while (it.hasNext()) if (it.next() % 2 == 1) it.remove(); System.out.println(li);
        try { List.of(1).add(2); } catch (UnsupportedOperationException e) { System.out.println("UOE " + e.getMessage()); }
        long total = 0; for (Map.Entry<String, Integer> e : new TreeMap<>(m).entrySet()) total = total * 31 + e.getKey().hashCode() * (long) e.getValue(); System.out.println(total);
    }
}
