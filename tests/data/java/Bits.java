import java.util.*;

public class Bits {
    static final int[] CRC = new int[256];
    static { for (int i = 0; i < 256; i++) { int c = i; for (int k = 0; k < 8; k++) c = (c & 1) != 0 ? (c >>> 1) ^ 0xEDB88320 : c >>> 1; CRC[i] = c; } }
    static int crc(byte[] b) { int c = ~0; for (byte x : b) c = CRC[(c ^ x) & 0xFF] ^ (c >>> 8); return ~c; }
    static int murmur(byte[] d, int seed) { int h = seed, n = d.length / 4; for (int i = 0; i < n; i++) { int k = (d[i * 4] & 255) | (d[i * 4 + 1] & 255) << 8 | (d[i * 4 + 2] & 255) << 16 | (d[i * 4 + 3] & 255) << 24; k *= 0xcc9e2d51; k = Integer.rotateLeft(k, 15); k *= 0x1b873593; h ^= k; h = (h << 13) | (h >>> 19); h = h * 5 + 0xe6546b64; } int k = 0; switch (d.length & 3) { case 3: k ^= (d[n * 4 + 2] & 255) << 16; case 2: k ^= (d[n * 4 + 1] & 255) << 8; case 1: k ^= d[n * 4] & 255; k *= 0xcc9e2d51; k = Integer.rotateLeft(k, 15); k *= 0x1b873593; h ^= k; } h ^= d.length; h ^= h >>> 16; h *= 0x85ebca6b; h ^= h >>> 13; h *= 0xc2b2ae35; return h ^ h >>> 16; }
    static long xorshift(long x) { x ^= x << 13; x ^= x >>> 7; x ^= x << 17; return x; }
    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format("%02x", x)); return s.toString(); }
    static byte[] unhex(String s) { byte[] r = new byte[s.length() / 2]; for (int i = 0; i < r.length; i++) r[i] = (byte) ((Character.digit(s.charAt(2 * i), 16) << 4) + Character.digit(s.charAt(2 * i + 1), 16)); return r; }
    static int[] sha(int a, int b) { int w = a + (b >>> 3 ^ b << 29); w -= Integer.MIN_VALUE; return new int[]{w, w >> 31, w >>> 31, -w, ~w, w % 1000, w / 7}; }
    public static void main(String[] args) {
        byte[] m = "The quick brown fox".getBytes(java.nio.charset.StandardCharsets.UTF_8); System.out.println(Integer.toHexString(crc(m)) + " " + murmur(m, 17) + " " + murmur(new byte[]{-1, -2, -3}, -5));
        long x = 88172645463325252L; for (int i = 0; i < 5; i++) { x = xorshift(x); System.out.print(x + " "); } System.out.println(); System.out.println(hex(m) + " " + new String(unhex(hex(m))) + " " + hex(new byte[]{-128, 127, -1, 0})); System.out.println(Arrays.toString(sha(0x7fffffff, 0x12345678)));
        byte b = 127; b++; short s = (short) 0x8000; s--; char c = 0; c--; int i = 1 << 31; i--; long l = 1L << 63; l--; System.out.println(b + " " + s + " " + (int) c + " " + i + " " + l); b = (byte) (b >> 1); b >>>= 1; s = (short) (s << 4); c += 2; System.out.println(b + " " + s + " " + (int) c); i = 5; i <<= 35; i ^= -1; l = i; l *= l; l >>>= 3; i = (int) l; System.out.println(i + " " + l);
        System.out.println((5 & 6) + (5 | 6) + (5 ^ 6) + " " + (true ^ false) + (true & false | true) + " " + (1 << -1) + " " + (1L << -1) + " " + (-1 >>> 1) + " " + (-1L >>> 1) + " " + (byte) 0x80 + " " + (int) 'é' + " " + 07 + 0b101 + 1_000); float f = 16777216f; f++; double d = 0.1f; System.out.println(f + " " + d + " " + (float) 0.1 + " " + (long) 1e19f + " " + (int) -0.9 + " " + 7 / 2 * 2.0 + " " + 7 / 2.0f + " " + 'a' / 2 + " " + (char) ('a' / 2) + " " + 1e-4 + " " + 1e-3 + " " + 123456.789e3 + " " + 1.0e23 + " " + 2e-323); int div = 0; try { System.out.println(5 % div); } catch (ArithmeticException e) { System.out.println(e); } System.out.println(5.0 % 0 + " " + Long.MIN_VALUE / -1 + " " + Long.MIN_VALUE % -1 + " " + Integer.MIN_VALUE * -1);
        BitSet bs = new BitSet(); bs.set(3); bs.set(70); System.out.println(bs + " " + bs.cardinality());
    }
}
