// Text, numbers and narrow integers where Java's own operator or method does something else than C#'s.
using System; using System.Collections.Generic; using System.Linq; using System.Text; class P {
static int U(int x) { return x; } static uint W(uint x) { return x; } static byte B(byte x) { return x; } static ushort H(ushort x) { return x; } static ulong L(ulong x) { return x; }
 static string I(string k) { unchecked { uint a = 4000000000; byte b = 250; ushort h = 65535; sbyte s = 127; short t = 32767; if (k == "inc") { for (int i = 0; i < 10; i++) { b++; a += 100000000; } h++; s++; t++; return a + " " + b + " " + h + " " + s + " " + t; } if (k == "cmp") { b += 10; h -= 1; a *= 7; s -= 1; b -= 20; return a + " " + b + " " + h + " " + s; } a <<= 3; b <<= 2; a ^= 0xFFFFFFFF; a--; uint z = 0; z--; b = (byte)~b; return a + " " + b + " " + z; } }
 static int Prop { get; set; } int P2 { get; set; } static byte PB { get; set; } static string Q(string k) { if (k == "p") { Prop = 5; Prop += 3; Prop *= 2; Prop++; var o = new P(); o.P2 -= 4; o.P2--; PB = 250; PB += 10; return Prop + " " + o.P2 + " " + PB; } if (k == "b") { var d = Encoding.UTF8.GetBytes("hé"); int n = 0; foreach (byte x in d) n += x; d[0] = 200; d[0] += 100; d[1]++; return n + " " + d[0] + " " + d[1] + " " + (d[2] > 127); } decimal m = 1.5m; m += 2; m *= 1.1m; string s = null; s += 1.0; s += true; int i = 7; i /= 2; i %= 2; byte e = 255; int was = e++; int now = ++e; return m + s + i + " " + was + now + e; }
 static string J(string[] x) { return string.Join("|", x); }
static string J<T>(IEnumerable<T> x) { return string.Join("|", x); }
static void Main() {
        try { Console.WriteLine("0: " + ("abc".StartsWith("AB", StringComparison.OrdinalIgnoreCase))); } catch (Exception e0) { Console.WriteLine("0: " + (e0 is ArgumentException)); }
        try { Console.WriteLine("1: " + ("abc".EndsWith("BC", StringComparison.OrdinalIgnoreCase))); } catch (Exception e1) { Console.WriteLine("1: " + (e1 is ArgumentException)); }
        try { Console.WriteLine("2: " + ("abc".StartsWith("AB", StringComparison.Ordinal))); } catch (Exception e2) { Console.WriteLine("2: " + (e2 is ArgumentException)); }
        try { Console.WriteLine("3: " + ("abc".IndexOf("B", StringComparison.OrdinalIgnoreCase))); } catch (Exception e3) { Console.WriteLine("3: " + (e3 is ArgumentException)); }
        try { Console.WriteLine("4: " + ("abcb".IndexOf("B", 2, StringComparison.OrdinalIgnoreCase))); } catch (Exception e4) { Console.WriteLine("4: " + (e4 is ArgumentException)); }
        try { Console.WriteLine("5: " + ("abc".Equals("ABC", StringComparison.OrdinalIgnoreCase))); } catch (Exception e5) { Console.WriteLine("5: " + (e5 is ArgumentException)); }
        try { Console.WriteLine("6: " + (string.Equals("abc", "ABC", StringComparison.OrdinalIgnoreCase))); } catch (Exception e6) { Console.WriteLine("6: " + (e6 is ArgumentException)); }
        try { Console.WriteLine("7: " + (string.Equals("abc", "ABC"))); } catch (Exception e7) { Console.WriteLine("7: " + (e7 is ArgumentException)); }
        try { Console.WriteLine("8: " + (Math.Sign(string.Compare("a", "B")))); } catch (Exception e8) { Console.WriteLine("8: " + (e8 is ArgumentException)); }
        try { Console.WriteLine("9: " + (Math.Sign(string.Compare("a", "A")))); } catch (Exception e9) { Console.WriteLine("9: " + (e9 is ArgumentException)); }
        try { Console.WriteLine("10: " + (Math.Sign(string.Compare("a", "A", true)))); } catch (Exception e10) { Console.WriteLine("10: " + (e10 is ArgumentException)); }
        try { Console.WriteLine("11: " + (Math.Sign(string.Compare("ab", "aB1")))); } catch (Exception e11) { Console.WriteLine("11: " + (e11 is ArgumentException)); }
        try { Console.WriteLine("12: " + (Math.Sign(string.Compare("a b", "ab")))); } catch (Exception e12) { Console.WriteLine("12: " + (e12 is ArgumentException)); }
        try { Console.WriteLine("13: " + (Math.Sign(string.Compare("a", "B", StringComparison.Ordinal)))); } catch (Exception e13) { Console.WriteLine("13: " + (e13 is ArgumentException)); }
        try { Console.WriteLine("14: " + (Math.Sign(string.Compare("a", "B", StringComparison.OrdinalIgnoreCase)))); } catch (Exception e14) { Console.WriteLine("14: " + (e14 is ArgumentException)); }
        try { Console.WriteLine("15: " + (Math.Sign("a".CompareTo("B")))); } catch (Exception e15) { Console.WriteLine("15: " + (e15 is ArgumentException)); }
        try { Console.WriteLine("16: " + (Math.Sign("x10".CompareTo("x9")))); } catch (Exception e16) { Console.WriteLine("16: " + (e16 is ArgumentException)); }
        try { Console.WriteLine("17: " + (Math.Sign(string.CompareOrdinal("a", "B")))); } catch (Exception e17) { Console.WriteLine("17: " + (e17 is ArgumentException)); }
        try { Console.WriteLine("18: " + (string.CompareOrdinal(null, "B") < 0)); } catch (Exception e18) { Console.WriteLine("18: " + (e18 is ArgumentException)); }
        try { Console.WriteLine("19: " + ("x".CompareTo(null) > 0)); } catch (Exception e19) { Console.WriteLine("19: " + (e19 is ArgumentException)); }
        try { Console.WriteLine("20: " + (J(new List<string>{"b","A","a","B","10","9","_"}.OrderBy(x => x)))); } catch (Exception e20) { Console.WriteLine("20: " + (e20 is ArgumentException)); }
        try { Console.WriteLine("21: " + (J(new List<string>{"b","A","a","B"}.OrderByDescending(x => x)))); } catch (Exception e21) { Console.WriteLine("21: " + (e21 is ArgumentException)); }
        try { Console.WriteLine("22: " + (J(new List<double>{2, 1.5, double.NaN}.OrderBy(x => x)))); } catch (Exception e22) { Console.WriteLine("22: " + (e22 is ArgumentException)); }
        try { Console.WriteLine("23: " + (J("a,b,,c".Split(new[]{','}, 2)))); } catch (Exception e23) { Console.WriteLine("23: " + (e23 is ArgumentException)); }
        try { Console.WriteLine("24: " + (J("a,b,,c".Split(new[]{','}, 3)))); } catch (Exception e24) { Console.WriteLine("24: " + (e24 is ArgumentException)); }
        try { Console.WriteLine("25: " + (J("a,b,,c".Split(',')))); } catch (Exception e25) { Console.WriteLine("25: " + (e25 is ArgumentException)); }
        try { Console.WriteLine("26: " + (J("a,b;,c".Split(',', ';')))); } catch (Exception e26) { Console.WriteLine("26: " + (e26 is ArgumentException)); }
        try { Console.WriteLine("27: " + (J(",a,,b,".Split(new[]{','}, StringSplitOptions.RemoveEmptyEntries)))); } catch (Exception e27) { Console.WriteLine("27: " + (e27 is ArgumentException)); }
        try { Console.WriteLine("28: " + (J(",a,,b,,c,".Split(new[]{','}, 2, StringSplitOptions.RemoveEmptyEntries)))); } catch (Exception e28) { Console.WriteLine("28: " + (e28 is ArgumentException)); }
        try { Console.WriteLine("29: " + (J(",a,,b,,c,".Split(new[]{','}, 3, StringSplitOptions.RemoveEmptyEntries)))); } catch (Exception e29) { Console.WriteLine("29: " + (e29 is ArgumentException)); }
        try { Console.WriteLine("30: " + (J("a--b-c".Split(new[]{"--", "-"}, StringSplitOptions.None)))); } catch (Exception e30) { Console.WriteLine("30: " + (e30 is ArgumentException)); }
        try { Console.WriteLine("31: " + (J("a--b-c".Split(new[]{"--"}, 1, StringSplitOptions.None)))); } catch (Exception e31) { Console.WriteLine("31: " + (e31 is ArgumentException)); }
        try { Console.WriteLine("32: " + ("a,b".Split(new[]{','}, 0).Length)); } catch (Exception e32) { Console.WriteLine("32: " + (e32 is ArgumentException)); }
        try { Console.WriteLine("33: " + ("".Split(',').Length)); } catch (Exception e33) { Console.WriteLine("33: " + (e33 is ArgumentException)); }
        try { Console.WriteLine("34: " + ("".Split(new[]{','}, StringSplitOptions.RemoveEmptyEntries).Length)); } catch (Exception e34) { Console.WriteLine("34: " + (e34 is ArgumentException)); }
        try { Console.WriteLine("35: " + (J("a  b\tc".Split()))); } catch (Exception e35) { Console.WriteLine("35: " + (e35 is ArgumentException)); }
        try { Console.WriteLine("36: " + (J("a  b\tc".Split((char[])null, StringSplitOptions.RemoveEmptyEntries)))); } catch (Exception e36) { Console.WriteLine("36: " + (e36 is ArgumentException)); }
        try { Console.WriteLine("37: " + (J("a.b|c".Split('.', '|')))); } catch (Exception e37) { Console.WriteLine("37: " + (e37 is ArgumentException)); }
        try { Console.WriteLine("38: " + (string.IsNullOrWhiteSpace("\u00a0\u2003\u0085"))); } catch (Exception e38) { Console.WriteLine("38: " + (e38 is ArgumentException)); }
        try { Console.WriteLine("39: " + ("\u00a0a\u2003".Trim().Length)); } catch (Exception e39) { Console.WriteLine("39: " + (e39 is ArgumentException)); }
        try { Console.WriteLine("40: " + ("\u200ba\ufeff".Trim().Length)); } catch (Exception e40) { Console.WriteLine("40: " + (e40 is ArgumentException)); }
        try { Console.WriteLine("41: " + (char.IsWhiteSpace('\u0085'))); } catch (Exception e41) { Console.WriteLine("41: " + (e41 is ArgumentException)); }
        try { Console.WriteLine("42: " + ("abc".Replace("", "x"))); } catch (Exception e42) { Console.WriteLine("42: " + (e42 is ArgumentException)); }
        try { Console.WriteLine("43: " + ("abca".Replace("a", null))); } catch (Exception e43) { Console.WriteLine("43: " + (e43 is ArgumentException)); }
        try { Console.WriteLine("44: " + ("abca".Replace('a', 'z'))); } catch (Exception e44) { Console.WriteLine("44: " + (e44 is ArgumentException)); }
        try { Console.WriteLine("45: " + ("a-b".IndexOf(""))); } catch (Exception e45) { Console.WriteLine("45: " + (e45 is ArgumentException)); }
        try { Console.WriteLine("46: " + ("abcabc".IndexOf('c', 3))); } catch (Exception e46) { Console.WriteLine("46: " + (e46 is ArgumentException)); }
        try { Console.WriteLine("47: " + (1e20.ToString())); } catch (Exception e47) { Console.WriteLine("47: " + (e47 is ArgumentException)); }
        try { Console.WriteLine("48: " + (1e14)); } catch (Exception e48) { Console.WriteLine("48: " + (e48 is ArgumentException)); }
        try { Console.WriteLine("49: " + (123456789012345.0)); } catch (Exception e49) { Console.WriteLine("49: " + (e49 is ArgumentException)); }
        try { Console.WriteLine("50: " + (0.0001)); } catch (Exception e50) { Console.WriteLine("50: " + (e50 is ArgumentException)); }
        try { Console.WriteLine("51: " + (0.00001)); } catch (Exception e51) { Console.WriteLine("51: " + (e51 is ArgumentException)); }
        try { Console.WriteLine("52: " + (0.000012345)); } catch (Exception e52) { Console.WriteLine("52: " + (e52 is ArgumentException)); }
        try { Console.WriteLine("53: " + (-1.5e-7)); } catch (Exception e53) { Console.WriteLine("53: " + (e53 is ArgumentException)); }
        try { Console.WriteLine("54: " + (1.5e300)); } catch (Exception e54) { Console.WriteLine("54: " + (e54 is ArgumentException)); }
        try { Console.WriteLine("55: " + (100.0)); } catch (Exception e55) { Console.WriteLine("55: " + (e55 is ArgumentException)); }
        try { Console.WriteLine("56: " + (1e10f)); } catch (Exception e56) { Console.WriteLine("56: " + (e56 is ArgumentException)); }
        try { Console.WriteLine("57: " + (1.5e-10f)); } catch (Exception e57) { Console.WriteLine("57: " + (e57 is ArgumentException)); }
        try { Console.WriteLine("58: " + (string.Format("{0:F0} {1:F0} {2:F0}", 2.5, 3.5, -2.5))); } catch (Exception e58) { Console.WriteLine("58: " + (e58 is ArgumentException)); }
        try { Console.WriteLine("59: " + (string.Format("{0:F2} {1:F2}", 0.125, 0.375))); } catch (Exception e59) { Console.WriteLine("59: " + (e59 is ArgumentException)); }
        try { Console.WriteLine("60: " + (string.Format("{0:0.00} {1:0} {2:#,##0.0}", 1.005m, 2.5, 12345.25))); } catch (Exception e60) { Console.WriteLine("60: " + (e60 is ArgumentException)); }
        try { Console.WriteLine("61: " + (string.Format("{0:D5} {1:X4} {2:x}", -42, 255, -1))); } catch (Exception e61) { Console.WriteLine("61: " + (e61 is ArgumentException)); }
        try { Console.WriteLine("62: " + (string.Format("{0:F1}|{1,8:F2}|{2,-6}|", 0.25m, 3.14159, "ab"))); } catch (Exception e62) { Console.WriteLine("62: " + (e62 is ArgumentException)); }
        try { Console.WriteLine("63: " + ($"{1.5,8:F2}|{42:D4}|{true}")); } catch (Exception e63) { Console.WriteLine("63: " + (e63 is ArgumentException)); }
        try { Console.WriteLine("64: " + (Math.Round(2.5) + " " + Math.Round(-1.25, 1))); } catch (Exception e64) { Console.WriteLine("64: " + (e64 is ArgumentException)); }
        try { Console.WriteLine("65: " + (7 / -2 + " " + 7 % -2 + " " + (-7 >> 1))); } catch (Exception e65) { Console.WriteLine("65: " + (e65 is ArgumentException)); }
        try { Console.WriteLine("66: " + ("abc"[1] + 1)); } catch (Exception e66) { Console.WriteLine("66: " + (e66 is ArgumentException)); }
        try { Console.WriteLine("67: " + ("" + 'a' + 1 + true + 1.0)); } catch (Exception e67) { Console.WriteLine("67: " + (e67 is ArgumentException)); }
        try { Console.WriteLine("68: " + (Convert.ToInt32(2.5) + Convert.ToInt32(3.5))); } catch (Exception e68) { Console.WriteLine("68: " + (e68 is ArgumentException)); }
        try { Console.WriteLine("69: " + (int.Parse(" 42 "))); } catch (Exception e69) { Console.WriteLine("69: " + (e69 is ArgumentException)); }
        try { Console.WriteLine("70: " + ("Straße".ToUpperInvariant())); } catch (Exception e70) { Console.WriteLine("70: " + (e70 is ArgumentException)); }
        try { Console.WriteLine("71: " + (string.Concat("a", null, "b"))); } catch (Exception e71) { Console.WriteLine("71: " + (e71 is ArgumentException)); }
        try { Console.WriteLine("72: " + (string.Join(",", new[]{1, 2, 3}))); } catch (Exception e72) { Console.WriteLine("72: " + (e72 is ArgumentException)); }
        try { Console.WriteLine("73: " + ("abc".Substring(1, 1) + "abc".Remove(1) + "abc".Insert(1, "-"))); } catch (Exception e73) { Console.WriteLine("73: " + (e73 is ArgumentException)); }
        try { Console.WriteLine("74: " + ("abc".PadLeft(5, '*') + "abc".PadRight(5) + "|")); } catch (Exception e74) { Console.WriteLine("74: " + (e74 is ArgumentException)); }
        try { Console.WriteLine("75: " + ("abcabc".LastIndexOf('b') + "abcabc".LastIndexOf("bc"))); } catch (Exception e75) { Console.WriteLine("75: " + (e75 is ArgumentException)); }
        try { Console.WriteLine("76: " + ("hello world".Contains("o w"))); } catch (Exception e76) { Console.WriteLine("76: " + (e76 is ArgumentException)); }
        try { Console.WriteLine("77: " + (new string('x', 3))); } catch (Exception e77) { Console.WriteLine("77: " + (e77 is ArgumentException)); }
        try { Console.WriteLine("78: " + (string.Concat("a", 1))); } catch (Exception e78) { Console.WriteLine("78: " + (e78 is ArgumentException)); }
        try { Console.WriteLine("79: " + (int.MaxValue + " " + long.MinValue + " " + byte.MaxValue)); } catch (Exception e79) { Console.WriteLine("79: " + (e79 is ArgumentException)); }
        try { Console.WriteLine("80: " + (unchecked(int.MaxValue + 1))); } catch (Exception e80) { Console.WriteLine("80: " + (e80 is ArgumentException)); }
        try { Console.WriteLine("81: " + (unchecked((int)3000000000))); } catch (Exception e81) { Console.WriteLine("81: " + (e81 is ArgumentException)); }
        try { Console.WriteLine("82: " + (unchecked((byte)300) + unchecked((sbyte)200))); } catch (Exception e82) { Console.WriteLine("82: " + (e82 is ArgumentException)); }
        try { Console.WriteLine("83: " + ((uint)5 - (uint)3)); } catch (Exception e83) { Console.WriteLine("83: " + (e83 is ArgumentException)); }
        try { Console.WriteLine("84: " + (uint.MaxValue)); } catch (Exception e84) { Console.WriteLine("84: " + (e84 is ArgumentException)); }
        try { Console.WriteLine("85: " + (unchecked(uint.MaxValue + 1u))); } catch (Exception e85) { Console.WriteLine("85: " + (e85 is ArgumentException)); }
        try { Console.WriteLine("86: " + (uint.MaxValue / 3)); } catch (Exception e86) { Console.WriteLine("86: " + (e86 is ArgumentException)); }
        try { Console.WriteLine("87: " + (4000000000u > 5)); } catch (Exception e87) { Console.WriteLine("87: " + (e87 is ArgumentException)); }
        try { Console.WriteLine("88: " + ((ulong)1 << 63)); } catch (Exception e88) { Console.WriteLine("88: " + (e88 is ArgumentException)); }
        try { Console.WriteLine("89: " + (ulong.MaxValue / 10)); } catch (Exception e89) { Console.WriteLine("89: " + (e89 is ArgumentException)); }
        try { Console.WriteLine("90: " + (ulong.MaxValue % 10)); } catch (Exception e90) { Console.WriteLine("90: " + (e90 is ArgumentException)); }
        try { Console.WriteLine("91: " + ((short)-5 >> 1)); } catch (Exception e91) { Console.WriteLine("91: " + (e91 is ArgumentException)); }
        try { Console.WriteLine("92: " + (1 << 33)); } catch (Exception e92) { Console.WriteLine("92: " + (e92 is ArgumentException)); }
        try { Console.WriteLine("93: " + (1L << 33)); } catch (Exception e93) { Console.WriteLine("93: " + (e93 is ArgumentException)); }
        try { Console.WriteLine("94: " + ((char)('a' + 1))); } catch (Exception e94) { Console.WriteLine("94: " + (e94 is ArgumentException)); }
        try { Console.WriteLine("95: " + ((int)'a')); } catch (Exception e95) { Console.WriteLine("95: " + (e95 is ArgumentException)); }
        try { Console.WriteLine("96: " + ('a' < 'b')); } catch (Exception e96) { Console.WriteLine("96: " + (e96 is ArgumentException)); }
        try { Console.WriteLine("97: " + ((int)-2.7)); } catch (Exception e97) { Console.WriteLine("97: " + (e97 is ArgumentException)); }
        try { Console.WriteLine("98: " + ((int)double.Parse("2.9"))); } catch (Exception e98) { Console.WriteLine("98: " + (e98 is ArgumentException)); }
        try { Console.WriteLine("99: " + ((long)1e18)); } catch (Exception e99) { Console.WriteLine("99: " + (e99 is ArgumentException)); }
        try { Console.WriteLine("100: " + (0.0 / 0)); } catch (Exception e100) { Console.WriteLine("100: " + (e100 is ArgumentException)); }
        try { Console.WriteLine("101: " + (5 % 3.5)); } catch (Exception e101) { Console.WriteLine("101: " + (e101 is ArgumentException)); }
        try { Console.WriteLine("102: " + (-7.5 % 2)); } catch (Exception e102) { Console.WriteLine("102: " + (e102 is ArgumentException)); }
        try { Console.WriteLine("103: " + (1.0f / 3 * 3 == 1.0f)); } catch (Exception e103) { Console.WriteLine("103: " + (e103 is ArgumentException)); }
        try { Console.WriteLine("104: " + (0.1 + 0.2 == 0.3)); } catch (Exception e104) { Console.WriteLine("104: " + (e104 is ArgumentException)); }
        try { Console.WriteLine("105: " + (0.1m + 0.2m)); } catch (Exception e105) { Console.WriteLine("105: " + (e105 is ArgumentException)); }
        try { Console.WriteLine("106: " + (1.10m * 2)); } catch (Exception e106) { Console.WriteLine("106: " + (e106 is ArgumentException)); }
        try { Console.WriteLine("107: " + (10m / 4)); } catch (Exception e107) { Console.WriteLine("107: " + (e107 is ArgumentException)); }
        try { Console.WriteLine("108: " + (1m / 3)); } catch (Exception e108) { Console.WriteLine("108: " + (e108 is ArgumentException)); }
        try { Console.WriteLine("109: " + (Math.Abs(-3) + Math.Max(2, 5) + Math.Min(2, 5))); } catch (Exception e109) { Console.WriteLine("109: " + (e109 is ArgumentException)); }
        try { Console.WriteLine("110: " + (Math.Pow(2, 10))); } catch (Exception e110) { Console.WriteLine("110: " + (e110 is ArgumentException)); }
        try { Console.WriteLine("111: " + (Math.Sqrt(2) > 1.41)); } catch (Exception e111) { Console.WriteLine("111: " + (e111 is ArgumentException)); }
        try { Console.WriteLine("112: " + (Math.Floor(-2.5) + " " + Math.Ceiling(-2.5) + " " + Math.Truncate(-2.5))); } catch (Exception e112) { Console.WriteLine("112: " + (e112 is ArgumentException)); }
        try { Console.WriteLine("113: " + (Math.Round(2.5, MidpointRounding.AwayFromZero))); } catch (Exception e113) { Console.WriteLine("113: " + (e113 is ArgumentException)); }
        try { Console.WriteLine("114: " + (Math.Sign(-4))); } catch (Exception e114) { Console.WriteLine("114: " + (e114 is ArgumentException)); }
        try { Console.WriteLine("115: " + (true ^ false)); } catch (Exception e115) { Console.WriteLine("115: " + (e115 is ArgumentException)); }
        try { Console.WriteLine("116: " + (!true | true)); } catch (Exception e116) { Console.WriteLine("116: " + (e116 is ArgumentException)); }
        try { Console.WriteLine("117: " + (5 & 3 | 8 ^ 2)); } catch (Exception e117) { Console.WriteLine("117: " + (e117 is ArgumentException)); }
        try { Console.WriteLine("118: " + (~5)); } catch (Exception e118) { Console.WriteLine("118: " + (e118 is ArgumentException)); }
        try { Console.WriteLine("119: " + ("a" + "b" == "ab")); } catch (Exception e119) { Console.WriteLine("119: " + (e119 is ArgumentException)); }
        try { Console.WriteLine("120: " + ("a" == null)); } catch (Exception e120) { Console.WriteLine("120: " + (e120 is ArgumentException)); }
        try { Console.WriteLine("121: " + ((object)"a" == null)); } catch (Exception e121) { Console.WriteLine("121: " + (e121 is ArgumentException)); }
        try { Console.WriteLine("122: " + (new List<int>{3,1,2}.Average())); } catch (Exception e122) { Console.WriteLine("122: " + (e122 is ArgumentException)); }
        try { Console.WriteLine("123: " + (J(new List<int>{3,1,2}.Where(x => x > 1).Select(x => x * 2)))); } catch (Exception e123) { Console.WriteLine("123: " + (e123 is ArgumentException)); }
        try { Console.WriteLine("124: " + (J(new List<int>{1,1,2}.Distinct()))); } catch (Exception e124) { Console.WriteLine("124: " + (e124 is ArgumentException)); }
        try { Console.WriteLine("125: " + (new List<int>{1,2,3}.Aggregate((a, b) => a * b))); } catch (Exception e125) { Console.WriteLine("125: " + (e125 is ArgumentException)); }
        try { Console.WriteLine("126: " + (new List<int>{1,2,3}.First() + new List<int>{1,2,3}.Last())); } catch (Exception e126) { Console.WriteLine("126: " + (e126 is ArgumentException)); }
        try { Console.WriteLine("127: " + (new List<int>{1,2,3}.Any(x => x > 2) && new List<int>{1,2}.All(x => x > 0))); } catch (Exception e127) { Console.WriteLine("127: " + (e127 is ArgumentException)); }
        try { Console.WriteLine("128: " + (new List<int>{1,2,3}.Count(x => x > 1))); } catch (Exception e128) { Console.WriteLine("128: " + (e128 is ArgumentException)); }
        try { Console.WriteLine("129: " + (J(new List<int>{1,2,3}.Skip(1).Take(1)))); } catch (Exception e129) { Console.WriteLine("129: " + (e129 is ArgumentException)); }
        try { Console.WriteLine("130: " + (J(new List<int>{1,2,3}.Reverse<int>()))); } catch (Exception e130) { Console.WriteLine("130: " + (e130 is ArgumentException)); }
        try { Console.WriteLine("131: " + (J(new List<string>{"bb","a","cc"}.GroupBy(x => x.Length).Select(g => g.Key + ":" + g.Count())))); } catch (Exception e131) { Console.WriteLine("131: " + (e131 is ArgumentException)); }
        try { Console.WriteLine("132: " + (new List<int>{1,2,3}.Contains(2))); } catch (Exception e132) { Console.WriteLine("132: " + (e132 is ArgumentException)); }
        try { Console.WriteLine("133: " + (new List<int>{5,6}.IndexOf(6))); } catch (Exception e133) { Console.WriteLine("133: " + (e133 is ArgumentException)); }
        try { Console.WriteLine("134: " + (J(new List<int>{1,2,3}.Concat(new List<int>{4})))); } catch (Exception e134) { Console.WriteLine("134: " + (e134 is ArgumentException)); }
        try { Console.WriteLine("135: " + (J(new List<int>{1,2,3}.Zip(new List<int>{4,5}, (a,b) => a*b)))); } catch (Exception e135) { Console.WriteLine("135: " + (e135 is ArgumentException)); }
        try { Console.WriteLine("136: " + (1.5.ToString("F2") + 3.ToString("D3") + 255.ToString("X"))); } catch (Exception e136) { Console.WriteLine("136: " + (e136 is ArgumentException)); }
        try { Console.WriteLine("137: " + (1234.5.ToString("N1"))); } catch (Exception e137) { Console.WriteLine("137: " + (e137 is ArgumentException)); }
        try { Console.WriteLine("138: " + ((1.5m).ToString("F3"))); } catch (Exception e138) { Console.WriteLine("138: " + (e138 is ArgumentException)); }
        try { Console.WriteLine("139: " + (Convert.ToString(5, 2))); } catch (Exception e139) { Console.WriteLine("139: " + (e139 is ArgumentException)); }
        try { Console.WriteLine("140: " + (Convert.ToInt32("ff", 16))); } catch (Exception e140) { Console.WriteLine("140: " + (e140 is ArgumentException)); }
        try { Console.WriteLine("141: " + (char.ToUpper('q'))); } catch (Exception e141) { Console.WriteLine("141: " + (e141 is ArgumentException)); }
        try { Console.WriteLine("142: " + (char.IsDigit('5') && char.IsLetterOrDigit('_'))); } catch (Exception e142) { Console.WriteLine("142: " + (e142 is ArgumentException)); }
        try { Console.WriteLine("143: " + ('5' - '0')); } catch (Exception e143) { Console.WriteLine("143: " + (e143 is ArgumentException)); }
        try { Console.WriteLine("144: " + ((int?)null ?? 7)); } catch (Exception e144) { Console.WriteLine("144: " + (e144 is ArgumentException)); }
        try { Console.WriteLine("145: " + (((int?)5).HasValue)); } catch (Exception e145) { Console.WriteLine("145: " + (e145 is ArgumentException)); }
        try { Console.WriteLine("146: " + (default(int) + default(double))); } catch (Exception e146) { Console.WriteLine("146: " + (e146 is ArgumentException)); }
        try { Console.WriteLine("147: " + ((new DateTime(2024,3,1) - new DateTime(2024,2,1)).TotalDays)); } catch (Exception e147) { Console.WriteLine("147: " + (e147 is ArgumentException)); }
        try { Console.WriteLine("148: " + (string.Format("{0,5}|{0,-5}|{{}}", 42))); } catch (Exception e148) { Console.WriteLine("148: " + (e148 is ArgumentException)); }
        try { Console.WriteLine("149: " + ($"{"a",3}{1 + 1}{(true ? "y" : "n")}")); } catch (Exception e149) { Console.WriteLine("149: " + (e149 is ArgumentException)); }
        try { Console.WriteLine("150: " + ("a\tb\\".Length)); } catch (Exception e150) { Console.WriteLine("150: " + (e150 is ArgumentException)); }
        try { Console.WriteLine("151: " + (@"a\b".Length)); } catch (Exception e151) { Console.WriteLine("151: " + (e151 is ArgumentException)); }
        try { Console.WriteLine("152: " + ("é".Length + "😀".Length)); } catch (Exception e152) { Console.WriteLine("152: " + (e152 is ArgumentException)); }
        try { Console.WriteLine("153: " + ("abc"["abc".Length - 1])); } catch (Exception e153) { Console.WriteLine("153: " + (e153 is ArgumentException)); }
        try { Console.WriteLine("154: " + (string.IsNullOrEmpty(""))); } catch (Exception e154) { Console.WriteLine("154: " + (e154 is ArgumentException)); }
        try { Console.WriteLine("155: " + ("A,b".ToLower().Split(',')[1])); } catch (Exception e155) { Console.WriteLine("155: " + (e155 is ArgumentException)); }
        try { Console.WriteLine("156: " + (new int[]{1,2,3}[1])); } catch (Exception e156) { Console.WriteLine("156: " + (e156 is ArgumentException)); }
        try { Console.WriteLine("157: " + (unchecked((uint)U(-1)))); } catch (Exception e157) { Console.WriteLine("157: " + (e157 is ArgumentException)); }
        try { Console.WriteLine("158: " + (unchecked((byte)U(300)) + " " + unchecked((sbyte)U(200)) + " " + unchecked((short)U(70000)) + " " + unchecked((ushort)U(-1)))); } catch (Exception e158) { Console.WriteLine("158: " + (e158 is ArgumentException)); }
        try { Console.WriteLine("159: " + (unchecked((byte)300) + " " + unchecked((sbyte)200))); } catch (Exception e159) { Console.WriteLine("159: " + (e159 is ArgumentException)); }
        try { Console.WriteLine("160: " + (unchecked(W(4000000000) + W(4000000000)))); } catch (Exception e160) { Console.WriteLine("160: " + (e160 is ArgumentException)); }
        try { Console.WriteLine("161: " + (unchecked(W(3) - W(5)))); } catch (Exception e161) { Console.WriteLine("161: " + (e161 is ArgumentException)); }
        try { Console.WriteLine("162: " + (unchecked(W(4000000000) * W(3)))); } catch (Exception e162) { Console.WriteLine("162: " + (e162 is ArgumentException)); }
        try { Console.WriteLine("163: " + (W(4000000000) / 3)); } catch (Exception e163) { Console.WriteLine("163: " + (e163 is ArgumentException)); }
        try { Console.WriteLine("164: " + (W(1) << 31)); } catch (Exception e164) { Console.WriteLine("164: " + (e164 is ArgumentException)); }
        try { Console.WriteLine("165: " + (W(4000000000) >> 1)); } catch (Exception e165) { Console.WriteLine("165: " + (e165 is ArgumentException)); }
        try { Console.WriteLine("166: " + (~W(0))); } catch (Exception e166) { Console.WriteLine("166: " + (e166 is ArgumentException)); }
        try { Console.WriteLine("167: " + (W(5) ^ W(4294967295))); } catch (Exception e167) { Console.WriteLine("167: " + (e167 is ArgumentException)); }
        try { Console.WriteLine("168: " + (W(7) > W(4000000000))); } catch (Exception e168) { Console.WriteLine("168: " + (e168 is ArgumentException)); }
        try { Console.WriteLine("169: " + (unchecked((int)W(4000000000)))); } catch (Exception e169) { Console.WriteLine("169: " + (e169 is ArgumentException)); }
        try { Console.WriteLine("170: " + ((double)W(4000000000))); } catch (Exception e170) { Console.WriteLine("170: " + (e170 is ArgumentException)); }
        try { Console.WriteLine("171: " + (unchecked(-(long)W(1)))); } catch (Exception e171) { Console.WriteLine("171: " + (e171 is ArgumentException)); }
        try { Console.WriteLine("172: " + (unchecked((char)U(65601)))); } catch (Exception e172) { Console.WriteLine("172: " + (e172 is ArgumentException)); }
        try { Console.WriteLine("173: " + (unchecked((long)W(4000000000) * 4))); } catch (Exception e173) { Console.WriteLine("173: " + (e173 is ArgumentException)); }
        try { Console.WriteLine("174: " + (B(200) + B(100))); } catch (Exception e174) { Console.WriteLine("174: " + (e174 is ArgumentException)); }
        try { Console.WriteLine("175: " + ((byte)(B(200) >> 1))); } catch (Exception e175) { Console.WriteLine("175: " + (e175 is ArgumentException)); }
        try { Console.WriteLine("176: " + (unchecked((byte)(B(200) + B(100))))); } catch (Exception e176) { Console.WriteLine("176: " + (e176 is ArgumentException)); }
        try { Console.WriteLine("177: " + (unchecked((byte)(B(200) << 1)))); } catch (Exception e177) { Console.WriteLine("177: " + (e177 is ArgumentException)); }
        try { Console.WriteLine("178: " + (~B(1))); } catch (Exception e178) { Console.WriteLine("178: " + (e178 is ArgumentException)); }
        try { Console.WriteLine("179: " + (B(255) == 255)); } catch (Exception e179) { Console.WriteLine("179: " + (e179 is ArgumentException)); }
        try { Console.WriteLine("180: " + (unchecked((ushort)(H(65535) + 1)))); } catch (Exception e180) { Console.WriteLine("180: " + (e180 is ArgumentException)); }
        try { Console.WriteLine("181: " + (I("inc"))); } catch (Exception e181) { Console.WriteLine("181: " + (e181 is ArgumentException)); }
        try { Console.WriteLine("182: " + (I("cmp"))); } catch (Exception e182) { Console.WriteLine("182: " + (e182 is ArgumentException)); }
        try { Console.WriteLine("183: " + (I("shl"))); } catch (Exception e183) { Console.WriteLine("183: " + (e183 is ArgumentException)); }
        try { Console.WriteLine("184: " + (L(18446744073709551615) / 10 + " " + L(18446744073709551615) % 10 + " " + (L(18446744073709551615) > 5) + " " + (L(18446744073709551615) >> 60))); } catch (Exception e184) { Console.WriteLine("184: " + (e184 is ArgumentException)); }
        try { Console.WriteLine("185: " + (L(18446744073709551615))); } catch (Exception e185) { Console.WriteLine("185: " + (e185 is ArgumentException)); }
        try { Console.WriteLine("186: " + ($"{L(18446744073709551615)} {L(255):X4} {L(18446744073709551615):D22}")); } catch (Exception e186) { Console.WriteLine("186: " + (e186 is ArgumentException)); }
        try { Console.WriteLine("187: " + (L(18446744073709551615).ToString() + ulong.MaxValue + uint.MaxValue + byte.MaxValue + ushort.MaxValue + sbyte.MinValue + short.MinValue + long.MinValue)); } catch (Exception e187) { Console.WriteLine("187: " + (e187 is ArgumentException)); }
        try { Console.WriteLine("188: " + (new StringBuilder().Append(L(18446744073709551615)).Append(W(7)).ToString())); } catch (Exception e188) { Console.WriteLine("188: " + (e188 is ArgumentException)); }
        try { Console.WriteLine("189: " + (Encoding.UTF8.GetBytes("é")[0] + 1)); } catch (Exception e189) { Console.WriteLine("189: " + (e189 is ArgumentException)); }
        try { Console.WriteLine("190: " + (Q("p"))); } catch (Exception e190) { Console.WriteLine("190: " + (e190 is ArgumentException)); }
        try { Console.WriteLine("191: " + (Q("b"))); } catch (Exception e191) { Console.WriteLine("191: " + (e191 is ArgumentException)); }
        try { Console.WriteLine("192: " + (Q("d"))); } catch (Exception e192) { Console.WriteLine("192: " + (e192 is ArgumentException)); }
        try { Console.WriteLine("193: " + (1.5.ToString("F2") + 3.ToString("D3") + 255.ToString("X") + 1234.5.ToString("N1"))); } catch (Exception e193) { Console.WriteLine("193: " + (e193 is ArgumentException)); }
        try { Console.WriteLine("194: " + (5 % 3.5 + 7 / 2.0)); } catch (Exception e194) { Console.WriteLine("194: " + (e194 is ArgumentException)); }
        try { Console.WriteLine("195: " + (H(65))); } catch (Exception e195) { Console.WriteLine("195: " + (e195 is ArgumentException)); }
        try { Console.WriteLine("196: " + (J(new List<string>{"x","y"}))); } catch (Exception e196) { Console.WriteLine("196: " + (e196 is ArgumentException)); }
        try { Console.WriteLine("197: " + (0.1234.ToString("P1").Replace(" ", ""))); } catch (Exception e197) { Console.WriteLine("197: " + (e197 is ArgumentException)); }
        try { Console.WriteLine("198: " + (12.5m.ToString("P0").Replace(" ", ""))); } catch (Exception e198) { Console.WriteLine("198: " + (e198 is ArgumentException)); }
        try { Console.WriteLine("199: " + ((-0.5).ToString("P").Replace(" ", ""))); } catch (Exception e199) { Console.WriteLine("199: " + (e199 is ArgumentException)); }
} }
