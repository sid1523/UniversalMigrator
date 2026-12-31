import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;

/** Batch observations of the JDK's pure, double-only Math overloads.
 *  stdin contains only fixed numeric vectors from discovery.py. */
final class MathProbe {
    public static void main(String[] args) throws Exception {
        var reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.US_ASCII));
        var cases = new ArrayList<Double[]>();
        for (String line; (line = reader.readLine()) != null;) {
            cases.add(Arrays.stream(line.split(" ")).map(Double::valueOf).toArray(Double[]::new));
        }
        for (Method method : Math.class.getDeclaredMethods()) {
            int flags = method.getModifiers();
            int n = method.getParameterCount();
            if (!Modifier.isPublic(flags) || !Modifier.isStatic(flags)
                    || method.getReturnType() != double.class || n < 1 || n > 2
                    || !Arrays.stream(method.getParameterTypes()).allMatch(t -> t == double.class)) {
                continue;
            }
            var row = new StringBuilder(method.getName()).append(' ').append(n);
            for (Double[] sample : cases) {
                if (sample.length == n) {
                    row.append(' ').append(method.invoke(null, (Object[]) sample));
                }
            }
            System.out.println(row);
        }
    }
}
