public class Main {
    static class Parser {
        private final String text;
        private int pos = 0;

        Parser(String text) { this.text = text; }

        private char peek() { return pos < text.length() ? text.charAt(pos) : '\0'; }

        private int factor() {
            if (peek() == '(') {
                pos++;
                int inner = expression();
                pos++;
                return inner;
            }
            int value = 0;
            while (Character.isDigit(peek())) {
                value = value * 10 + (peek() - '0');
                pos++;
            }
            return value;
        }

        private int term() {
            int value = factor();
            while (peek() == '*') {
                pos++;
                value *= factor();
            }
            return value;
        }

        int expression() {
            int value = term();
            while (peek() == '+' || peek() == '-') {
                char op = peek();
                pos++;
                int right = term();
                value = op == '+' ? value + right : value - right;
            }
            return value;
        }
    }

    public static void main(String[] args) {
        String[] sources = {"1+2*3", "(1+2)*3", "10-4-3", "2*(3+4)*5"};
        for (String source : sources) {
            System.out.println(source + " = " + new Parser(source).expression());
        }
    }
}
