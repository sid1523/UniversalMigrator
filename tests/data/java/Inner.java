import java.util.*;
import java.util.function.*;

public class Inner {
    private int size;
    private Node head;
    private static int made = 0;
    class Node { int val; Node next; Node(int v) { val = v; size++; made++; } int outerSize() { return size; } }
    static class Pair<A extends Comparable<A>, B> implements Comparable<Pair<A, B>> {
        final A a; final B b;
        Pair(A a, B b) { this.a = a; this.b = b; }
        public int compareTo(Pair<A, B> o) { return a.compareTo(o.a); }
        @Override public String toString() { return "<" + a + "," + b + ">"; }
        @Override public boolean equals(Object o) { if (!(o instanceof Pair)) return false; Pair<?, ?> p = (Pair<?, ?>) o; return a.equals(p.a) && Objects.equals(b, p.b); }
        @Override public int hashCode() { return Objects.hash(a, b); }
    }
    int size() { return size; }
    void add(int v) { Node n = new Node(v); n.next = head; head = n; }
    Iterator<Integer> iterator() {
        return new Iterator<Integer>() {
            private Node cur = head;
            private int seen = 0;
            public boolean hasNext() { return cur != null; }
            public Integer next() { int v = cur.val; cur = cur.next; seen++; return v * 10 + seen; }
        };
    }
    static abstract class Shape {
        private final String name;
        Shape(String name) { this.name = name; describe(); }
        abstract double area();
        void describe() { System.out.println("new " + name + " " + area()); }
        private String tag() { return "S:" + name; }
        String show() { return tag() + String.format(" %.2f", area()); }
    }
    static class Circle extends Shape {
        double r = 2; int id = nextId();
        static int ids = 100;
        static int nextId() { return ++ids; }
        Circle() { super("circle"); }
        double area() { return Math.PI * r * r; }
        private String tag() { return "C:" + id; }
        String both() { return tag() + "/" + show(); }
    }
    enum Op implements IntBinaryOperator {
        ADD("+") { public int applyAsInt(int a, int b) { return a + b; } },
        MUL("*") { public int applyAsInt(int a, int b) { return a * b; } },
        SUB("-") { public int applyAsInt(int a, int b) { return a - b; } @Override public String toString() { return "minus"; } };
        private final String name;
        Op(String n) { name = n; }
        String sym() { return name; }
    }
    interface Visitor<R> { R visitNum(int n); R visitAdd(Expr a, Expr b); }
    interface Expr { <R> R accept(Visitor<R> v); }
    record Num(int n) implements Expr { public <R> R accept(Visitor<R> v) { return v.visitNum(n); } }
    record Add(Expr l, Expr r) implements Expr { public <R> R accept(Visitor<R> v) { return v.visitAdd(l, r); } }
    interface Handler<T> { void handle(T t); default Handler<T> then(Handler<T> o) { return x -> { handle(x); o.handle(x); }; } }
    static class StrHandler implements Handler<String> { public void handle(String s) { System.out.println("str " + s.length()); } }
    static class Base { int x = 1; Base() { init(); } void init() { x = 5; } int getX() { return x; } }
    static class Derived extends Base { int x = 7; int y = super.x * 2; @Override void init() { super.init(); x = 99; } }
    public static void main(String[] args) {
        Inner in = new Inner();
        for (int i = 1; i <= 4; i++) in.add(i * i);
        System.out.println(in.size() + " " + in.size + " " + in.head.outerSize() + " " + made);
        for (Iterator<Integer> it = in.iterator(); it.hasNext(); ) System.out.print(it.next() + " ");
        System.out.println();
        Inner.Node n = in.new Node(5);
        System.out.println(n.outerSize());
        Circle c = new Circle();
        System.out.println(c.both() + " " + c.id);
        for (Op op : Op.values()) System.out.println(op + " " + op.sym() + " " + op.applyAsInt(6, 3) + " " + op.name() + " " + op.ordinal());
        Expr e = new Add(new Num(3), new Add(new Num(4), new Num(5)));
        int sum = e.accept(new Visitor<Integer>() {
            public Integer visitNum(int n) { return n; }
            public Integer visitAdd(Expr a, Expr b) { return a.accept(this) + b.accept(this); }
        });
        String s = e.accept(new Visitor<String>() {
            public String visitNum(int n) { return "" + n; }
            public String visitAdd(Expr a, Expr b) { return "(" + a.accept(this) + "+" + b.accept(this) + ")"; }
        });
        System.out.println(sum + " " + s + " " + e + " " + e.equals(new Add(new Num(3), new Add(new Num(4), new Num(5)))) + " " + e.hashCode());
        Handler<String> h = new StrHandler();
        h.then(x -> System.out.println("then " + x)).handle("hello");
        Derived d = new Derived();
        System.out.println(d.x + " " + d.getX() + " " + d.y + " " + ((Base) d).x);
        TreeMap<Pair<String, Integer>, Integer> tm = new TreeMap<>();
        tm.put(new Pair<>("b", 1), 1); tm.put(new Pair<>("a", 2), 2); tm.put(new Pair<>("b", 3), 3);
        System.out.println(tm + " " + new Pair<>("z", null).hashCode() + " " + new HashSet<>(List.of(new Pair<>("q", 1), new Pair<>("w", 1))).contains(new Pair<>("q", 1)));
        int base = 10;
        class Counter { int c = base; int inc() { return ++c + base; } }
        Counter k = new Counter(); k.inc();
        System.out.println(k.inc() + " " + new Counter().c);
        Supplier<Supplier<String>> ss = () -> () -> "deep" + base;
        System.out.println(ss.get().get());
    }
}
