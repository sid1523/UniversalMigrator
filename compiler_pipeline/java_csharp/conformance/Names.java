import java.net.*;

/** URLs, classes looked up by name, and static members reached through an instance. */
public class Names {
    static StringBuilder log = new StringBuilder();
    static int count;
    static Names add(String s) { log.append(s); count++; return new Names(); }
    static void mark(int n) { log.append('<').append(n).append('>'); }
    static Names none() { log.append('0'); return null; }
    static class Inner { class Deep { } }
    interface Shape { }
    public static class Made { public Made() { } Made(int n) { } public Made(String s, int[] a) { } }
    static class Unmade { Unmade(int n) { } }
    static class Plain { }
    public static class Open { }
    static String constructor(boolean declared, Class<?> c, Class<?>... ps) {
        try { return (declared ? c.getDeclaredConstructor(ps) : c.getConstructor(ps)).getParameterCount() + " found"; } catch (NoSuchMethodException e) { return "none " + e.getMessage(); }
    }
    static String parse(URL base, String s) {
        try {
            URL u = new URL(base, s);
            return u + " [" + u.getProtocol() + "|" + u.getAuthority() + "|" + u.getUserInfo() + "|" + u.getHost() + "|" + u.getPort() + "|" + u.getDefaultPort() + "|" + u.getPath() + "|" + u.getQuery() + "|" + u.getFile() + "|" + u.getRef() + "]";
        } catch (MalformedURLException e) { return e.getMessage(); }
    }
    static String find(String n) {
        try { Class<?> c = Class.forName(n); return c.getName() + " " + c.getCanonicalName() + " " + c.getSimpleName(); } catch (ClassNotFoundException e) { return "no " + e.getMessage(); }
    }
    class Outer { }
    @SuppressWarnings("static-access")
    public static void main(String[] args) throws Exception {
        add("a").add("b").add(log.append("c").toString()).mark(add("d").count);
        none().mark(none().count + 1);
        System.out.println(log + " " + count);
        URL base = new URL("http://user@example.org:81/a/b/c?q=1#r");
        for (String s : new String[] {"http://apache.org", "HTTP://Apache.org/x", "https://a.b/c/../d/./e?x=y?z#f#g", "foo.bar", "foo://bar", "file:/C:/a b/c.txt", "file:///x/y", "ftp://me:pw@h/f", "mailto:a@b.c", "jar:file:/x.jar!/a/b", "  url:http://h/  ", "http://[::1]:80/i", "http://h:-2/", "http://h:x/", "", "http:"})
            System.out.println(parse(null, s));
        for (String s : new String[] {"d", "../d", "../../../d", "/d?e", "?z", "#s", "//other/p", "./", "http:rel", "file:/z"}) System.out.println(parse(base, s));
        System.out.println(base.equals(new URL("http://user@EXAMPLE.org:81/a/b/c?q=1#r")) + " " + base.equals(new URL("http://user@example.org:82/a/b/c?q=1#r")) + " " + base.sameFile(new URL("http://user@example.org:81/a/b/c?q=1#other")) + " " + new URL("http://h/").equals(new URL("http://h:80/")));
        System.out.println(new URL("file:/a/b#c").hashCode() + " " + new URL("file:/a/b").toURI() + " " + new URI("http://x.y/z?q").toURL());
        for (String n : new String[] {"java.lang.String", "java.lang.Object", "java.lang.Integer", "Names", "Names$Inner", "Names$Inner$Deep", "Names$Nope", "Nope", "System.DateTime", "no.such.Thing"}) if (!n.equals("Names$Nope")) System.out.println(find(n));
        System.out.println(int[][].class.getCanonicalName() + " " + Shape[].class.getCanonicalName() + " " + new Object() { }.getClass().getCanonicalName() + " " + Inner.Deep.class.getCanonicalName());
        new Made(); new Made(1); new Made("", null); new Unmade(1); new Plain(); new Open(); new Names().new Outer();
        for (boolean declared : new boolean[] {true, false}) {
            for (Class<?> c : new Class<?>[] {Made.class, Unmade.class, Plain.class, Open.class, Outer.class, Shape.class}) System.out.println(constructor(declared, c));
            System.out.println(constructor(declared, Made.class, int.class) + ", " + constructor(declared, Made.class, String.class, int[].class) + ", " + constructor(declared, Made.class, long.class) + ", " + constructor(declared, Outer.class, Names.class));
        }
        for (String s : new String[] {"a/b//c/", "C:\\x/../y", "c:x", "C:", "/", "//host/share/f", "//host", "//h/", "a?b", "x:y", "a /b", "a ", "a<", "", "\\\\h\\s", ".", "a\tb", "C:/a:b", "a. /", "//h?/s"}) {
            try { java.nio.file.Path p = java.nio.file.Paths.get(s); System.out.println(p + " " + p.isAbsolute() + " " + new java.io.File(s).toPath().equals(p)); } catch (java.nio.file.InvalidPathException e) { System.out.println(e.getMessage() + " " + e.getIndex()); }
        }
        System.out.println(java.nio.file.Paths.get("C:/no such/dir x").toUri() + " " + java.nio.file.Paths.get("C:/").toUri() + " " + java.nio.file.Paths.get("C:/a").resolve("/b") + " " + java.nio.file.Paths.get("q").toAbsolutePath().equals(new java.io.File("q").getAbsoluteFile().toPath()));
        String[] paths = {"", ".", "..", "a", "A/b", "a/../b", "a/./b/..", "../../x", "/", "/r", "/../r/s", "C:", "C:a/b", "c:/", "C:/a", "C:/a/b/c", "C:/../a", "D:/a", "D:q", "//h/s", "//h/s/t/u", ".hidden", "a/b/c.txt", "\u00e9/x"};
        for (String s : paths) {
            java.nio.file.Path p = java.nio.file.Paths.get(s); StringBuilder o = new StringBuilder(p + " root " + p.getRoot() + " up " + p.getParent() + " name " + p.getFileName() + " n " + p.getNameCount() + " norm " + p.normalize() + " |");
            if (!s.contains("\u00e9")) o.append(p.hashCode()).append('|');
            if (p.getNameCount() > 1) o.append(p.getName(1)).append(' ').append(p.subpath(0, 2)).append('|');
            for (String t : paths) {
                java.nio.file.Path q = java.nio.file.Paths.get(t); String r; try { r = p.relativize(q).toString(); } catch (IllegalArgumentException e) { r = e.getMessage(); }
                o.append(p.resolve(q)).append(';').append(p.resolveSibling(t)).append(';').append(r).append(p.startsWith(q) ? "S" : "").append(p.endsWith(q) ? "E" : "").append(p.equals(q) ? "=" : "").append(',');
            }
            System.out.println(o);
        }
        System.out.println("[" + Class.forName("java.lang.String").getConstructor().newInstance() + "]");
    }
}
