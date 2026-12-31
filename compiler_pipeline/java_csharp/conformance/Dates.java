import java.text.*;
import java.time.*;
import java.time.format.*;
import java.time.temporal.*;
import java.util.*;

/** Dates, calendars, time zones and their English text. */
public class Dates {
    static String parse(String pattern, String text) {
        SimpleDateFormat f = new SimpleDateFormat(pattern, Locale.US); f.setTimeZone(TimeZone.getTimeZone("America/New_York"));
        try { return f.parse(text).getTime() + " " + f.getTimeZone().getID(); } catch (ParseException e) { return e.getMessage() + " at " + e.getErrorOffset(); }
    }
    static void zone(String id) {
        TimeZone z = TimeZone.getTimeZone(id); StringBuilder b = new StringBuilder(z.getID() + " " + z.getRawOffset() + " " + z.getDSTSavings() + " " + z.useDaylightTime());
        for (long t : new long[] {-3000000000000L, 0, 1023400137000L, 1735689600000L, 4102444800000L}) b.append(' ').append(z.getOffset(t)).append(z.inDaylightTime(new Date(t)) ? "d" : "");
        System.out.println(b + " " + z.getDisplayName(false, TimeZone.LONG, Locale.US) + "/" + z.getDisplayName(true, TimeZone.SHORT, Locale.US) + "/" + z.getDisplayName(Locale.UK));
    }
    public static void main(String[] args) throws Exception {
        TimeZone.setDefault(TimeZone.getTimeZone("Europe/Paris"));
        Date d = new Date(1023400137000L);
        System.out.println(d + " " + d.getTime() + " " + d.hashCode() + " " + new Date(0) + " " + d.after(new Date(0)) + " " + d.toInstant() + " " + Date.from(Instant.ofEpochSecond(86400)));
        for (String id : new String[] {"GMT", "UTC", "America/Los_Angeles", "Asia/Kolkata", "Australia/Lord_Howe", "GMT+5:30", "PST", "EST", "Nowhere/Land", "Africa/Casablanca", "Europe/London", "Asia/Tokyo"}) zone(id);
        for (String p : new String[] {"EEE MMM dd HH:mm:ss zzz yyyy", "yyyy-MM-dd'T'HH:mm:ss.SSSZ", "yyyy-MM-dd'T'HH:mm:ssXXX", "GGGG yy M MMMM d D F w W E EEEE a h K k u Y zzzz", "YYYY-'W'ww"}) {
            SimpleDateFormat f = new SimpleDateFormat(p, Locale.US); System.out.println(f.format(d) + " | " + f.format(new Date(-62135769600000L)) + " | " + f.toPattern()); f.setTimeZone(TimeZone.getTimeZone("Asia/Tokyo")); System.out.println(f.format(d));
        }
        System.out.println(parse("EEE MMM dd HH:mm:ss zzz yyyy", "Thu Jun 06 17:48:57 EDT 2002")); System.out.println(parse("EEE MMM dd HH:mm:ss zzz yyyy", "Thu Jun 06 17:48:57 PST 2002")); System.out.println(parse("yyyy-MM-dd HH:mm z", "2020-02-30 25:00 Pacific Daylight Time"));
        System.out.println(parse("yyyy-MM-dd", "whatever")); System.out.println(parse("dd/MM/yy", "01/02/03")); System.out.println(parse("yyyy-MM-dd'T'HH:mm:ssXXX", "2021-03-04T05:06:07+09:00")); System.out.println(parse("MMMM d, yyyy h:mm a", "march 5, 1999 12:30 PM"));
        for (Locale l : new Locale[] {Locale.US, Locale.UK, Locale.ENGLISH, Locale.CANADA, Locale.ROOT}) {
            for (int s = 0; s < 4; s++) System.out.println(l + " " + DateFormat.getDateTimeInstance(s, 3 - s, l).format(d) + " | " + DateFormat.getDateInstance(s, l).format(d) + " | " + DateFormat.getTimeInstance(s, l).format(d));
            Calendar c = Calendar.getInstance(l); c.setTime(d); System.out.println(c.getFirstDayOfWeek() + " " + c.getMinimalDaysInFirstWeek() + " " + c.get(Calendar.WEEK_OF_YEAR) + " " + new TreeMap<>(c.getDisplayNames(Calendar.MONTH, Calendar.ALL_STYLES, l)) + " " + c.getDisplayName(Calendar.DAY_OF_WEEK, Calendar.LONG, l) + " " + c.getDisplayName(Calendar.ERA, Calendar.SHORT, l) + " " + c.getDisplayName(Calendar.AM_PM, Calendar.NARROW_FORMAT, l));
            System.out.println(WeekFields.of(l) + " " + DateTimeFormatter.ofLocalizedDate(FormatStyle.FULL).withLocale(l).format(LocalDate.of(2024, 2, 29)) + " " + DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).withLocale(l).format(LocalDateTime.of(2024, 2, 29, 13, 5)));
        }
        Calendar c = new GregorianCalendar(2024, Calendar.JANUARY, 31, 23, 59, 58);
        c.add(Calendar.MONTH, 1); System.out.println(c.getTime() + " " + c.getActualMaximum(Calendar.DAY_OF_MONTH)); c.roll(Calendar.MONTH, 11); c.set(Calendar.DAY_OF_WEEK, Calendar.MONDAY); System.out.println(c.getTime() + " " + c.getTimeInMillis());
        c.set(2024, Calendar.MARCH, 31, 2, 30, 0); System.out.println(c.getTime()); c.setLenient(false); c.set(Calendar.MONTH, 14); try { c.getTime(); } catch (IllegalArgumentException e) { System.out.println(e.getMessage()); }
        c = new GregorianCalendar(1582, Calendar.OCTOBER, 4); c.add(Calendar.DATE, 1); System.out.println(c.getTime() + " " + ((GregorianCalendar) c).isLeapYear(1500) + " " + ((GregorianCalendar) c).toZonedDateTime());
        System.out.println(String.format(Locale.US, "%tF %<tT %<tZ %<tz %<tA %<tb %<te %<tj %<tp %<ts %<tc", d) + " " + String.format("%tY", c));
        ZonedDateTime z = ZonedDateTime.of(2024, 10, 27, 2, 30, 0, 0, ZoneId.of("Europe/Paris"));
        System.out.println(z + " " + z.plusHours(1) + " " + z.withLaterOffsetAtOverlap() + " " + z.withZoneSameInstant(ZoneId.of("America/St_Johns")) + " " + ZoneId.of("Asia/Kolkata").getRules().getOffset(Instant.EPOCH) + " " + z.getZone().getRules().nextTransition(z.toInstant()));
        System.out.println(z.format(DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm VV z zzzz xxx O", Locale.US)) + " " + z.format(DateTimeFormatter.RFC_1123_DATE_TIME) + " " + ZonedDateTime.parse("2011-12-03T10:15:30+01:00[Europe/Paris]").toEpochSecond());
        for (Locale l : new Locale[] {Locale.US, Locale.UK, Locale.CANADA}) System.out.println(DateTimeFormatter.ofPattern("QQQ QQQQ QQQQQ qqqq LLL MMM MMMMM ccc EEEEE G a OOOO", l).format(z.withMonth(9)) + " " + Month.SEPTEMBER.getDisplayName(TextStyle.SHORT, l) + " " + DayOfWeek.MONDAY.getDisplayName(TextStyle.NARROW, l));
        try { ZoneId.of("Nowhere/Land"); } catch (DateTimeException e) { System.out.println(e.getMessage()); }
        System.out.println(ZoneId.systemDefault() + " " + ZoneId.getAvailableZoneIds().size() + " " + TimeZone.getAvailableIDs().length + " " + TimeZone.getAvailableIDs(19800000).length + " " + new SimpleTimeZone(3600000, "X", Calendar.MARCH, -1, Calendar.SUNDAY, 7200000, Calendar.OCTOBER, -1, Calendar.SUNDAY, 10800000).getOffset(1720000000000L));
    }
}
