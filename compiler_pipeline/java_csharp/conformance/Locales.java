import java.beans.*;
import java.text.*;
import java.util.*;
class Locales {
    static void show(Locale l) {
        StringBuilder b = new StringBuilder(l.toString()); double[] ds = {1234567.891, -0.5, 0, 1e15, Double.NaN, Double.NEGATIVE_INFINITY};
        for (double d : ds) b.append('|').append(NumberFormat.getInstance(l).format(d));
        b.append('|').append(NumberFormat.getIntegerInstance(l).format(98765.5)).append('|').append(NumberFormat.getPercentInstance(l).format(-0.256)).append('|').append(new DecimalFormat("0.###E0", new DecimalFormatSymbols(l)).format(-12345));
        System.out.println(b);
    }
    public static void main(String[] args) throws Exception {
        Locale[] all = Locale.getAvailableLocales(); System.out.println(all.length); StringBuilder names = new StringBuilder(); for (Locale l : all) names.append(l).append(' '); System.out.println(names);
        for (Locale l : all) show(l); show(new Locale("de", "US")); show(new Locale("fr", "JP"));
        for (Locale l : all) { NumberFormat f = NumberFormat.getCurrencyInstance(l); System.out.println(l + " " + f.format(-1234.567) + " " + f.format(0.05)); }
        System.out.println(NumberFormat.getInstance(Locale.GERMANY).parse("1.234,5") + " " + NumberFormat.getInstance(Locale.FRANCE).parse("1\u202f234,5"));
        Calendar c = new GregorianCalendar(TimeZone.getTimeZone("Europe/Berlin"), Locale.GERMANY); c.clear(); c.set(2024, Calendar.MARCH, 5, 14, 7, 9);
        for (String n : "de de_DE de_AT de_CH fr fr_FR fr_CA es es_ES es_MX it it_IT pt_BR pt_PT nl_NL sv sv_SE da_DK nb_NO fi_FI pl_PL cs_CZ hu_HU ru_RU uk_UA tr_TR el_GR ja ja_JP zh_CN zh_TW ko_KR en_GB en_AU en_IN".split(" ")) {
            String[] p = n.split("_"); Locale l = new Locale(p[0], p.length > 1 ? p[1] : "");
            for (int s = 0; s < 4; s++) { DateFormat f = DateFormat.getDateTimeInstance(s, s, l); f.setTimeZone(c.getTimeZone()); String t = f.format(c.getTime()); System.out.println(n + " " + t + " " + (s == 0 ? "" : f.parse(t).getTime())); }
            for (int m = 0; m < 12; m++) { c.set(Calendar.MONTH, m); SimpleDateFormat f = new SimpleDateFormat("d MMMM MMM LLLL LLL EEEE EEE a", l); f.setTimeZone(c.getTimeZone()); System.out.println(f.format(c.getTime())); } c.set(Calendar.MONTH, 2);
            Calendar w = Calendar.getInstance(l); System.out.println(w.getFirstDayOfWeek() + " " + w.getMinimalDaysInFirstWeek() + " " + c.getDisplayName(Calendar.MONTH, Calendar.LONG, l) + " " + new TreeMap<>(c.getDisplayNames(Calendar.DAY_OF_WEEK, Calendar.SHORT, l)) + " " + TimeZone.getTimeZone("Europe/Berlin").getDisplayName(true, TimeZone.LONG, l));
        }
        TimeZone zone = TimeZone.getTimeZone("America/New_York"); Date day = c.getTime();
        for (Locale l : all) {   // every locale of the JDK
            StringBuilder b = new StringBuilder(l.toString()); for (int k = 0; k < 4; k++) { DateFormat f = DateFormat.getDateTimeInstance(k, k, l); f.setTimeZone(zone); b.append('|').append(f.format(day)); }
            SimpleDateFormat f = new SimpleDateFormat("G yyyy MMMM LLL EEEE EEE a zzzz z", l); f.setTimeZone(zone); b.append('|').append(f.format(day)); Calendar w = new GregorianCalendar(zone, l); System.out.println(b.append('|').append(w.getFirstDayOfWeek()).append(w.getMinimalDaysInFirstWeek()));
        }
        for (Locale[] some : new Locale[][] {NumberFormat.getAvailableLocales(), DateFormat.getAvailableLocales(), DateFormatSymbols.getAvailableLocales(), DecimalFormatSymbols.getAvailableLocales(), Calendar.getAvailableLocales()}) System.out.println(some.length + " " + Arrays.toString(some));
        Locale thai = new Locale("th", "TH");
        for (Locale l : new Locale[] {thai, new Locale("ja", "JP", "JP")}) for (int y : new int[] {1868, 1900, 1926, 1989, 2019, 2024}) {
            Calendar w = Calendar.getInstance(zone, l); w.setTimeInMillis(new GregorianCalendar(y, Calendar.MAY, 1).getTimeInMillis()); w.add(Calendar.MONTH, 1); w.set(Calendar.DAY_OF_MONTH, 3); w.roll(Calendar.YEAR, 1);
            SimpleDateFormat f = new SimpleDateFormat("GGGG y/MM/dd EEE", l); f.setTimeZone(zone); String t = f.format(w.getTime());
            System.out.println(w.getClass().getName() + " " + t + " " + w.get(Calendar.ERA) + " " + w.get(Calendar.YEAR) + " " + w.getActualMaximum(Calendar.DAY_OF_YEAR) + " " + w.getDisplayName(Calendar.ERA, Calendar.LONG, Locale.US) + " " + w.getDisplayNames(Calendar.ERA, Calendar.ALL_STYLES, l).size() + " " + f.parse(t).equals(w.getTime()));
        }
        String[] words = {"a", "A", "b", "", "stra\u00dfe", "STRASSE", "\u0130", "i", "I", "\u0131", "\u10d0", "\u1c90", "\ud83a\udd00", "\ud83a\udd22", "\ud801\udc00", "\ud801\udc28", "\ud801\udc29", "\ud801", "\udc00", "\udc28", "x\ud801\udc00y", "X\ud801\udc28Y", "x\ud801", "x\udc00", "\ud83a", "\ufb01", "\uffff"};
        for (String x : words) { StringBuilder b = new StringBuilder(); for (String y : words) b.append(x.equalsIgnoreCase(y) ? 'e' : '-').append(x.compareToIgnoreCase(y)).append(' ').append(x.regionMatches(true, 0, y, 0, 1)).append(x.regionMatches(true, 1, y, 1, 2) ? '+' : '.').append(' '); System.out.println(b); }
        Locale lt = new Locale("lt"); StringBuilder cased = new StringBuilder();   // Lithuanian keeps the dot of i and j below other marks
        for (String a : new String[] {"", "x", "I", "J", "i", "j", "\u012e", "\u012f", "\u00cc", "\u00cd", "\u0128", "\u0130", "\u1d62", "\u2071", "\u00e9"}) for (String b : new String[] {"", "\u0307", "\u0300", "\u0301\u0307", "\u0307\u0301", "a", "\u017d"}) for (String z : new String[] {"", "I", "k"})
            cased.append((z + a + b).toLowerCase(lt)).append('|').append((z + a + b).toUpperCase(lt)).append('|').append((a + b + z).toUpperCase(lt)).append(' ');
        for (String x : cased.toString().split(" ")) { StringBuilder b = new StringBuilder(); for (char h : x.toCharArray()) b.append(Integer.toHexString(h)).append(' '); System.out.println(b); }
        PropertyChangeSupport s = new PropertyChangeSupport("bean"); PropertyChangeListener any = e -> System.out.println("any " + e.getPropertyName() + " " + e.getOldValue() + " " + e.getNewValue() + " " + e.getSource()), one = e -> System.out.println("one " + e.getNewValue());
        s.addPropertyChangeListener(any); s.addPropertyChangeListener("x", one); s.firePropertyChange("x", 1, 2); s.firePropertyChange("x", 2, 2); s.firePropertyChange("y", null, null); s.firePropertyChange("z", true, false); s.fireIndexedPropertyChange("x", 3, "a", "b");
        System.out.println(s.hasListeners("x") + " " + s.getPropertyChangeListeners().length + " " + s.getPropertyChangeListeners("x").length); s.removePropertyChangeListener(any); System.out.println(s.hasListeners("y")); s.removePropertyChangeListener("x", one); s.firePropertyChange("x", 1, 2);
    }
}
