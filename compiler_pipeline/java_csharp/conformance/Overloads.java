import java.io.*; import java.util.*;
/** Inherited overloads that a C# subclass would hide. */
public class Overloads {
  static class A { String f(int x) { return "int"; } String g(long x) { return "long"; } String h(char x) { return "char"; } String k(String x) { return "string"; } }
  static class B extends A { String f(Object x) { return "object"; } String f(long x) { return "blong"; } String g(double x) { return "double"; } String h(int x) { return "bint"; } String k(Object x) { return "bobject"; } }
  static class C extends B { @Override String f(int x) { return "cint"; } String f(Integer x) { return "cinteger"; } String h(Object x) { return "cobject"; } }
  static class W extends OutputStreamWriter { W(OutputStream o) { super(o); } void write(Object x) throws IOException { write("obj"); } }
  public static void main(String[] a) throws Exception {
    B b = new B(); C c = new C(); char q = 'q'; short s = 1; Integer i = 5;
    System.out.println(b.f(1) + b.f(q) + b.f(s) + b.f(1L) + b.f(i) + b.f("x") + b.g(1) + b.g(1f) + b.h(q) + b.h(1) + b.k("s") + b.k(null) + b.k(b));
    System.out.println(c.f(1) + c.f(q) + c.f(s) + c.f(1L) + c.f(i) + c.f("x") + c.h(q) + c.h(1) + c.h(1L) + c.g(2));
    ByteArrayOutputStream o = new ByteArrayOutputStream(); W w = new W(o); w.write('a'); w.write(98); w.write((Object) "z"); w.append('c').append("de").append("xfgx", 1, 3); w.append(java.nio.CharBuffer.wrap("hi")); w.close(); System.out.println(o);
    PrintWriter p = new PrintWriter(new OutputStreamWriter(System.out, "UTF-8")); p.write('k'); p.write(10); p.flush(); PrintStream ps = new PrintStream(o, true, "UTF-16LE"); ps.write('A'); ps.print('B'); ps.append('C'); ps.flush(); System.out.println(Arrays.toString(o.toByteArray()));
  } }
