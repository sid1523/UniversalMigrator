import java.util.Arrays;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Regular expressions over characters of two units: Java matches the whole character. */
public class Wide {
    static String units(String s) {
        StringBuilder b = new StringBuilder();
        for (char c : s.toCharArray()) if (c < 127) b.append(c); else b.append('<').append(Integer.toHexString(c)).append('>');
        return b.toString();
    }

    public static void main(String[] args) {
        String s = "a\ud83d\ude00b\u00e9-\ud83d\ude01\ud83d\ude01.c";
        String[] patterns = {"[^a-zA-Z0-9]", ".", "[^a]+", "..", "x*", "[^b]*", "(?=.)", "(?<=b)", "", "[^a\\-]", "a\\-|\\-", "[\\\\-z]", "\ud83d\ude00",
            "[\ud83d\ude00\ud83d\ude01]", "\ud83d\ude01{2}", "\\W", "\\S", "(.)\\1", "[^\\s]", "]", "\\.|\\'"};
        for (String p : patterns) {
            Matcher m = Pattern.compile(p).matcher(s);
            StringBuilder found = new StringBuilder();
            while (m.find()) found.append(m.start()).append('-').append(m.end()).append(' ');
            System.out.println(units(p) + " | " + units(s.replaceAll(p, "_")) + " | " + units(s.replaceFirst(p, "<$0>")) + " | " + found + "| " + units(Arrays.toString(s.split(p)))
                + " | " + "\ud83d\ude00".matches(p) + " " + Pattern.compile(p).matcher("\ud83d\ude00z").lookingAt());
        }
        for (char c : "\u0130\u0131\u00df\u01c5\u1f80\u1f97\u1fa8\u1fb3\u1fc3\u1ff3\u0149\ufb01".toCharArray())
            System.out.print(units("" + c + Character.toLowerCase(c) + Character.toUpperCase(c)) + " ");
        System.out.println();
    }
}
