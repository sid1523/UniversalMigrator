import java.text.*;
import java.time.*;
import java.time.format.*;
import java.time.temporal.*;
import java.util.*;

/** Number, date, and currency formatting/parsing in German, French, Japanese,
 * and Arabic (ar-EG). Non-ASCII and control code units are escaped as U+XXXX
 * (written with a backslash-u escape) so U+0020, U+00A0, U+202F, U+200F, U+061C,
 * and locale scripts remain exact regardless of console encoding.
 * Run on JDK 17 (default CLDR provider). */
public class LocaleFormats {
    static String esc(String s) {
        if (s == null) return "null";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch < 0x20 || ch >= 0x7f) {
                sb.append(String.format(Locale.ROOT, "\\u%04X", (int) ch));
            } else {
                sb.append(ch);
            }
        }
        return sb.toString();
    }

    @FunctionalInterface
    interface ThrowingSupplier {
        Object get() throws Throwable;
    }

    static void show(String label, ThrowingSupplier supplier) {
        try {
            Object val = supplier.get();
            System.out.println(label + " = " + esc(String.valueOf(val)));
        } catch (Throwable t) {
            System.out.println(label + " ! " + t.getClass().getName() + ": " + esc(t.getMessage()));
        }
    }

    public static void main(String[] args) {
        Locale.setDefault(Locale.US);
        TimeZone.setDefault(TimeZone.getTimeZone("UTC"));

        Locale[] locales = {
            Locale.GERMANY,
            Locale.FRANCE,
            Locale.JAPAN,
            Locale.forLanguageTag("ar-EG")
        };
        String[] zoneIds = {"Europe/Berlin", "Europe/Paris", "Asia/Tokyo", "Africa/Cairo"};

        Date sampleDate = new Date(1709172345678L); // 2024-02-29T02:05:45.678Z
        ZonedDateTime sampleZdt = ZonedDateTime.of(2024, 9, 15, 14, 7, 9, 0, ZoneId.of("UTC"));
        LocalDate sampleLd = LocalDate.of(2024, 2, 29);

        double[] nums = {0.0, -0.0, 1234.5678, -987654.321, Double.NaN, Double.POSITIVE_INFINITY};
        double[] money = {0.0, 1234.56, 1234.565, -12.5};
        int[] styles = {DateFormat.FULL, DateFormat.LONG, DateFormat.MEDIUM, DateFormat.SHORT};
        String[] styleNames = {"FULL", "LONG", "MEDIUM", "SHORT"};
        FormatStyle[] fStyles = {FormatStyle.FULL, FormatStyle.LONG, FormatStyle.MEDIUM, FormatStyle.SHORT};

        for (int idx = 0; idx < locales.length; idx++) {
            Locale loc = locales[idx];
            String tag = loc.toLanguageTag();
            TimeZone tz = TimeZone.getTimeZone(zoneIds[idx]);

            // DecimalFormatSymbols
            DecimalFormatSymbols syms = DecimalFormatSymbols.getInstance(loc);
            show(tag + ".symbols.chars", () ->
                "dec=" + syms.getDecimalSeparator()
                + "|grp=" + syms.getGroupingSeparator()
                + "|minus=" + syms.getMinusSign()
                + "|pct=" + syms.getPercent()
                + "|pmil=" + syms.getPerMill()
                + "|zero=" + syms.getZeroDigit()
                + "|mdec=" + syms.getMonetaryDecimalSeparator()
                + "|mgrp=" + syms.getMonetaryGroupingSeparator());
            show(tag + ".symbols.strings", () ->
                "cur=" + syms.getCurrencySymbol()
                + "|icur=" + syms.getInternationalCurrencySymbol()
                + "|exp=" + syms.getExponentSeparator()
                + "|nan=" + syms.getNaN()
                + "|inf=" + syms.getInfinity());

            // NumberFormat: general, integer, percent
            NumberFormat nf = NumberFormat.getNumberInstance(loc);
            for (int n = 0; n < nums.length; n++) {
                double v = nums[n];
                show(tag + ".num." + n, () -> nf.format(v));
            }
            show(tag + ".num.long", () -> nf.format(1234567890L));
            show(tag + ".num.pattern", () -> ((DecimalFormat) nf).toPattern());
            String formattedNum = nf.format(1234.567);
            show(tag + ".num.parseRoundTrip", () -> nf.parse(formattedNum));
            show(tag + ".num.parseBad", () -> {
                try {
                    return nf.parse("XYZ");
                } catch (ParseException e) {
                    throw new ParseException(e.getMessage() + " [offset=" + e.getErrorOffset() + "]", e.getErrorOffset());
                }
            });

            NumberFormat intf = NumberFormat.getIntegerInstance(loc);
            show(tag + ".int.values", () -> intf.format(1234.5) + "|" + intf.format(1234.6) + "|" + intf.format(-2.5));

            NumberFormat pctf = NumberFormat.getPercentInstance(loc);
            show(tag + ".pct.values", () -> pctf.format(0.0) + "|" + pctf.format(0.256) + "|" + pctf.format(1.5) + "|" + pctf.format(-0.075));

            // Currency
            NumberFormat cf = NumberFormat.getCurrencyInstance(loc);
            Currency cur = cf.getCurrency();
            show(tag + ".cur.meta", () -> cur.getCurrencyCode() + "|frac=" + cur.getDefaultFractionDigits() + "|name=" + cur.getDisplayName(loc));
            show(tag + ".cur.pattern", () -> ((DecimalFormat) cf).toPattern());
            for (int m = 0; m < money.length; m++) {
                double v = money[m];
                show(tag + ".cur." + m, () -> cf.format(v));
            }
            String formattedCur = cf.format(1234.56);
            show(tag + ".cur.parseRoundTrip", () -> cf.parse(formattedCur));
            show(tag + ".cur.parseBad", () -> cf.parse("1234.56"));

            // Compact numbers
            NumberFormat compactShort = NumberFormat.getCompactNumberInstance(loc, NumberFormat.Style.SHORT);
            NumberFormat compactLong = NumberFormat.getCompactNumberInstance(loc, NumberFormat.Style.LONG);
            show(tag + ".compact.short", () -> compactShort.format(999) + "|" + compactShort.format(1000) + "|" + compactShort.format(1500000) + "|" + compactShort.format(2000000000L));
            show(tag + ".compact.long", () -> compactLong.format(1000) + "|" + compactLong.format(1500000));

            // Legacy DateFormat styles and patterns
            for (int s = 0; s < styles.length; s++) {
                int st = styles[s];
                String sn = styleNames[s];
                DateFormat df = DateFormat.getDateInstance(st, loc);
                df.setTimeZone(tz);
                show(tag + ".date." + sn, () -> df.format(sampleDate) + "|pat=" + ((SimpleDateFormat) df).toPattern());

                DateFormat tf = DateFormat.getTimeInstance(st, loc);
                tf.setTimeZone(tz);
                show(tag + ".time." + sn, () -> tf.format(sampleDate) + "|pat=" + ((SimpleDateFormat) tf).toPattern());
            }
            DateFormat dtf = DateFormat.getDateTimeInstance(DateFormat.LONG, DateFormat.SHORT, loc);
            dtf.setTimeZone(tz);
            show(tag + ".datetime.LONG_SHORT", () -> dtf.format(sampleDate));
            String formattedDt = dtf.format(sampleDate);
            show(tag + ".datetime.parseRoundTrip", () -> dtf.parse(formattedDt).getTime());

            SimpleDateFormat sdf = new SimpleDateFormat("EEEE, d MMMM yyyy G HH:mm:ss zzzz", loc);
            sdf.setTimeZone(tz);
            show(tag + ".sdf.custom", () -> sdf.format(sampleDate));
            show(tag + ".sdf.parseBad", () -> sdf.parse("not-a-date"));

            // java.time DateTimeFormatter
            for (int s = 0; s < fStyles.length; s++) {
                FormatStyle fs = fStyles[s];
                show(tag + ".jtime.date." + fs, () -> DateTimeFormatter.ofLocalizedDate(fs).withLocale(loc).format(sampleLd));
            }
            show(tag + ".jtime.pattern", () -> DateTimeFormatter.ofPattern("EEEE d MMMM yyyy G HH:mm", loc).format(sampleZdt));
            show(tag + ".jtime.monthDay", () -> Month.SEPTEMBER.getDisplayName(TextStyle.FULL, loc) + "|" + DayOfWeek.FRIDAY.getDisplayName(TextStyle.SHORT, loc));

            // String.format, MessageFormat, WeekFields
            show(tag + ".strfmt", () -> String.format(loc, "%,.2f|%+d|%tA|%<tB", 1234567.89, 42, sampleZdt));
            MessageFormat mf = new MessageFormat("{0,number,currency}|{0,number,percent}|{1,date,long}", loc);
            ((DateFormat) mf.getFormats()[2]).setTimeZone(tz);
            show(tag + ".msgfmt", () -> mf.format(new Object[]{1234.5, sampleDate}));
            show(tag + ".weekFields", () -> WeekFields.of(loc).getFirstDayOfWeek() + "|minDays=" + WeekFields.of(loc).getMinimalDaysInFirstWeek());
        }
    }
}
