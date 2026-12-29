import java.util.*;
import java.util.regex.*;

public class Str2 {
    static boolean pal(String s) { String t = s.toLowerCase().replaceAll("[^a-z0-9]", ""); return new StringBuilder(t).reverse().toString().equals(t); }
    static String caesar(String s, int k) { StringBuilder sb = new StringBuilder(); for (char c : s.toCharArray()) { if (Character.isUpperCase(c)) sb.append((char) ('A' + (c - 'A' + k) % 26)); else if (Character.isLowerCase(c)) sb.append((char) ('a' + (c - 'a' + k) % 26)); else sb.append(c); } return sb.toString(); }
    static String rle(String s) { StringBuilder sb = new StringBuilder(); int i = 0; while (i < s.length()) { int j = i; while (j < s.length() && s.charAt(j) == s.charAt(i)) j++; sb.append(s.charAt(i)); if (j - i > 1) sb.append(j - i); i = j; } return sb.toString(); }
    public static void main(String[] args) {
        System.out.println(pal("A man, a plan, a canal: Panama") + " " + caesar("Hello, World!", 3) + " " + rle("aaabbbccd"));
        int[] freq = new int[26]; for (char c : "mississippi".toCharArray()) freq[c - 'a']++;
        for (int i = 0; i < 26; i++) if (freq[i] > 0) System.out.print((char) (i + 'a') + "" + freq[i] + " ");
        System.out.println();
        Map<Character, Integer> m = new TreeMap<>(); for (char c : "banana".toCharArray()) m.put(c, m.getOrDefault(c, 0) + 1); System.out.println(m);
        for (Map.Entry<Character, Integer> e : m.entrySet()) { char c = e.getKey(); int code = c; System.out.print(c + "=" + code + (char) (c + 1) + (c + 1) + ";"); } System.out.println();
        String s = "  one,two;;three  "; System.out.println(Arrays.toString(s.trim().split("[,;]")) + " " + s.strip().split(";", -1).length + " " + s.indexOf("two") + " " + s.isBlank() + " " + "a,b,,".split(",").length);
        System.out.println("Hello".compareTo("Help") + " " + "b".compareTo("abc") + " " + "HeLLo".equalsIgnoreCase("hEllO") + " " + "x".compareToIgnoreCase("Y") + " " + "abcabc".lastIndexOf("bc") + " " + "abc".contains("") + " " + "a-b-c".replace('-', '+') + " " + "tEST".substring(0, 1).toUpperCase() + "tEST".substring(1).toLowerCase());
        Matcher mt = Pattern.compile("(\\w+)@(\\w+)\\.com").matcher("joe@site.com, amy@corp.com"); while (mt.find()) System.out.print(mt.group(1) + " at " + mt.group(2) + " " + mt.start() + "-" + mt.end() + "; "); System.out.println();
        System.out.println("2024-01-15".matches("\\d{4}-\\d{2}-\\d{2}") + " " + "a1b22".replaceAll("(\\d+)", "<$1>") + " " + "x.y.z".split("\\.").length + " " + "John Smith".replaceFirst("(\\w+) (\\w+)", "$2, $1"));
        StringBuilder sb = new StringBuilder("hello"); sb.insert(0, 12).append('c').append(1.5f).append(true).setCharAt(2, 'J'); sb.deleteCharAt(sb.length() - 1).replace(0, 2, "**").insert(3, 'z'); System.out.println(sb + " " + sb.length() + " " + sb.indexOf("l") + " " + sb.charAt(3)); sb.setLength(4); System.out.println(sb.reverse());
        char c = 'x'; c++; String t = "" + c + 1; t += c; t += 1; t += 'q' + 1; t += 2.0; System.out.println(t + (char) 65 + (int) 'A' + ('a' + 'b') + 'a' + 'b');
        System.out.println(String.valueOf(new char[]{'o', 'k'}) + new String(new char[]{'a', 'b', 'c'}, 1, 2) + String.join("-", List.of("p", "q")) + "abc".chars().sum() + " " + "A".repeat(3) + String.valueOf((Object) null) + " " + "ß→é".length() + "日本".charAt(1));
        StringJoiner sj = new StringJoiner(", ", "{", "}"); sj.add("a").add("b"); System.out.println(sj + " " + sj.length());
        System.out.println("tab\there \"q\" \\ \u0041 " + "line1\nline2".lines().count() + " " + "%d%%".formatted(5) + " " + "abc".hashCode() + " " + "z".codePointAt(0) + " " + "a\tb".split("\t")[1] + " " + "Ab".toUpperCase().charAt(1));
        String txt = """
            Hello
              Block "x"
            end\
            """; System.out.println(txt); char[] cs = "dcba".toCharArray(); Arrays.sort(cs); System.out.println(cs); System.out.println(new String(cs) + cs.length); System.out.println(Character.isLetter('é') + " " + Character.isDigit('5') + " " + Character.toUpperCase('q') + " " + Character.toString('w') + " " + Character.valueOf('v') + (Character.toUpperCase('q') + 1) + (char) Character.toUpperCase('q'));
    }
}
