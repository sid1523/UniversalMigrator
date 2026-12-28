import java.util.ArrayList;
import java.util.List;

public class CsvQuoteParser {
    public static List<List<String>> parse(String input) {
        List<List<String>> rows = new ArrayList<>();
        List<String> row = new ArrayList<>();
        StringBuilder field = new StringBuilder();
        boolean inQuotes = false;
        int i = 0;
        int n = input.length();

        while (i < n) {
            char c = input.charAt(i);
            if (inQuotes) {
                if (c == '"') {
                    if (i + 1 < n && input.charAt(i + 1) == '"') {
                        field.append('"');
                        i += 2;
                        continue;
                    }
                    inQuotes = false;
                } else {
                    field.append(c);
                }
            } else {
                if (c == '"' && field.length() == 0) {
                    inQuotes = true;
                } else if (c == ',') {
                    row.add(field.toString());
                    field.setLength(0);
                } else if (c == '\n') {
                    row.add(field.toString());
                    field.setLength(0);
                    rows.add(row);
                    row = new ArrayList<>();
                } else if (c != '\r') {
                    field.append(c);
                }
            }
            i++;
        }
        if (inQuotes) {
            throw new IllegalArgumentException("unterminated quote");
        }
        if (field.length() > 0 || !row.isEmpty()) {
            row.add(field.toString());
            rows.add(row);
        }
        return rows;
    }

    public static void main(String[] args) {
        String csv =
            "name,role,note\n" +
            "\"Ada, Lovelace\",engineer,\"says \"\"hi\"\"\"\n" +
            "Bob,,plain\n" +
            "\"Cara\",ops,\"a,b,c\"";
        List<List<String>> rows = parse(csv);
        System.out.println("rows=" + rows.size());
        for (int r = 0; r < rows.size(); r++) {
            List<String> cols = rows.get(r);
            System.out.println(r + ":" + cols.size() + ":" + String.join("|", cols));
        }
    }
}
