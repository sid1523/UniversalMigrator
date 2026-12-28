import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;

public class IntervalMerger {
    static class Interval {
        final int start;
        final int end;

        Interval(int start, int end) {
            this.start = start;
            this.end = end;
        }

        @Override
        public String toString() {
            return "[" + start + "," + end + "]";
        }
    }

    public static List<Interval> merge(List<Interval> input) {
        List<Interval> sorted = new ArrayList<>(input);
        sorted.sort(Comparator.comparingInt((Interval iv) -> iv.start).thenComparingInt(iv -> iv.end));
        List<Interval> out = new ArrayList<>();
        for (Interval cur : sorted) {
            if (out.isEmpty() || out.get(out.size() - 1).end < cur.start) {
                out.add(cur);
            } else {
                Interval prev = out.get(out.size() - 1);
                out.set(out.size() - 1, new Interval(prev.start, Math.max(prev.end, cur.end)));
            }
        }
        return out;
    }

    public static void main(String[] args) {
        List<Interval> raw = Arrays.asList(
            new Interval(10, 14),
            new Interval(1, 3),
            new Interval(2, 6),
            new Interval(6, 7),
            new Interval(18, 22),
            new Interval(12, 19),
            new Interval(-5, -2)
        );
        List<Interval> merged = merge(raw);
        int covered = 0;
        int gaps = 0;
        for (int i = 0; i < merged.size(); i++) {
            Interval iv = merged.get(i);
            covered += iv.end - iv.start;
            if (i > 0) {
                gaps += iv.start - merged.get(i - 1).end;
            }
            System.out.println(iv);
        }
        System.out.println("count=" + merged.size() + " covered=" + covered + " gaps=" + gaps);
    }
}
