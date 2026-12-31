import java.util.*;

public class Main {
    private final String text;
    private int pos = 0;

    Main(String text) { this.text = text; }

    private char peek() { return pos < text.length() ? text.charAt(pos) : '\0'; }

    private void skip() { while (peek() == ' ') pos++; }

    int expr() {
        int v = term();
        while (true) {
            skip();
            if (peek() == '+') { pos++; v += term(); }
            else if (peek() == '-') { pos++; v -= term(); }
            else return v;
        }
    }

    int term() {
        int v = factor();
        while (true) {
            skip();
            if (peek() == '*') { pos++; v *= factor(); }
            else if (peek() == '/') {
                pos++;
                int d = factor();
                if (d == 0) throw new ArithmeticException("divide by zero at " + pos);
                v /= d;
            } else return v;
        }
    }

    int factor() {
        skip();
        if (peek() == '(') {
            pos++;
            int v = expr();
            skip();
            if (peek() != ')') throw new IllegalStateException("expected ) at " + pos);
            pos++;
            return v;
        }
        int start = pos;
        while (Character.isDigit(peek())) pos++;
        if (start == pos) throw new IllegalStateException("expected number at " + pos);
        return Integer.parseInt(text.substring(start, pos));
    }

    public static void main(String[] args) {
        for (String s : List.of("1 + 2 * 3", "(4 + 6) / 3", "2 * (3", "7 / (2 - 2)", "10 - 4 - 3")) {
            try {
                System.out.println(s + " = " + new Main(s).expr());
            } catch (IllegalStateException e) {
                System.out.println(s + ": " + e.getMessage());
            } catch (ArithmeticException e) {
                System.out.println(s + "! " + e.getMessage());
            }
        }
    }
}
