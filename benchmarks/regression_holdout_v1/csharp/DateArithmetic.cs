using System;

struct SimpleDate
{
    public int Year;
    public int Month;
    public int Day;

    public SimpleDate(int y, int m, int d)
    {
        Year = y;
        Month = m;
        Day = d;
    }

    public static bool IsLeap(int y)
    {
        return (y % 4 == 0 && y % 100 != 0) || (y % 400 == 0);
    }

    public static int DaysInMonth(int y, int m)
    {
        switch (m)
        {
            case 2: return IsLeap(y) ? 29 : 28;
            case 4:
            case 6:
            case 9:
            case 11: return 30;
            default: return 31;
        }
    }

    public int DayOfYear()
    {
        int sum = Day;
        for (int m = 1; m < Month; m++)
        {
            sum += DaysInMonth(Year, m);
        }
        return sum;
    }

    public long ToEpochDay()
    {
        int y = Year;
        int m = Month;
        if (m <= 2) y -= 1;
        int era = (y >= 0 ? y : y - 399) / 400;
        int yoe = y - era * 400;
        int mp = m + (m > 2 ? -3 : 9);
        int doy = (153 * mp + 2) / 5 + Day - 1;
        int doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
        return era * 146097L + doe - 719468L;
    }

    public SimpleDate AddDays(int delta)
    {
        int y = Year, m = Month, d = Day;
        int rem = delta;
        while (rem > 0)
        {
            int left = DaysInMonth(y, m) - d;
            if (rem <= left) { d += rem; break; }
            rem -= (left + 1);
            d = 1;
            m++;
            if (m > 12) { m = 1; y++; }
        }
        return new SimpleDate(y, m, d);
    }

    public string Format()
    {
        return Year.ToString("D4") + "-" + Month.ToString("D2") + "-" + Day.ToString("D2");
    }
}

class DateArithmetic
{
    static void Main()
    {
        var a = new SimpleDate(2024, 2, 28);
        var b = a.AddDays(2);
        var c = new SimpleDate(2000, 12, 31).AddDays(1);
        long diff = new SimpleDate(2025, 1, 1).ToEpochDay() - new SimpleDate(2024, 1, 1).ToEpochDay();
        Console.WriteLine(a.Format() + " +2d=" + b.Format() + " doy=" + b.DayOfYear());
        Console.WriteLine("leap2000=" + SimpleDate.IsLeap(2000) + " leap1900=" + SimpleDate.IsLeap(1900));
        Console.WriteLine("roll=" + c.Format() + " diff2024=" + diff);
    }
}
