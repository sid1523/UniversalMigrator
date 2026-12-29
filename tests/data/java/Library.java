import java.util.*; import java.util.function.*; import java.util.stream.*;
public class Library {
  enum Genre { SCIFI("Sci-Fi"), CRIME("Crime"), POETRY("Poetry"); final String label; Genre(String l) { label = l; } boolean prose() { return this != POETRY; } }
  record Book(String title, String author, int year, Genre genre) implements Comparable<Book> { Book { if (year < 0) throw new IllegalArgumentException("year " + year); } public int compareTo(Book o) { return Integer.compare(year, o.year); } String cite() { return "%s (%d)".formatted(title, year); } }
  static class NotFound extends RuntimeException { final int code; NotFound(String m, int code) { super(m); this.code = code; } }
  interface Rule { boolean ok(Book b); default Rule and(Rule o) { return b -> ok(b) && o.ok(b); } }
  private final Map<String, List<Book>> byAuthor = new TreeMap<>(); private int lookups;
  void add(Book b) { byAuthor.computeIfAbsent(b.author(), k -> new ArrayList<>()).add(b); }
  Book find(String t) { lookups++; return byAuthor.values().stream().flatMap(List::stream).filter(b -> b.title().equalsIgnoreCase(t)).findFirst().orElseThrow(() -> new NotFound("no " + t, 40 + lookups)); }
  public static void main(String[] a) {
    Library l = new Library(); l.add(new Book("Dune", "Herbert", 1965, Genre.SCIFI)); l.add(new Book("Emma's Crime", "Austen", 1815, Genre.CRIME)); l.add(new Book("Odes", "Keats", 1819, Genre.POETRY)); l.add(new Book("Heretics", "Herbert", 1984, Genre.SCIFI));
    System.out.println(l.byAuthor); System.out.println(l.find("dune").cite());
    try { l.find("x"); } catch (NotFound e) { System.out.println(e.getMessage() + " " + e.code + " " + e); }
    try { new Book("q", "q", -1, null); } catch (IllegalArgumentException e) { System.out.println(e.getMessage()); }
    Rule old = b -> b.year() < 1900; Rule prose = b -> b.genre().prose(); List<Book> all = l.byAuthor.values().stream().flatMap(Collection::stream).sorted().collect(Collectors.toList());
    for (Book b : all) if (old.and(prose).ok(b)) System.out.println(b.genre().label + ":" + b.title());
    TreeMap<Genre, Long> per = all.stream().collect(Collectors.groupingBy(b -> b.genre(), TreeMap::new, Collectors.counting())); System.out.println(per); System.out.println(all.stream().map(Book::title).collect(Collectors.joining(", ", "[", "]"))); System.out.println(all.stream().mapToInt(Book::year).average().getAsDouble());
    Collections.sort(all, Comparator.comparing(Book::author).thenComparing(Comparator.reverseOrder())); System.out.println(all.get(1)); System.out.println(Genre.valueOf("CRIME").ordinal() + " " + Arrays.toString(Genre.values()) + " " + all.get(0).equals(new Book("Emma's Crime", "Austen", 1815, Genre.CRIME)));
    EnumMap<Genre, Integer> em = new EnumMap<>(Genre.class); em.merge(Genre.POETRY, 1, Integer::sum); em.merge(Genre.POETRY, 5, Integer::sum); System.out.println(em);
    String s = switch (all.size()) { case 1, 2 -> "few"; case 4 -> { int q = 4 * 2; yield "four" + q; } default -> "many"; }; System.out.println(s); Object o = 42; if (o instanceof Integer i && i > 40) System.out.println("int " + (i + 1)); var sb = new StringBuilder(); for (char c = 'a'; c < 'f'; c += 2) sb.append(c).append((int) c).append(','); sb.setLength(sb.length() - 1); System.out.println(sb.reverse()); System.out.println("""
      Hi "there"
        x\tend"""); } }
