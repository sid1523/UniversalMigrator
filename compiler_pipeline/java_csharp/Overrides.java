import java.nio.file.*;
import java.util.*;

/** Hand-written bottom layer: C# text that replaces JDK members which are native or intrinsic. */
final class Overrides {
    static final class Section { String key; List<String> uses = new ArrayList<>(); StringBuilder text = new StringBuilder(); }
    final Map<String, Section> natives = new LinkedHashMap<>(), replaces = new LinkedHashMap<>();
    final Map<String, List<Section>> adds = new LinkedHashMap<>();
    final Map<String, String> consts = new LinkedHashMap<>();
    final Set<String> traps = new LinkedHashSet<>(), drops = new LinkedHashSet<>(), allows = new LinkedHashSet<>();
    final List<String> roots = new ArrayList<>();

    /** Lines after {@code //@host windows} or {@code //@host unix} count for a JDK of that system only, until {@code //@host any}. */
    static final boolean UNIX = java.io.File.separatorChar == '/';

    static Overrides load(List<Path> files) throws Exception {
        Overrides o = new Overrides();
        for (Path file : files) {
            Section s = null; int n = 0; boolean other = false;
            for (String line : Files.readAllLines(file)) {
                n++;
                if (line.startsWith("//@host ")) { other = line.endsWith(UNIX ? " windows" : " unix"); continue; }
                if (other) continue;
                if (UNIX) line = line.replace("WinNTFileSystem", "UnixFileSystem");
                if (!line.startsWith("//@")) { if (s != null) s.text.append(line).append('\n'); continue; }
                String[] w = line.substring(3).trim().split("\\s+");
                s = null;
                switch (w[0]) {
                    case "root" -> o.roots.addAll(Arrays.asList(w).subList(1, w.length));
                    case "trap" -> o.traps.addAll(Arrays.asList(w).subList(1, w.length));
                    case "allow" -> o.allows.addAll(Arrays.asList(w).subList(1, w.length));
                    case "drop" -> o.drops.addAll(Arrays.asList(w).subList(1, w.length));
                    case "const" -> o.consts.put(w[1], w[2]);
                    case "native", "replace", "add" -> {
                        s = new Section(); s.key = w[0] + " " + w[1] + (w[0].equals("add") ? " " + file.getFileName() + ":" + n : "");
                        for (int i = 2; i < w.length; i++) if (!w[i].equals("uses")) s.uses.add(w[i]);
                        if (w[0].equals("native")) o.natives.put(w[1], s);
                        else if (w[0].equals("replace")) o.replaces.put(w[1], s);
                        else o.adds.computeIfAbsent(w[1], k -> new ArrayList<>()).add(s);
                    }
                    case "like" -> {   // like NEW EXISTING: same text under another simple name
                        Section from = o.natives.get(w[2]), to = new Section(); to.key = "native " + w[1]; to.uses.addAll(from.uses);
                        to.text.append(from.text.toString().replaceAll("\\b" + w[2].substring(w[2].lastIndexOf('.') + 1) + "\\b", w[1].substring(w[1].lastIndexOf('.') + 1)));
                        o.natives.put(w[1], to);
                    }
                    case "end" -> { }
                    default -> throw new IllegalArgumentException(file + ":" + n + ": unknown directive " + w[0]);
                }
            }
        }
        return o;
    }
}
