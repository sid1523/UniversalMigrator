import java.io.*;
import java.nio.*;
import java.nio.charset.*;
import java.nio.file.*;
import java.util.*;

/** Every character set of the JDK with a byte per character: names, all bytes, all characters, streams; and the hash and equality of paths. */
public class CharsetTables {
    static final String NAMES = "IBM-Thai IBM00858 IBM01140 IBM01141 IBM01142 IBM01143 IBM01144 IBM01145 IBM01146 IBM01147 IBM01148 IBM01149 IBM037 IBM1026 IBM1047 IBM273 IBM277 IBM278 IBM280 IBM284 IBM285 IBM290 IBM297 IBM420 IBM424 IBM437 IBM500 IBM775 IBM850 IBM852 IBM855 IBM857 IBM860 IBM861 IBM862 IBM863 IBM864 IBM865 IBM866 IBM868 IBM869 IBM870 IBM871 IBM918 ISO-8859-1 ISO-8859-13 ISO-8859-15 ISO-8859-16 ISO-8859-2 ISO-8859-3 ISO-8859-4 ISO-8859-5 ISO-8859-6 ISO-8859-7 ISO-8859-8 ISO-8859-9 JIS_X0201 KOI8-R KOI8-U TIS-620 US-ASCII windows-1250 windows-1251 windows-1252 windows-1253 windows-1254 windows-1255 windows-1256 windows-1257 windows-1258 x-IBM1006 x-IBM1025 x-IBM1046 x-IBM1097 x-IBM1098 x-IBM1112 x-IBM1122 x-IBM1123 x-IBM1124 x-IBM1129 x-IBM1166 x-IBM737 x-IBM833 x-IBM856 x-IBM874 x-IBM875 x-IBM921 x-IBM922 x-iso-8859-11 x-MacArabic x-MacCentralEurope x-MacCroatian x-MacCyrillic x-MacDingbat x-MacGreek x-MacHebrew x-MacIceland x-MacRoman x-MacRomania x-MacSymbol x-MacThai x-MacTurkish x-MacUkraine x-windows-874";
    interface Run { Object run() throws Exception; }
    static void t(String n, Run r) { String s; try { s = String.valueOf(r.run()); } catch (Exception e) { s = e.toString(); } System.out.println(n + " " + s); }
    static int hash(byte[] b) { int h = 7; for (byte x : b) h = 31 * h + x; return h; }
    static String codes(String s) { StringBuilder b = new StringBuilder(); for (char c : s.toCharArray()) b.append(Integer.toHexString(c)).append(' '); return b.toString().trim(); }
    public static void main(String[] args) throws Exception {
        StringBuilder all = new StringBuilder(); for (int c = 0; c < 65536; c++) if (!Character.isSurrogate((char) c)) all.append((char) c);
        String text = all.toString(), odd = "a\ud83d\ude00b\ud83dc\ude00\u20ac\u00e9\u0416\u05d0\u0e01\ud83d"; byte[] every = new byte[256]; for (int i = 0; i < 256; i++) every[i] = (byte) i;
        for (String n : NAMES.split(" ")) {
            Charset c = Charset.forName(n); ByteArrayOutputStream o = new ByteArrayOutputStream(); OutputStreamWriter w = new OutputStreamWriter(o, n); String was = w.getEncoding(); for (char x : odd.toCharArray()) w.write(x); w.close();
            InputStreamReader r = new InputStreamReader(new ByteArrayInputStream(every), c); String old = r.getEncoding(); StringBuilder s = new StringBuilder(); for (int x; (x = r.read()) >= 0;) s.append((char) x);
            ByteBuffer e = c.encode(odd); CharBuffer d = c.decode(ByteBuffer.wrap(every)); List<String> alias = new ArrayList<>(c.aliases());
            for (String a : alias) if (Charset.forName(a.toUpperCase()) != Charset.forName(a) || !Charset.forName(a).equals(c)) System.out.println("alias " + a);
            System.out.println(c + " " + was + " " + old + " " + alias + " " + new String(every, n).hashCode() + " " + hash(text.getBytes(n)) + " " + hash(odd.getBytes(c)) + " " + hash(o.toByteArray()) + " " + s.toString().hashCode() + " " + e + " " + d.length() + " " + d.toString().hashCode() + " " + c.displayName() + c.hashCode());
        }
        for (Charset c : new Charset[] {StandardCharsets.UTF_8, StandardCharsets.UTF_16, StandardCharsets.UTF_16BE, StandardCharsets.UTF_16LE}) { ByteArrayOutputStream o = new ByteArrayOutputStream(); OutputStreamWriter w = new OutputStreamWriter(o, c); System.out.println(c + " " + w.getEncoding() + " " + c.aliases()); w.write("a\ud83d"); w.close(); System.out.println(Arrays.toString(o.toByteArray())); }
        for (String n : new String[] {"", "-x", "x y", "nope", "utf8", "UTF8", "x+y:z_1.2", "\u00e9", "_a", "cp1252", "Cp1252", "l2"}) { t("supported " + n, () -> Charset.isSupported(n)); t("name " + n, () -> Charset.forName(n)); t("bytes " + n, () -> "\u00fc".getBytes(n).length); }
        t("null", () -> Charset.isSupported(null)); t("null", () -> Charset.forName(null));
        t("codes", () -> codes(new String(new byte[] {(byte) 0x80, (byte) 0x81, (byte) 0xe4}, "windows-1252")) + "|" + codes(new String(new byte[] {(byte) 0x80, (byte) 0xe4}, "IBM437")));
        Path dir = Files.createTempDirectory("sets"), f = dir.resolve("a.txt"); Files.write(f, "caf\u00e9\nna\u00efve\u20ac\n".getBytes("windows-1252")); t("lines", () -> Files.readAllLines(f, Charset.forName("windows-1252"))); Files.delete(f); Files.delete(dir);
        int h = 0, same = 0; for (int c = 0x80; c < 0x10000; c++) { Path p; try { p = Path.of("x" + (char) c + "Y"); } catch (InvalidPathException e) { continue; } h = 31 * h + p.hashCode(); char u = Character.toUpperCase((char) c), l = Character.toLowerCase((char) c); if (p.equals(Path.of("X" + u + "y"))) same++; if (p.equals(Path.of("X" + l + "y"))) same += 3; }
        System.out.println(h + " " + same + " " + Path.of("C:\\Stra\u00dfe\\\u0130\u0131\ud83d\ude00").hashCode() + " " + Path.of("\u00e9").equals(Path.of("\u00c9")) + " " + new HashSet<>(List.of(Path.of("\u00e9t\u00e9"))).contains(Path.of("\u00c9T\u00c9")));
    }
}
