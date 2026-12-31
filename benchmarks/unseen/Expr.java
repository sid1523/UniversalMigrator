import java.util.*;

public class Main {
    private final String text; private int at = 0;
    Main(String text) { this.text = text; }
    int sum() {
        int v = product();
        while (at < text.length() && (text.charAt(at) == '+' || text.charAt(at) == '-')) {
            char op = text.charAt(at++);
            int r = product();
            v = op == '+' ? v + r : v - r;
        }
        return v;
    }
    int product() {
        int v = atom();
        while (at < text.length() && (text.charAt(at) == '*' || text.charAt(at) == '/')) {
            if (text.charAt(at++) == '*') v *= atom(); else v /= atom();
        }
        return v;
    }
    int atom() {
        if (text.charAt(at) == '(') { at++; int v = sum(); at++; return v; }
        int v = 0;
        while (at < text.length() && Character.isDigit(text.charAt(at))) v = v * 10 + (text.charAt(at++) - '0');
        return v;
    }
    public static void main(String[] args) {
        String[] all = {"1+2*3", "(1+2)*3", "100/7-20", "2*(3+4)*5"};
        for (String s : all) System.out.println(s + " = " + new Main(s).sum());
        try { System.out.println(new Main("4/0").sum()); }
        catch (ArithmeticException e) { System.out.println("bad: " + e.getMessage()); }
    }
}
