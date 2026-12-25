import java.util.Map;
import java.util.TreeMap;

public class Main {
    static Map<String, Integer> countWords(String text) {
        Map<String, Integer> counts = new TreeMap<>();
        for (String word : text.toLowerCase().split(" ")) {
            String clean = word.replace(".", "").replace(",", "").replace("!", "");
            if (!clean.isEmpty()) {
                counts.put(clean, counts.getOrDefault(clean, 0) + 1);
            }
        }
        return counts;
    }

    public static void main(String[] args) {
        Map<String, Integer> counts = countWords("The quick fox. The lazy dog! A quick, quick end.");
        int total = 0;
        for (Map.Entry<String, Integer> entry : counts.entrySet()) {
            System.out.println(entry.getKey() + ": " + entry.getValue());
            total += entry.getValue();
        }
        System.out.println("total " + total);
    }
}
