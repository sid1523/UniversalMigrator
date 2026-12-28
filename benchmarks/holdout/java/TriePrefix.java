import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

public class TriePrefix {
    private static class Node {
        final Map<Character, Node> children = new TreeMap<>();
        int passCount = 0;
        boolean end = false;
    }

    private final Node root = new Node();

    public void insert(String word) {
        Node cur = root;
        cur.passCount++;
        for (int i = 0; i < word.length(); i++) {
            char ch = word.charAt(i);
            Node next = cur.children.get(ch);
            if (next == null) {
                next = new Node();
                cur.children.put(ch, next);
            }
            cur = next;
            cur.passCount++;
        }
        cur.end = true;
    }

    public int countPrefix(String prefix) {
        Node node = find(prefix);
        return node == null ? 0 : node.passCount;
    }

    public List<String> autocomplete(String prefix, int limit) {
        List<String> out = new ArrayList<>();
        Node node = find(prefix);
        if (node != null) {
            dfs(node, new StringBuilder(prefix), out, limit);
        }
        return out;
    }

    private Node find(String prefix) {
        Node cur = root;
        for (int i = 0; i < prefix.length(); i++) {
            cur = cur.children.get(prefix.charAt(i));
            if (cur == null) return null;
        }
        return cur;
    }

    private void dfs(Node node, StringBuilder path, List<String> out, int limit) {
        if (out.size() >= limit) return;
        if (node.end) out.add(path.toString());
        for (Map.Entry<Character, Node> e : node.children.entrySet()) {
            path.append(e.getKey());
            dfs(e.getValue(), path, out, limit);
            path.deleteCharAt(path.length() - 1);
            if (out.size() >= limit) return;
        }
    }

    public static void main(String[] args) {
        TriePrefix trie = new TriePrefix();
        String[] words = {"alpha", "alpine", "all", "aloe", "beta", "bet", "better", "delta"};
        for (String w : words) {
            trie.insert(w);
        }
        System.out.println("al=" + trie.countPrefix("al") + " bet=" + trie.countPrefix("bet") + " z=" + trie.countPrefix("z"));
        System.out.println("auto_al=" + String.join(",", trie.autocomplete("al", 3)));
        System.out.println("auto_bet=" + String.join(",", trie.autocomplete("bet", 5)));
    }
}
