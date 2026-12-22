import java.io.*;
import java.nio.charset.StandardCharsets;
import java.text.*;
import java.time.chrono.IsoChronology;
import java.time.format.*;
import java.util.*;
import sun.util.locale.provider.*;

/** Writes the English names and patterns for dates that this JDK uses. Lines are tab-separated; the first field says what follows. */
final class TimeData {
    static final Locale[] LOCALES = {Locale.ROOT, Locale.ENGLISH, Locale.US, Locale.UK, Locale.CANADA, new Locale("en", "AU")};
    static PrintWriter out;
    static void line(Object... xs) { StringJoiner j = new StringJoiner("\t"); for (Object x : xs) j.add(x == null ? "\\0" : x.toString()); out.print(j + "\n"); }

    public static void main(String[] args) throws Exception {
        out = new PrintWriter(new OutputStreamWriter(new FileOutputStream(args[0]), StandardCharsets.UTF_8));
        Map<String, List<String>> rows = new LinkedHashMap<>();   // a row of names and the locales that share it
        for (Locale l : LOCALES) {
            String n = l.toString();
            DateFormatSymbols s = new DateFormatSymbols(l);
            line("symbols", n, String.join("|", s.getEras()), String.join("|", s.getMonths()), String.join("|", s.getShortMonths()), String.join("|", s.getWeekdays()), String.join("|", s.getShortWeekdays()), String.join("|", s.getAmPmStrings()), s.getLocalPatternChars());
            line("week", n, CalendarDataUtility.retrieveFirstDayOfWeek(l), CalendarDataUtility.retrieveMinimalDaysInFirstWeek(l));
            for (int d = -1; d < 4; d++) for (int t = -1; t < 4; t++) if (d >= 0 || t >= 0)
                line("pattern", n, d, t, ((SimpleDateFormat) (d < 0 ? DateFormat.getTimeInstance(t, l) : t < 0 ? DateFormat.getDateInstance(d, l) : DateFormat.getDateTimeInstance(d, t, l))).toPattern());
            line("short", n, LocaleProviderAdapter.getResourceBundleBased().getLocaleResources(l).getDateTimePattern(DateFormat.SHORT, DateFormat.SHORT, Calendar.getInstance(l)));
            for (int d = -1; d < 4; d++) for (int t = -1; t < 4; t++) if (d >= 0 || t >= 0)
                line("timepattern", n, d, t, DateTimeFormatterBuilder.getLocalizedDateTimePattern(d < 0 ? null : FormatStyle.values()[d], t < 0 ? null : FormatStyle.values()[t], IsoChronology.INSTANCE, l));
            for (int f = 0; f < 17; f++) for (int style : new int[] {0, 1, 2, 4, 0x8001, 0x8002, 0x8004}) {
                for (boolean time : new boolean[] {false, true}) {   // java.util.Calendar and java.time have names of their own
                    StringJoiner values = new StringJoiner("|"); boolean any = false;
                    if (style != 0) for (int v = 0; v < 14; v++) { String x = time ? CalendarDataUtility.retrieveJavaTimeFieldValueName("gregory", f, v, style, l) : CalendarDataUtility.retrieveFieldValueName("gregory", f, v, style, l); any |= x != null; values.add(x == null ? "\\0" : x); }
                    if (any) line(time ? "timename" : "name", n, f, style, values);
                    Map<String, Integer> names = time ? CalendarDataUtility.retrieveJavaTimeFieldValueNames("gregory", f, style, l) : CalendarDataUtility.retrieveFieldValueNames("gregory", f, style, l);
                    if (names != null && !names.isEmpty()) { StringJoiner j = new StringJoiner("|"); names.forEach((k, v) -> j.add(k + "=" + v)); line(time ? "timenames" : "names", n, f, style, j); }
                }
            }
            ResourceBundle texts = LocaleProviderAdapter.getResourceBundleBased().getLocaleResources(l).getJavaTimeFormatData();
            for (String key : new String[] {"timezone.gmtZeroFormat", "QuarterNames", "standalone.QuarterNames", "QuarterAbbreviations", "standalone.QuarterAbbreviations", "QuarterNarrows", "standalone.QuarterNarrows"})
                line("text", n, key, texts.containsKey(key) ? texts.getObject(key) instanceof String[] all ? "[" + String.join("|", all) : "=" + texts.getString(key) : "-");
            Set<String> listed = new LinkedHashSet<>();
            for (String[] z : TimeZoneNameUtility.getZoneStrings(l)) { listed.add(z[0]); rows.computeIfAbsent("zone\t" + String.join("\t", z), k -> new ArrayList<>()).add(n); }
            line("order", n, String.join(",", listed));   // parsing takes the first match
            for (String id : new TreeSet<>(Arrays.asList(TimeZone.getAvailableIDs()))) if (!listed.contains(id)) {
                String[] z = TimeZoneNameUtility.retrieveDisplayNames(id, l);
                if (z != null) { StringJoiner j = new StringJoiner("\t"); for (String x : z) j.add(x == null ? "\\0" : x); rows.computeIfAbsent("unlisted\t" + j, k -> new ArrayList<>()).add(n); }
            }
        }
        java.lang.reflect.Method dst = null;   // later updates of a JDK also ask this; its answer decides which name is the summer one
        for (var m : TimeZoneNameUtility.class.getMethods()) if (m.getName().equals("explicitDstOffset")) dst = m;
        if (dst != null) for (String id : new TreeSet<>(Arrays.asList(TimeZone.getAvailableIDs()))) { Object offset = dst.invoke(null, id); if (offset != null) line("dst", id, offset); }
        rows.forEach((k, v) -> out.print(k + "\t" + String.join(",", v) + "\n"));
        out.close();
    }
}
