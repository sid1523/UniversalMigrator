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
    interface Limits { int LOW = -3; String NAME = "limits"; }
    interface More extends Limits { long HIGH = 1L << 40; }
    public static class Base { public static final char LETTER = 'q'; public static double ratio = 2.5; static int hidden = 1; public Object self = "me"; }
    public static class Derived extends Base implements More { public static boolean on = true; public byte small = -7; private float secret = 1f; public static final String NAME = "derived"; }
    static void fields() {
        for (String n : new String[]{"LOW", "NAME", "HIGH", "LETTER", "ratio", "hidden", "self", "on", "small", "secret", "none"}) for (Class<?> c : new Class<?>[]{Derived.class, More.class, Base.class})
            try { java.lang.reflect.Field f = c.getField(n); Object v = f.get(new Derived()); System.out.println(c.getSimpleName() + " " + f.getName() + " " + f.getDeclaringClass().getName() + " " + f.getModifiers() + " " + v.getClass().getName() + " " + v); } catch (ReflectiveOperationException e) { System.out.println(c.getSimpleName() + " " + e); }
        Object plain = new Object() { }; class Local { } Runnable r = () -> { };
        System.out.println(plain.getClass().isAnonymousClass() + " " + new Local().getClass().isAnonymousClass() + " " + Derived.class.isAnonymousClass() + " " + r.getClass().isAnonymousClass() + " " + int[].class.isAnonymousClass() + " " + String.class.isAnonymousClass() + " " + plain.getClass().getName());
    }
    static void properties() {
        for (String n : new String[]{"java.version", "java.vendor", "java.vm.name", "java.specification.version", "java.class.version", "java.vm.info", "os.name", "os.version", "os.arch", "user.name", "user.home", "user.dir", "java.io.tmpdir", "file.separator", "line.separator", "path.separator", "file.encoding", "native.encoding", "sun.jnu.encoding", "user.language", "no.such.key"}) System.out.println(n + "=" + System.getProperty(n, "?").trim());
        System.out.println(System.setProperty("umig.a", "1") + System.setProperty("umig.a", "2") + System.getProperties().getProperty("umig.a") + System.clearProperty("umig.a") + System.getProperty("umig.a") + System.getProperties().containsKey("os.name"));
        System.getProperties().setProperty("umig.b", "x"); System.out.println(System.getProperty("umig.b") + System.getProperty("umig.c", "d"));
        for (String n : new String[]{"", null}) try { System.getProperty(n); } catch (RuntimeException e) { System.out.println(e.getMessage()); }
    }
    static void locales() {
        java.util.Set<java.util.Locale> all = new java.util.HashSet<>();
        for (String[] p : new String[][]{{"en", "", ""}, {"EN", "gb", ""}, {"ja", "JP", "JP"}, {"iw", "IL", ""}, {"in", "", ""}, {"", "FR", ""}, {"fr", "CA", "xxx"}, {"es", "", "WIN"}, {"th", "TH", "TH"}, {"no", "NO", "NY"}}) { java.util.Locale l = new java.util.Locale(p[0], p[1], p[2]); all.add(l); System.out.println(l + " " + l.toLanguageTag() + " " + l.getLanguage() + "|" + l.getCountry() + "|" + l.getVariant() + "|" + l.getScript() + " " + l.hashCode() + " " + l.hasExtensions() + " " + l.equals(java.util.Locale.forLanguageTag(l.toLanguageTag()))); }
        for (String s : new String[]{"en-US", "zh-Hant-TW", "de-DE-u-co-phonebk", "x-lvariant", "sr-Latn-RS", "bad_tag", "", "en-a-bbb-x-c"}) { java.util.Locale l = java.util.Locale.forLanguageTag(s); all.add(l); System.out.println(l + " " + l.toLanguageTag() + " " + l.getUnicodeLocaleKeys() + " " + l.stripExtensions()); }
        System.out.println(all); System.out.println(java.util.Locale.CHINA + " " + java.util.Locale.GERMANY.getISO3Country() + " " + java.util.Locale.US.getISO3Language() + " " + java.util.Locale.getISOCountries().length + " " + java.util.Locale.getISOLanguages().length);
        java.util.Locale was = java.util.Locale.getDefault(); java.util.Locale.setDefault(new java.util.Locale("tr", "TR")); System.out.println("TITLE i".toLowerCase() + " " + "title".toUpperCase() + " " + java.util.Locale.getDefault(java.util.Locale.Category.FORMAT)); java.util.Locale.setDefault(was);
        try { new java.util.Locale.Builder().setLanguage("en").setRegion("nowhere"); } catch (java.util.IllformedLocaleException e) { System.out.println(e.getMessage()); }
    }
    static void buffers() {
        for (java.nio.charset.Charset c : new java.nio.charset.Charset[]{java.nio.charset.StandardCharsets.UTF_8, java.nio.charset.StandardCharsets.ISO_8859_1, java.nio.charset.StandardCharsets.UTF_16, java.nio.charset.StandardCharsets.UTF_16LE, java.nio.charset.StandardCharsets.US_ASCII}) for (String s : new String[]{"", "a", "plain words", "\u00e9\u20ac", "\u20ac\u20ac\u20ac\u20ac", "\ud83d\ude00!"}) {
            java.nio.ByteBuffer b = c.encode(s); int n = b.capacity(), m = b.remaining(); java.nio.CharBuffer d = c.decode(b); System.out.println(c + " " + n + " " + m + " " + b.remaining() + " " + d.capacity() + " " + d.length() + " " + d.toString().equals(s));
        }
        System.out.println(Derived.class.getModifiers() + " " + More.class.getModifiers() + " " + Names.class.getModifiers() + " " + int.class.getModifiers() + " " + String[].class.getModifiers() + " " + new Object() { }.getClass().getModifiers() + " " + java.util.concurrent.TimeUnit.class.getModifiers());
    }
    public static class Texts extends java.util.ListResourceBundle { public Texts() { } protected Object[][] getContents() { return new Object[][]{{"a", "one"}, {"b", new String[]{"x", "y"}}, {"n", 5}}; } }
    public static class Texts_en extends java.util.ListResourceBundle { public Texts_en() { } protected Object[][] getContents() { return new Object[][]{{"a", "one in English"}}; } }
    static class Built { private Built() { } protected Built(int a) { } Built(String s, int[] b) { } public Built(Built m) { } }
    static void bundles() {
        new Texts(); new Texts_en(); java.util.ResourceBundle b = java.util.ResourceBundle.getBundle("Names$Texts");
        System.out.println(b.getString("a") + " " + b.getStringArray("b").length + " " + b.getObject("n") + " " + b.getLocale() + " " + b.getBaseBundleName() + " " + new java.util.TreeSet<>(b.keySet()) + " " + b.containsKey("n") + b.containsKey("z") + (b == java.util.ResourceBundle.getBundle("Names$Texts", java.util.Locale.GERMAN)));
        for (String k : new String[]{"z", null}) try { b.getObject(k); } catch (RuntimeException e) { System.out.println(e.getClass() + " " + (k == null ? "" : e.getMessage())); }
        for (java.util.Locale l : new java.util.Locale[]{java.util.Locale.US, new java.util.Locale("de", "DE", "x"), java.util.Locale.ROOT}) try { java.util.ResourceBundle.getBundle("no.such", l); } catch (java.util.MissingResourceException e) { System.out.println(e.getMessage() + "|" + e.getClassName() + "|" + e.getKey()); }
        new Built(); new Built(1); new Built("", null); new Built(new Built());
        java.util.Set<String> made = new java.util.TreeSet<>(); for (java.lang.reflect.Constructor<?> c : Built.class.getDeclaredConstructors()) { StringBuilder s = new StringBuilder(); for (Class<?> p : c.getParameterTypes()) s.append(p.getName()).append(' '); made.add(c.getModifiers() + " " + s); } System.out.println(made);
        System.out.println(Built.class.getConstructors().length + " " + Runnable.class.getConstructors().length + " " + java.util.Map.Entry.class.getPackage().getName() + "|" + Built.class.getPackage().getName() + "| " + int[].class.getPackage());
    }
    static void web() throws Exception {
        for (String s : new String[]{"a b+c", "\u00e9\u20ac/?&=", "\ud83d\ude00", "*-._~", ""}) { String e = java.net.URLEncoder.encode(s, "UTF-8"); System.out.println(e + " " + java.net.URLDecoder.decode(e, "UTF-8").equals(s) + " " + java.net.URLEncoder.encode(s, java.nio.charset.StandardCharsets.ISO_8859_1)); }
        for (String s : new String[]{"%", "%4", "%zz", "%-1", "a%20b+c%C3"}) try { System.out.println(java.net.URLDecoder.decode(s, "UTF-8")); } catch (IllegalArgumentException e) { System.out.println(e.getMessage()); }
        try { java.net.URLEncoder.encode("a", "nope"); } catch (java.io.UnsupportedEncodingException e) { System.out.println(e.getMessage()); }
        java.net.InetAddress a = java.net.InetAddress.getByName("127.0.0.1"), b = java.net.InetAddress.getByName("::1"); System.out.println(a + " " + a.hashCode() + " " + b + " " + b.hashCode() + " " + a.getHostAddress() + " " + b.isLoopbackAddress() + a.equals(b) + " " + java.net.InetAddress.getLoopbackAddress() + " " + a.getClass().getName() + " " + java.net.InetAddress.getLocalHost().getHostName());
        try { java.net.InetAddress.getByName("no-such-host.invalid"); } catch (java.net.UnknownHostException e) { System.out.println(e.getMessage()); }
        try { System.getenv(null); } catch (NullPointerException e) { System.out.println("null name"); } System.out.println(Thread.currentThread().getContextClassLoader() == Names.class.getClassLoader());
        java.util.Properties was = System.getProperties(), mine = new java.util.Properties(); mine.setProperty("k", "v"); System.setProperties(mine); System.out.println(System.getProperty("k") + System.getProperty("os.name")); System.setProperties(was); System.out.println(System.getProperty("k") + (System.getProperty("os.name") != null));
    }
    interface Left { } interface Right extends Left, java.io.Serializable { } @interface Mark { } static class Both extends Built implements Right, Left, Comparable<Both> { public int n = 1; public String s = "a"; public static long l; Both(int... x) { super(1); } public int compareTo(Both b) { return 0; } }
    static void classes() throws Exception {
        for (Class<?> c : new Class<?>[]{Both.class, Right.class, Left.class, Object.class, int.class, String.class.getClass() == null ? null : Built.class}) System.out.println(c + " " + java.util.Arrays.toString(c.getInterfaces()) + " " + c.getEnclosingClass() + " " + c.getDeclaringClass() + " " + c.isMemberClass() + c.isAnnotation()); System.out.println(Mark.class.isAnnotation());
        Object a = new Object() { }; System.out.println(a.getClass().getEnclosingClass() + " " + a.getClass().getDeclaringClass());
        Both b = new Both(1, 2); System.out.println(Both.class.getDeclaredConstructors()[0].isVarArgs() + " " + Both.class.getDeclaredConstructors()[0].getModifiers());
        java.lang.reflect.Field f = Both.class.getField("n"); f.set(b, 7); f.setInt(b, f.getInt(b) + 1); Both.class.getField("s").set(b, null); Both.class.getField("l").set(null, 5L); System.out.println(b.n + b.s + Both.l);
        for (java.text.Normalizer.Form n : new java.text.Normalizer.Form[]{java.text.Normalizer.Form.NFC, java.text.Normalizer.Form.NFD, java.text.Normalizer.Form.NFKC, java.text.Normalizer.Form.NFKD}) { StringBuilder s = new StringBuilder(n + ""); for (char x : java.text.Normalizer.normalize("\u00e9e\u0301\ufb01\u2460\uac00\u1e9b\u0323", n).toCharArray()) s.append(' ').append((int) x); System.out.println(s + " " + java.text.Normalizer.isNormalized("abc", n)); }
        Object lock = new Object(); Runnable r = lock::notifyAll; synchronized (lock) { r.run(); }
    }
    public static void main(String[] args) throws Exception {
        classes();
        bundles(); web();
        fields(); properties(); locales(); buffers();
        add("a").add("b").add(log.append("c").toString()).mark(add("d").count);
        none().mark(none().count + 1);
        System.out.println(log + " " + count);
        URL base = new URL("http://user@example.invalid:81/a/b/c?q=1#r");
        for (String s : new String[] {"http://apache.org", "HTTP://Apache.org/x", "https://a.b/c/../d/./e?x=y?z#f#g", "foo.bar", "foo://bar", "file:/C:/a b/c.txt", "file:///x/y", "ftp://me:pw@h/f", "mailto:a@b.c", "jar:file:/x.jar!/a/b", "  url:http://h/  ", "http://[::1]:80/i", "http://h:-2/", "http://h:x/", "", "http:"})
            System.out.println(parse(null, s));
        for (String s : new String[] {"d", "../d", "../../../d", "/d?e", "?z", "#s", "//other/p", "./", "http:rel", "file:/z"}) System.out.println(parse(base, s));
        System.out.println(base.equals(new URL("http://user@EXAMPLE.invalid:81/a/b/c?q=1#r")) + " " + base.equals(new URL("http://user@example.invalid:82/a/b/c?q=1#r")) + " " + base.sameFile(new URL("http://user@example.invalid:81/a/b/c?q=1#other")) + " " + new URL("http://h/").equals(new URL("http://h:80/")));
        System.out.println(new URL("file:/a/b#c").hashCode() + " " + new URL("file:/a/b").toURI() + " " + new URI("http://x.y/z?q").toURL());
        for (String n : new String[] {"java.lang.String", "java.lang.Object", "java.lang.Integer", "Names", "Names$Inner", "Names$Inner$Deep", "Names$Nope", "Nope", "System.DateTime", "no.such.Thing"}) if (!n.equals("Names$Nope")) System.out.println(find(n));
        System.out.println(int[][].class.getCanonicalName() + " " + Shape[].class.getCanonicalName() + " " + new Object() { }.getClass().getCanonicalName() + " " + Inner.Deep.class.getCanonicalName());
        new Built(); new Built(1); new Built("", null); new Unmade(1); new Plain(); new Open(); new Names().new Outer();
        for (boolean declared : new boolean[] {true, false}) {
            for (Class<?> c : new Class<?>[] {Built.class, Unmade.class, Plain.class, Open.class, Outer.class, Shape.class}) System.out.println(constructor(declared, c));
            System.out.println(constructor(declared, Built.class, int.class) + ", " + constructor(declared, Built.class, String.class, int[].class) + ", " + constructor(declared, Built.class, long.class) + ", " + constructor(declared, Outer.class, Names.class));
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
