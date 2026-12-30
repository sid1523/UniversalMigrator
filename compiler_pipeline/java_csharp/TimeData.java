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
    static String values(String calendar, int f, int style, Locale l, boolean time) {
        StringJoiner values = new StringJoiner("|"); boolean any = false; if (style == 0) return null;
        for (int v = 0; v < 14; v++) { String x = time ? CalendarDataUtility.retrieveJavaTimeFieldValueName(calendar, f, v, style, l) : CalendarDataUtility.retrieveFieldValueName(calendar, f, v, style, l); any |= x != null; values.add(x == null ? "\\0" : x); }
        return any ? values.toString() : null;
    }
    static String names(String calendar, int f, int style, Locale l, boolean time) {
        Map<String, Integer> names = time ? CalendarDataUtility.retrieveJavaTimeFieldValueNames(calendar, f, style, l) : CalendarDataUtility.retrieveFieldValueNames(calendar, f, style, l);
        if (names == null || names.isEmpty()) return null; StringJoiner j = new StringJoiner("|"); names.forEach((k, v) -> j.add(k + "=" + v)); return j.toString();
    }
    /** Adds a line of names for one locale to the row that has the same ones. */
    static void share(Map<String, List<String>> rows, Object kind, String locale, Object... xs) { StringJoiner j = new StringJoiner("\t"); j.add(kind.toString()); for (Object x : xs) j.add(x == null ? "\\0" : x.toString()); rows.computeIfAbsent(j.toString(), k -> new ArrayList<>()).add(locale); }
    static void line(Object... xs) { StringJoiner j = new StringJoiner("\t"); for (Object x : xs) j.add(x == null ? "\\0" : x.toString()); out.print(j + "\n"); }

    public static void main(String[] args) throws Exception {
        write(args[0], LOCALES);
write(args[1], Locale.getAvailableLocales()); numbers(args[2]);
    }
    /** Every locale of this JDK, in its order, with how it writes numbers. */
    static void numbers(String file) throws Exception {
        out = new PrintWriter(new OutputStreamWriter(new FileOutputStream(file), StandardCharsets.UTF_8));
        List<String> all = new ArrayList<>(); for (Locale l : Locale.getAvailableLocales()) all.add(l.toString());
        for (Class<? extends java.util.spi.LocaleServiceProvider> of : List.of(java.text.spi.NumberFormatProvider.class, java.text.spi.DecimalFormatSymbolsProvider.class, java.text.spi.DateFormatProvider.class, java.text.spi.DateFormatSymbolsProvider.class)) {   // each has an order of its own
            StringJoiner j = new StringJoiner(","); for (Locale l : LocaleServiceProviderPool.getPool(of).getAvailableLocales()) { int at = all.indexOf(l.toString()); if (at < 0) throw new IllegalStateException("not among all locales: " + l); j.add("" + at); }
            line("!" + of.getSimpleName(), j);
        }
        for (Locale l : Locale.getAvailableLocales()) {
            List<Object> f = new ArrayList<>(List.of(l.toString(), l.getLanguage(), l.getCountry(), l.getVariant(), l.toLanguageTag()));
            String[] e = (String[]) resources(java.text.spi.DecimalFormatSymbolsProvider.class, l).getDecimalFormatSymbolsData()[0], p = resources(java.text.spi.NumberFormatProvider.class, l).getNumberPatterns();
            for (int i = 0; i < 13; i++) f.add(i < e.length ? e[i] : "");
            f.add(p[0]); f.add(p[1]); f.add(p[2]); DecimalFormatSymbols s = new DecimalFormatSymbols(l); f.add(s.getInternationalCurrencySymbol()); f.add(s.getCurrencySymbol()); f.add(s.getCurrency().getDefaultFractionDigits());
            line(f.toArray());
        }
        out.close();
    }
    static LocaleResources resources(Class<? extends java.util.spi.LocaleServiceProvider> of, Locale l) {
        LocaleProviderAdapter a = LocaleProviderAdapter.getAdapter(of, l); return (a instanceof ResourceBundleBasedAdapter ? a : LocaleProviderAdapter.getResourceBundleBased()).getLocaleResources(l);
    }
    static void write(String file, Locale[] locales) throws Exception {
        out = new PrintWriter(new OutputStreamWriter(new FileOutputStream(file), StandardCharsets.UTF_8));
        Map<String, List<String>> rows = new LinkedHashMap<>();   // a row of names and the locales that share it
        for (int at = 0; at < locales.length; at += 32)   // in parallel, joined in the order of the locales; a batch at a time for the memory
            for (Map<String, List<String>> some : Arrays.stream(locales, at, Math.min(at + 32, locales.length)).parallel().map(TimeData::rows).toList())
                some.forEach((k, v) -> rows.computeIfAbsent(k, x -> new ArrayList<>()).addAll(v));
        java.lang.reflect.Method dst = null;   // later updates of a JDK also ask this; its answer decides which name is the summer one
        for (var m : TimeZoneNameUtility.class.getMethods()) if (m.getName().equals("explicitDstOffset")) dst = m;
        if (dst != null) for (String id : new TreeSet<>(Arrays.asList(TimeZone.getAvailableIDs()))) { Object offset = dst.invoke(null, id); if (offset != null) line("dst", id, offset); }
        rows.forEach((k, v) -> out.print(k + "\t" + String.join(",", v) + "\n"));
        out.close();
    }
    static Map<String, List<String>> rows(Locale l) {
        Map<String, List<String>> rows = new LinkedHashMap<>();
        String n = l.toString();
        DateFormatSymbols s = new DateFormatSymbols(l);
        share(rows, "symbols", n, String.join("|", s.getEras()), String.join("|", s.getMonths()), String.join("|", s.getShortMonths()), String.join("|", s.getWeekdays()), String.join("|", s.getShortWeekdays()), String.join("|", s.getAmPmStrings()), s.getLocalPatternChars());
        share(rows, "week", n, CalendarDataUtility.retrieveFirstDayOfWeek(l), CalendarDataUtility.retrieveMinimalDaysInFirstWeek(l));
        for (int d = -1; d < 4; d++) for (int t = -1; t < 4; t++) if (d >= 0 || t >= 0)
            share(rows, "pattern", n, d, t, ((SimpleDateFormat) (d < 0 ? DateFormat.getTimeInstance(t, l) : t < 0 ? DateFormat.getDateInstance(d, l) : DateFormat.getDateTimeInstance(d, t, l))).toPattern());
        share(rows, "short", n, LocaleProviderAdapter.getResourceBundleBased().getLocaleResources(l).getDateTimePattern(DateFormat.SHORT, DateFormat.SHORT, Calendar.getInstance(l)));
        for (int d = -1; d < 4; d++) for (int t = -1; t < 4; t++) if (d >= 0 || t >= 0)
            share(rows, "timepattern", n, d, t, DateTimeFormatterBuilder.getLocalizedDateTimePattern(d < 0 ? null : FormatStyle.values()[d], t < 0 ? null : FormatStyle.values()[t], IsoChronology.INSTANCE, l));
        for (int f = 0; f < 17; f++) for (int style : new int[] {0, 1, 2, 4, 0x8001, 0x8002, 0x8004}) {
            for (boolean time : new boolean[] {false, true}) {   // java.util.Calendar and java.time have names of their own
                String values = values("gregory", f, style, l, time), names = names("gregory", f, style, l, time);
                if (values != null) share(rows, time ? "timename" : "name", n, f, style, values);
                if (names != null) share(rows, time ? "timenames" : "names", n, f, style, names);
                for (String other : new String[] {"buddhist", "japanese"}) {   // only what differs, with a mark where these have nothing
                    String v = values(other, f, style, l, time), m = names(other, f, style, l, time);
                    if (!Objects.equals(v, values)) share(rows, other + (time ? "timename" : "name"), n, f, style, v == null ? "-" : v);
                    if (!Objects.equals(m, names)) share(rows, other + (time ? "timenames" : "names"), n, f, style, m == null ? "-" : m);
                }
            }
        }
        ResourceBundle texts = LocaleProviderAdapter.getResourceBundleBased().getLocaleResources(l).getJavaTimeFormatData();
        for (String key : new String[] {"timezone.gmtZeroFormat", "QuarterNames", "standalone.QuarterNames", "QuarterAbbreviations", "standalone.QuarterAbbreviations", "QuarterNarrows", "standalone.QuarterNarrows"})
            share(rows, "text", n, key, texts.containsKey(key) ? texts.getObject(key) instanceof String[] all ? "[" + String.join("|", all) : "=" + texts.getString(key) : "-");
        Set<String> listed = new LinkedHashSet<>();
        for (String[] z : TimeZoneNameUtility.getZoneStrings(l)) { listed.add(z[0]); rows.computeIfAbsent("zone\t" + String.join("\t", z), k -> new ArrayList<>()).add(n); }
        share(rows, "order", n, String.join(",", listed));   // parsing takes the first match
        for (String id : new TreeSet<>(Arrays.asList(TimeZone.getAvailableIDs()))) if (!listed.contains(id)) {
            String[] z = TimeZoneNameUtility.retrieveDisplayNames(id, l);
            if (z != null) { StringJoiner j = new StringJoiner("\t"); for (String x : z) j.add(x == null ? "\\0" : x); rows.computeIfAbsent("unlisted\t" + j, k -> new ArrayList<>()).add(n); }
        }
        return rows;
    }
}
