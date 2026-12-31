"""Differential gate: clean Java Commons Codec suites translated to Python via ``umig universal``.

Checks all 334 cases across 13 suites — Hex (47), Base16 (27), Base64 (63), Base32 (48),
Soundex (15), URLCodec (13), MurmurHash3 (24), CRC32/CRC32C (8), PercentCodec (10),
QuotedPrintableCodec (10), Metaphone (13), DoubleMetaphone (26), and DigestUtils (30) — in
``validation/corpus/commons_codec/expected.json`` against:
1. the Java source compiled with ``javac`` and run on JDK 17,
2. the ``umig universal`` Python translation.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from compiler_pipeline.oracle_tools import _sibling_java
from universal_migrator.uir.pipeline import migrate_source

FIXTURE = ROOT / "validation/corpus/commons_codec/expected.json"
COVERED_SUITES = (
    "Hex", "Base16", "Base64", "Base32", "Soundex", "URLCodec", "MurmurHash3", "CRC",
    "PercentCodec", "QuotedPrintableCodec", "Metaphone", "DoubleMetaphone", "DigestUtils",
)

CODEC_JAVA = r'''public class CodecCore {
    static int hexVal(int c) {
        if (c >= 48 && c <= 57) return c - 48;
        if (c >= 65 && c <= 70) return c - 55;
        if (c >= 97 && c <= 102) return c - 87;
        return -1;
    }

    static String hexDigit(int v, int upper) {
        String s = upper != 0 ? "0123456789ABCDEF" : "0123456789abcdef";
        return s.substring(v, v + 1);
    }

    static String esc(String s) {
        String out = "";
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 13) out = out + "<CR>";
            else if (c == 10) out = out + "<LF>";
            else out = out + s.substring(i, i + 1);
        }
        return out;
    }

    static String hexEncode(String inHex, int upper) {
        String out = "";
        int n = inHex.length();
        for (int i = 0; i < n; i += 2) {
            int b = hexVal(inHex.charAt(i)) * 16 + hexVal(inHex.charAt(i + 1));
            out = out + hexDigit((b >> 4) & 15, upper) + hexDigit(b & 15, upper);
        }
        return out;
    }

    static String hexDecode(String s) {
        int n = s.length();
        if ((n & 1) != 0) return "ERR";
        String out = "";
        for (int i = 0; i < n; i += 2) {
            int hi = hexVal(s.charAt(i));
            int lo = hexVal(s.charAt(i + 1));
            if (hi < 0 || lo < 0) return "ERR";
            out = out + hexDigit(hi, 0) + hexDigit(lo, 0);
        }
        return out;
    }

    static String encodeBase16(String inHex, int upper) {
        return hexEncode(inHex, upper);
    }

    static String decodeBase16(String s) {
        return hexDecode(s);
    }

    static String encodeBase64(String inHex, int urlSafe, int chunked) {
        String alpha = urlSafe != 0
            ? "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            : "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        int n = inHex.length() / 2;
        if (n == 0) return "";
        String out = "";
        int line = 0;
        for (int i = 0; i < n; i += 3) {
            int b0 = hexVal(inHex.charAt(i * 2)) * 16 + hexVal(inHex.charAt(i * 2 + 1));
            int b1 = (i + 1 < n) ? (hexVal(inHex.charAt((i + 1) * 2)) * 16 + hexVal(inHex.charAt((i + 1) * 2 + 1))) : 0;
            int b2 = (i + 2 < n) ? (hexVal(inHex.charAt((i + 2) * 2)) * 16 + hexVal(inHex.charAt((i + 2) * 2 + 1))) : 0;
            int v = (b0 << 16) | (b1 << 8) | b2;
            out = out + alpha.substring((v >> 18) & 63, ((v >> 18) & 63) + 1);
            out = out + alpha.substring((v >> 12) & 63, ((v >> 12) & 63) + 1);
            if (i + 1 < n) {
                out = out + alpha.substring((v >> 6) & 63, ((v >> 6) & 63) + 1);
            } else if (urlSafe == 0) {
                out = out + "=";
            }
            if (i + 2 < n) {
                out = out + alpha.substring(v & 63, (v & 63) + 1);
            } else if (urlSafe == 0) {
                out = out + "=";
            }
            line += 4;
            if (chunked != 0 && line >= 76) {
                out = out + "\r\n";
                line = 0;
            }
        }
        if (chunked != 0 && line > 0) {
            out = out + "\r\n";
        }
        return out;
    }

    static int b64Val(int c) {
        if (c >= 65 && c <= 90) return c - 65;
        if (c >= 97 && c <= 122) return c - 71;
        if (c >= 48 && c <= 57) return c + 4;
        if (c == 43 || c == 45) return 62;
        if (c == 47 || c == 95) return 63;
        return -1;
    }

    static String decodeBase64(String s) {
        String out = "";
        int acc = 0;
        int bits = 0;
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 61) break;
            int v = b64Val(c);
            if (v < 0) continue;
            acc = (acc << 6) | v;
            bits += 6;
            if (bits >= 8) {
                bits -= 8;
                int b = (acc >> bits) & 255;
                out = out + hexDigit((b >> 4) & 15, 0) + hexDigit(b & 15, 0);
            }
        }
        return out;
    }

    static int isBase64(String s) {
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 61 || c == 32 || c == 9 || c == 10 || c == 13) continue;
            if (b64Val(c) < 0) return 0;
        }
        return 1;
    }

    static String encodeBase32(String inHex, int useHex) {
        String alpha = useHex != 0 ? "0123456789ABCDEFGHIJKLMNOPQRSTUV" : "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
        int n = inHex.length() / 2;
        if (n == 0) return "";
        String out = "";
        int acc = 0;
        int bits = 0;
        for (int i = 0; i < n; i++) {
            int b = hexVal(inHex.charAt(i * 2)) * 16 + hexVal(inHex.charAt(i * 2 + 1));
            acc = (acc << 8) | b;
            bits += 8;
            while (bits >= 5) {
                bits -= 5;
                int idx = (acc >> bits) & 31;
                out = out + alpha.substring(idx, idx + 1);
            }
        }
        if (bits > 0) {
            int idx = (acc << (5 - bits)) & 31;
            out = out + alpha.substring(idx, idx + 1);
        }
        while ((out.length() % 8) != 0) {
            out = out + "=";
        }
        return out;
    }

    static int b32Val(int c, int useHex) {
        if (useHex != 0) {
            if (c >= 48 && c <= 57) return c - 48;
            if (c >= 65 && c <= 86) return c - 55;
            if (c >= 97 && c <= 118) return c - 87;
            return -1;
        }
        if (c >= 65 && c <= 90) return c - 65;
        if (c >= 97 && c <= 122) return c - 97;
        if (c >= 50 && c <= 55) return c - 24;
        return -1;
    }

    static String decodeBase32(String s, int useHex) {
        String out = "";
        int acc = 0;
        int bits = 0;
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 61) break;
            int v = b32Val(c, useHex);
            if (v < 0) continue;
            acc = (acc << 5) | v;
            bits += 5;
            if (bits >= 8) {
                bits -= 8;
                int b = (acc >> bits) & 255;
                out = out + hexDigit((b >> 4) & 15, 0) + hexDigit(b & 15, 0);
            }
        }
        return out;
    }

    static int soundexCode(int c) {
        if (c >= 97 && c <= 122) c -= 32;
        if (c == 66 || c == 70 || c == 80 || c == 86) return 49;
        if (c == 67 || c == 71 || c == 74 || c == 75 || c == 81 || c == 83 || c == 88 || c == 90) return 50;
        if (c == 68 || c == 84) return 51;
        if (c == 76) return 52;
        if (c == 77 || c == 78) return 53;
        if (c == 82) return 54;
        if (c == 72 || c == 87) return -1;
        return 48;
    }

    static String soundex(String s) {
        int n = s.length();
        int first = -1;
        int start = 0;
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if ((c >= 65 && c <= 90) || (c >= 97 && c <= 122)) {
                first = (c >= 97) ? (c - 32) : c;
                start = i;
                break;
            }
        }
        if (first < 0) return "";
        String alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
        String out = alpha.substring(first - 65, first - 64);
        int lastCode = soundexCode(first);
        int count = 1;
        for (int i = start + 1; i < n && count < 4; i++) {
            int c = s.charAt(i);
            if (!((c >= 65 && c <= 90) || (c >= 97 && c <= 122))) continue;
            int code = soundexCode(c);
            if (code == -1) continue;
            if (code != 48 && code != lastCode) {
                if (code == 49) out = out + "1";
                else if (code == 50) out = out + "2";
                else if (code == 51) out = out + "3";
                else if (code == 52) out = out + "4";
                else if (code == 53) out = out + "5";
                else if (code == 54) out = out + "6";
                count += 1;
            }
            lastCode = code;
        }
        while (count < 4) {
            out = out + "0";
            count += 1;
        }
        return out;
    }

    static int soundexDiff(String a, String b) {
        String sa = soundex(a);
        String sb = soundex(b);
        if (sa.length() == 0 || sb.length() == 0) return 0;
        int matches = 0;
        for (int i = 0; i < 4; i++) {
            if (sa.charAt(i) == sb.charAt(i)) matches += 1;
        }
        return matches;
    }

    static int isUrlSafe(int c) {
        if (c >= 97 && c <= 122) return 1;
        if (c >= 65 && c <= 90) return 1;
        if (c >= 48 && c <= 57) return 1;
        if (c == 45 || c == 95 || c == 46 || c == 42) return 1;
        return 0;
    }

    static String urlEncode(String s) {
        String out = "";
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 32) {
                out = out + "+";
            } else if (isUrlSafe(c) != 0) {
                out = out + s.substring(i, i + 1);
            } else if (c < 128) {
                out = out + "%" + hexDigit((c >> 4) & 15, 1) + hexDigit(c & 15, 1);
            } else if (c < 2048) {
                int b1 = 192 | (c >> 6);
                int b2 = 128 | (c & 63);
                out = out + "%" + hexDigit((b1 >> 4) & 15, 1) + hexDigit(b1 & 15, 1);
                out = out + "%" + hexDigit((b2 >> 4) & 15, 1) + hexDigit(b2 & 15, 1);
            } else {
                int b1 = 224 | (c >> 12);
                int b2 = 128 | ((c >> 6) & 63);
                int b3 = 128 | (c & 63);
                out = out + "%" + hexDigit((b1 >> 4) & 15, 1) + hexDigit(b1 & 15, 1);
                out = out + "%" + hexDigit((b2 >> 4) & 15, 1) + hexDigit(b2 & 15, 1);
                out = out + "%" + hexDigit((b3 >> 4) & 15, 1) + hexDigit(b3 & 15, 1);
            }
        }
        return out;
    }

    static String urlDecode(String s) {
        String out = "";
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 43) {
                out = out + " ";
            } else if (c == 37) {
                if (i + 2 >= n) return "ERR";
                int hi = hexVal(s.charAt(i + 1));
                int lo = hexVal(s.charAt(i + 2));
                if (hi < 0 || lo < 0) return "ERR";
                int b = (hi << 4) | lo;
                if (b < 128) {
                    out = out + String.valueOf((char) b);
                } else if ((b & 224) == 192 && i + 5 < n && s.charAt(i + 3) == 37) {
                    int h2 = hexVal(s.charAt(i + 4));
                    int l2 = hexVal(s.charAt(i + 5));
                    if (h2 < 0 || l2 < 0) return "ERR";
                    int b2 = (h2 << 4) | l2;
                    if ((b2 & 192) != 128) return "ERR";
                    out = out + String.valueOf((char) (((b & 31) << 6) | (b2 & 63)));
                    i += 3;
                } else if ((b & 240) == 224 && i + 8 < n && s.charAt(i + 3) == 37 && s.charAt(i + 6) == 37) {
                    int h2 = hexVal(s.charAt(i + 4));
                    int l2 = hexVal(s.charAt(i + 5));
                    int h3 = hexVal(s.charAt(i + 7));
                    int l3 = hexVal(s.charAt(i + 8));
                    if (h2 < 0 || l2 < 0 || h3 < 0 || l3 < 0) return "ERR";
                    int b2 = (h2 << 4) | l2;
                    int b3 = (h3 << 4) | l3;
                    if ((b2 & 192) != 128 || (b3 & 192) != 128) return "ERR";
                    out = out + String.valueOf((char) (((b & 15) << 12) | ((b2 & 63) << 6) | (b3 & 63)));
                    i += 6;
                } else {
                    return "ERR";
                }
                i += 2;
            } else {
                out = out + s.substring(i, i + 1);
            }
        }
        return out;
    }

    static int crcCalc(String inHex, int poly) {
        int crc = -1;
        int n = inHex.length() / 2;
        for (int i = 0; i < n; i++) {
            int b = hexVal(inHex.charAt(i * 2)) * 16 + hexVal(inHex.charAt(i * 2 + 1));
            crc = crc ^ b;
            for (int j = 0; j < 8; j++) {
                if ((crc & 1) != 0) {
                    crc = (crc >>> 1) ^ poly;
                } else {
                    crc = crc >>> 1;
                }
            }
        }
        return ~crc;
    }

    static int rotl32(int x, int r) {
        return (x << r) | (x >>> (32 - r));
    }

    static int murmur32(String inHex, int seed) {
        int n = inHex.length() / 2;
        int h1 = seed;
        int c1 = 0xcc9e2d51;
        int c2 = 0x1b873593;
        int blocks = n / 4;
        for (int i = 0; i < blocks; i++) {
            int idx = i * 8;
            int b0 = hexVal(inHex.charAt(idx)) * 16 + hexVal(inHex.charAt(idx + 1));
            int b1 = hexVal(inHex.charAt(idx + 2)) * 16 + hexVal(inHex.charAt(idx + 3));
            int b2 = hexVal(inHex.charAt(idx + 4)) * 16 + hexVal(inHex.charAt(idx + 5));
            int b3 = hexVal(inHex.charAt(idx + 6)) * 16 + hexVal(inHex.charAt(idx + 7));
            int k1 = b0 | (b1 << 8) | (b2 << 16) | (b3 << 24);
            k1 = k1 * c1;
            k1 = rotl32(k1, 15);
            k1 = k1 * c2;
            h1 = h1 ^ k1;
            h1 = rotl32(h1, 13);
            h1 = h1 * 5 + 0xe6546b64;
        }
        int tail = blocks * 4;
        int k1 = 0;
        int rem = n - tail;
        if (rem >= 3) {
            int b = hexVal(inHex.charAt((tail + 2) * 2)) * 16 + hexVal(inHex.charAt((tail + 2) * 2 + 1));
            k1 = k1 ^ (b << 16);
        }
        if (rem >= 2) {
            int b = hexVal(inHex.charAt((tail + 1) * 2)) * 16 + hexVal(inHex.charAt((tail + 1) * 2 + 1));
            k1 = k1 ^ (b << 8);
        }
        if (rem >= 1) {
            int b = hexVal(inHex.charAt(tail * 2)) * 16 + hexVal(inHex.charAt(tail * 2 + 1));
            k1 = k1 ^ b;
            k1 = k1 * c1;
            k1 = rotl32(k1, 15);
            k1 = k1 * c2;
            h1 = h1 ^ k1;
        }
        h1 = h1 ^ n;
        h1 = h1 ^ (h1 >>> 16);
        h1 = h1 * 0x85ebca6b;
        h1 = h1 ^ (h1 >>> 13);
        h1 = h1 * 0xc2b2ae35;
        h1 = h1 ^ (h1 >>> 16);
        return h1;
    }

    static long rotl64(long x, int r) {
        return (x << r) | (x >>> (64 - r));
    }

    static long fmix64(long k) {
        k = k ^ (k >>> 33);
        k = k * 0xff51afd7ed558ccdL;
        k = k ^ (k >>> 33);
        k = k * 0xc4ceb9fe1a85ec53L;
        k = k ^ (k >>> 33);
        return k;
    }

    static long byteAt(String inHex, int idx) {
        return (long) (hexVal(inHex.charAt(idx * 2)) * 16 + hexVal(inHex.charAt(idx * 2 + 1)));
    }

    static String murmur128(String inHex, int seed) {
        int n = inHex.length() / 2;
        long h1 = seed & 0xffffffffL;
        long h2 = seed & 0xffffffffL;
        long c1 = 0x87c37b91114253d5L;
        long c2 = 0x4cf5ad432745937fL;
        int blocks = n / 16;
        for (int i = 0; i < blocks; i++) {
            int off = i * 16;
            long k1 = 0L;
            long k2 = 0L;
            for (int j = 0; j < 8; j++) {
                k1 = k1 | (byteAt(inHex, off + j) << (j * 8));
                k2 = k2 | (byteAt(inHex, off + 8 + j) << (j * 8));
            }
            k1 = k1 * c1;
            k1 = rotl64(k1, 31);
            k1 = k1 * c2;
            h1 = h1 ^ k1;
            h1 = rotl64(h1, 27);
            h1 = h1 + h2;
            h1 = h1 * 5L + 0x52dce729L;

            k2 = k2 * c2;
            k2 = rotl64(k2, 33);
            k2 = k2 * c1;
            h2 = h2 ^ k2;
            h2 = rotl64(h2, 31);
            h2 = h2 + h1;
            h2 = h2 * 5L + 0x38495ab5L;
        }
        int tail = blocks * 16;
        int rem = n - tail;
        long k1 = 0L;
        long k2 = 0L;
        for (int j = rem - 1; j >= 0; j--) {
            if (j >= 8) {
                k2 = k2 ^ (byteAt(inHex, tail + j) << ((j - 8) * 8));
            } else {
                k1 = k1 ^ (byteAt(inHex, tail + j) << (j * 8));
            }
        }
        if (rem > 8) {
            k2 = k2 * c2;
            k2 = rotl64(k2, 33);
            k2 = k2 * c1;
            h2 = h2 ^ k2;
        }
        if (rem > 0) {
            k1 = k1 * c1;
            k1 = rotl64(k1, 31);
            k1 = k1 * c2;
            h1 = h1 ^ k1;
        }
        h1 = h1 ^ n;
        h2 = h2 ^ n;
        h1 = h1 + h2;
        h2 = h2 + h1;
        h1 = fmix64(h1);
        h2 = fmix64(h2);
        h1 = h1 + h2;
        h2 = h2 + h1;
        return String.valueOf(h1) + "," + String.valueOf(h2);
    }

    static int[] hexToBytes(String inHex) {
        int n = inHex.length() / 2;
        int[] out = new int[n];
        for (int i = 0; i < n; i++) {
            out[i] = hexVal(inHex.charAt(i * 2)) * 16 + hexVal(inHex.charAt(i * 2 + 1));
        }
        return out;
    }

    static String byteToHex(int b, int upper) {
        return hexDigit((b >> 4) & 15, upper) + hexDigit(b & 15, upper);
    }

    static String word32BE(int w) {
        String out = "";
        for (int i = 3; i >= 0; i--) {
            out = out + byteToHex((w >>> (i * 8)) & 255, 0);
        }
        return out;
    }

    static String word32LE(int w) {
        String out = "";
        for (int i = 0; i < 4; i++) {
            out = out + byteToHex((w >>> (i * 8)) & 255, 0);
        }
        return out;
    }

    static String word64BE(long w) {
        String out = "";
        for (int i = 7; i >= 0; i--) {
            out = out + byteToHex((int) ((w >>> (i * 8)) & 255L), 0);
        }
        return out;
    }

    static String word64LE(long w) {
        String out = "";
        for (int i = 0; i < 8; i++) {
            out = out + byteToHex((int) ((w >>> (i * 8)) & 255L), 0);
        }
        return out;
    }

    static int rotr32(int x, int r) {
        return (x >>> r) | (x << (32 - r));
    }

    static long rotr64(long x, int r) {
        return (x >>> r) | (x << (64 - r));
    }

    static long rotl64Safe(long x, int r) {
        if (r == 0) return x;
        return (x << r) | (x >>> (64 - r));
    }

    static int hexAscii(int d) {
        return d < 10 ? (48 + d) : (55 + d);
    }

    static String percentEncodeHex(String inHex) {
        int[] bs = hexToBytes(inHex);
        int n = bs.length;
        String out = "";
        for (int i = 0; i < n; i++) {
            int b = bs[i];
            if (b >= 128 || b == 37) {
                out = out + "25" + byteToHex(hexAscii((b >> 4) & 15), 0) + byteToHex(hexAscii(b & 15), 0);
            } else {
                out = out + byteToHex(b, 0);
            }
        }
        return out;
    }

    static String percentDecodeHex(String inHex) {
        int[] bs = hexToBytes(inHex);
        int n = bs.length;
        String out = "";
        for (int i = 0; i < n; i++) {
            int b = bs[i];
            if (b == 37) {
                if (i + 2 >= n) return "ERR";
                int hi = hexVal(bs[i + 1]);
                int lo = hexVal(bs[i + 2]);
                if (hi < 0 || lo < 0) return "ERR";
                out = out + byteToHex((hi << 4) | lo, 0);
                i += 2;
            } else {
                out = out + byteToHex(b, 0);
            }
        }
        return out;
    }

    static String qpEncode(String s) {
        int n = s.length();
        int[] bs = new int[n * 4];
        int m = 0;
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c < 128) {
                bs[m++] = c;
            } else if (c < 2048) {
                bs[m++] = 192 | (c >> 6);
                bs[m++] = 128 | (c & 63);
            } else if (c >= 0xd800 && c <= 0xdbff && i + 1 < n) {
                int lo = s.charAt(i + 1);
                if (lo >= 0xdc00 && lo <= 0xdfff) {
                    int cp = 0x10000 + (((c - 0xd800) << 10) | (lo - 0xdc00));
                    bs[m++] = 240 | (cp >> 18);
                    bs[m++] = 128 | ((cp >> 12) & 63);
                    bs[m++] = 128 | ((cp >> 6) & 63);
                    bs[m++] = 128 | (cp & 63);
                    i += 1;
                } else {
                    bs[m++] = 224 | (c >> 12);
                    bs[m++] = 128 | ((c >> 6) & 63);
                    bs[m++] = 128 | (c & 63);
                }
            } else {
                bs[m++] = 224 | (c >> 12);
                bs[m++] = 128 | ((c >> 6) & 63);
                bs[m++] = 128 | (c & 63);
            }
        }
        String out = "";
        for (int i = 0; i < m; i++) {
            int b = bs[i];
            if (b == 9 || b == 32 || (b >= 33 && b <= 126 && b != 61)) {
                out = out + String.valueOf((char) b);
            } else {
                out = out + "=" + byteToHex(b, 1);
            }
        }
        return out;
    }

    static String qpDecode(String s) {
        int n = s.length();
        int[] bs = new int[n];
        int m = 0;
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c == 61) {
                if (i + 2 < n && s.charAt(i + 1) == 13 && s.charAt(i + 2) == 10) {
                    i += 2;
                } else {
                    if (i + 2 >= n) return "ERR";
                    int hi = hexVal(s.charAt(i + 1));
                    int lo = hexVal(s.charAt(i + 2));
                    if (hi < 0 || lo < 0) return "ERR";
                    bs[m++] = (hi << 4) | lo;
                    i += 2;
                }
            } else {
                bs[m++] = c;
            }
        }
        String out = "";
        for (int i = 0; i < m; i++) {
            int b = bs[i];
            if (b < 128) {
                out = out + String.valueOf((char) b);
            } else if ((b & 224) == 192 && i + 1 < m) {
                int b2 = bs[i + 1];
                if ((b2 & 192) != 128) return "ERR";
                out = out + String.valueOf((char) (((b & 31) << 6) | (b2 & 63)));
                i += 1;
            } else if ((b & 240) == 224 && i + 2 < m) {
                int b2 = bs[i + 1];
                int b3 = bs[i + 2];
                if ((b2 & 192) != 128 || (b3 & 192) != 128) return "ERR";
                out = out + String.valueOf((char) (((b & 15) << 12) | ((b2 & 63) << 6) | (b3 & 63)));
                i += 2;
            } else {
                return "ERR";
            }
        }
        return out;
    }

    static int isUpperVowel(int c) {
        if (c == 'A' || c == 'E' || c == 'I' || c == 'O' || c == 'U') return 1;
        return 0;
    }

    static int isFrontv(int c) {
        if (c == 'E' || c == 'I' || c == 'Y') return 1;
        return 0;
    }

    static int isVarson(int c) {
        if (c == 'A' || c == 'E' || c == 'I' || c == 'O' || c == 'U' || c == 'S' || c == 'Z') return 1;
        return 0;
    }

    static int isPrev(String s, int i, int c) {
        return (i > 0 && s.charAt(i - 1) == c) ? 1 : 0;
    }

    static int isNext(String s, int i, int c) {
        return (i + 1 < s.length() && s.charAt(i + 1) == c) ? 1 : 0;
    }

    static int regionMatch(String s, int start, String pat) {
        int len = pat.length();
        if (start < 0 || start + len > s.length()) return 0;
        if (s.substring(start, start + len).equals(pat)) return 1;
        return 0;
    }

    static String toUpperAscii(String s) {
        String alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
        String out = "";
        int n = s.length();
        for (int i = 0; i < n; i++) {
            int c = s.charAt(i);
            if (c >= 97 && c <= 122) {
                out = out + alpha.substring(c - 97, c - 96);
            } else if (c >= 65 && c <= 90) {
                out = out + alpha.substring(c - 65, c - 64);
            }
        }
        return out;
    }

    static String metaphone(String txt) {
        int maxCodeLen = 4;
        String local = toUpperAscii(txt);
        int wlen = local.length();
        if (wlen == 0) return "";
        if (wlen == 1) return local;
        String inwd = local;
        int c0 = local.charAt(0);
        int c1 = local.charAt(1);
        if (c0 == 'K' || c0 == 'G' || c0 == 'P') {
            if (c1 == 'N') inwd = local.substring(1, wlen);
        } else if (c0 == 'A') {
            if (c1 == 'E') inwd = local.substring(1, wlen);
        } else if (c0 == 'W') {
            if (c1 == 'R') inwd = local.substring(1, wlen);
            else if (c1 == 'H') inwd = "W" + local.substring(2, wlen);
        } else if (c0 == 'X') {
            inwd = "S" + local.substring(1, wlen);
        }
        int wdsz = inwd.length();
        int n = 0;
        String code = "";
        while (code.length() < maxCodeLen && n < wdsz) {
            int symb = inwd.charAt(n);
            if (symb != 'C' && isPrev(inwd, n, symb) != 0) {
                n += 1;
            } else {
                if (symb == 'A' || symb == 'E' || symb == 'I' || symb == 'O' || symb == 'U') {
                    if (n == 0) code = code + String.valueOf((char) symb);
                } else if (symb == 'B') {
                    if (!(isPrev(inwd, n, 'M') != 0 && n == wdsz - 1)) {
                        code = code + "B";
                    }
                } else if (symb == 'C') {
                    if (!(isPrev(inwd, n, 'S') != 0 && n + 1 < wdsz && isFrontv(inwd.charAt(n + 1)) != 0)) {
                        if (regionMatch(inwd, n, "CIA") != 0) {
                            code = code + "X";
                        } else if (n + 1 < wdsz && isFrontv(inwd.charAt(n + 1)) != 0) {
                            code = code + "S";
                        } else if (isPrev(inwd, n, 'S') != 0 && isNext(inwd, n, 'H') != 0) {
                            code = code + "K";
                        } else if (isNext(inwd, n, 'H') != 0) {
                            if (n == 0 && wdsz >= 3 && isUpperVowel(inwd.charAt(2)) != 0) {
                                code = code + "K";
                            } else {
                                code = code + "X";
                            }
                        } else {
                            code = code + "K";
                        }
                    }
                } else if (symb == 'D') {
                    if (n + 2 < wdsz && isNext(inwd, n, 'G') != 0 && isFrontv(inwd.charAt(n + 2)) != 0) {
                        code = code + "J";
                        n += 2;
                    } else {
                        code = code + "T";
                    }
                } else if (symb == 'G') {
                    if (!(n + 1 == wdsz - 1 && isNext(inwd, n, 'H') != 0)) {
                        if (!(n + 1 < wdsz - 1 && isNext(inwd, n, 'H') != 0 && isUpperVowel(inwd.charAt(n + 2)) == 0)) {
                            if (!(n > 0 && (regionMatch(inwd, n, "GN") != 0 || regionMatch(inwd, n, "GNED") != 0))) {
                                int hard = isPrev(inwd, n, 'G');
                                if (n + 1 < wdsz && isFrontv(inwd.charAt(n + 1)) != 0 && hard == 0) {
                                    code = code + "J";
                                } else {
                                    code = code + "K";
                                }
                            }
                        }
                    }
                } else if (symb == 'H') {
                    if (n != wdsz - 1) {
                        if (!(n > 0 && isVarson(inwd.charAt(n - 1)) != 0)) {
                            if (n + 1 < wdsz && isUpperVowel(inwd.charAt(n + 1)) != 0) {
                                code = code + "H";
                            }
                        }
                    }
                } else if (symb == 'F' || symb == 'J' || symb == 'L' || symb == 'M' || symb == 'N' || symb == 'R') {
                    code = code + String.valueOf((char) symb);
                } else if (symb == 'K') {
                    if (n > 0) {
                        if (isPrev(inwd, n, 'C') == 0) code = code + "K";
                    } else {
                        code = code + "K";
                    }
                } else if (symb == 'P') {
                    if (isNext(inwd, n, 'H') != 0) {
                        code = code + "F";
                    } else {
                        code = code + "P";
                    }
                } else if (symb == 'Q') {
                    code = code + "K";
                } else if (symb == 'S') {
                    if (regionMatch(inwd, n, "SH") != 0 || regionMatch(inwd, n, "SIO") != 0 || regionMatch(inwd, n, "SIA") != 0) {
                        code = code + "X";
                    } else {
                        code = code + "S";
                    }
                } else if (symb == 'T') {
                    if (regionMatch(inwd, n, "TIA") != 0 || regionMatch(inwd, n, "TIO") != 0) {
                        code = code + "X";
                    } else if (regionMatch(inwd, n, "TCH") == 0) {
                        if (regionMatch(inwd, n, "TH") != 0) {
                            code = code + "0";
                        } else {
                            code = code + "T";
                        }
                    }
                } else if (symb == 'V') {
                    code = code + "F";
                } else if (symb == 'W' || symb == 'Y') {
                    if (n != wdsz - 1 && n + 1 < wdsz && isUpperVowel(inwd.charAt(n + 1)) != 0) {
                        code = code + String.valueOf((char) symb);
                    }
                } else if (symb == 'X') {
                    code = code + "KS";
                } else if (symb == 'Z') {
                    code = code + "S";
                }
                n += 1;
            }
            if (code.length() > maxCodeLen) {
                code = code.substring(0, maxCodeLen);
            }
        }
        return code;
    }

    static int dmContains(String v, int start, int len, String p1, String p2) {
        if (start < 0 || start + len > v.length()) return 0;
        String sub = v.substring(start, start + len);
        if (sub.equals(p1)) return 1;
        if (p2.length() > 0 && sub.equals(p2)) return 1;
        return 0;
    }

    static int dmContains3(String v, int start, int len, String p1, String p2, String p3) {
        if (start < 0 || start + len > v.length()) return 0;
        String sub = v.substring(start, start + len);
        if (sub.equals(p1) || sub.equals(p2) || sub.equals(p3)) return 1;
        return 0;
    }

    static int dmContains4(String v, int start, int len, String p1, String p2, String p3, String p4) {
        if (start < 0 || start + len > v.length()) return 0;
        String sub = v.substring(start, start + len);
        if (sub.equals(p1) || sub.equals(p2) || sub.equals(p3) || sub.equals(p4)) return 1;
        return 0;
    }

    static int dmIsVowel(int c) {
        if (c == 'A' || c == 'E' || c == 'I' || c == 'O' || c == 'U' || c == 'Y') return 1;
        return 0;
    }

    static int dmCharAt(String s, int i) {
        if (i < 0 || i >= s.length()) return 0;
        return s.charAt(i);
    }

    static int dmIsSlavoGermanic(String v) {
        if (v.indexOf("W") >= 0 || v.indexOf("K") >= 0 || v.indexOf("CZ") >= 0 || v.indexOf("WITZ") >= 0) return 1;
        return 0;
    }

    static String dmAppend(String s, String add, int maxLen) {
        int rem = maxLen - s.length();
        if (rem <= 0) return s;
        if (add.length() <= rem) return s + add;
        return s + add.substring(0, rem);
    }

    static String doubleMetaphone(String value, int alternate) {
        int maxCodeLen = 4;
        String trimmed = value.trim();
        if (trimmed.length() == 0) return "NULL";
        String upper = toUpperAscii(trimmed);
        if (upper.length() == 0) return "";
        int slavo = dmIsSlavoGermanic(upper);
        int idx = 0;
        if (dmContains4(upper, 0, 2, "GN", "KN", "PN", "WR") != 0 || dmContains(upper, 0, 2, "PS", "") != 0) {
            idx += 1;
        }
        String pri = "";
        String alt = "";
        if (dmCharAt(upper, 0) == 'X') {
            pri = dmAppend(pri, "S", maxCodeLen);
            alt = dmAppend(alt, "S", maxCodeLen);
            idx += 1;
        }
        while ((pri.length() < maxCodeLen || alt.length() < maxCodeLen) && idx <= upper.length() - 1) {
            int ch = dmCharAt(upper, idx);
            if (ch == 'A' || ch == 'E' || ch == 'I' || ch == 'O' || ch == 'U' || ch == 'Y') {
                if (idx == 0) {
                    pri = dmAppend(pri, "A", maxCodeLen);
                    alt = dmAppend(alt, "A", maxCodeLen);
                }
                idx += 1;
            } else if (ch == 'B') {
                pri = dmAppend(pri, "P", maxCodeLen);
                alt = dmAppend(alt, "P", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'B') ? 2 : 1;
            } else if (ch == 'C') {
                if (idx > 1 && dmIsVowel(dmCharAt(upper, idx - 2)) == 0
                    && dmContains(upper, idx - 1, 3, "ACH", "") != 0
                    && dmCharAt(upper, idx + 2) != 'I'
                    && (dmCharAt(upper, idx + 2) != 'E' || dmContains(upper, idx - 2, 6, "BACHER", "MACHER") != 0)) {
                    pri = dmAppend(pri, "K", maxCodeLen);
                    alt = dmAppend(alt, "K", maxCodeLen);
                    idx += 2;
                } else if (idx == 0 && dmContains(upper, idx, 6, "CAESAR", "") != 0) {
                    pri = dmAppend(pri, "S", maxCodeLen);
                    alt = dmAppend(alt, "S", maxCodeLen);
                    idx += 2;
                } else if (dmContains(upper, idx, 4, "CHIA", "") != 0) {
                    pri = dmAppend(pri, "K", maxCodeLen);
                    alt = dmAppend(alt, "K", maxCodeLen);
                    idx += 2;
                } else if (dmContains(upper, idx, 2, "CH", "") != 0) {
                    if (idx > 0 && dmContains(upper, idx, 4, "CHAE", "") != 0) {
                        pri = dmAppend(pri, "K", maxCodeLen);
                        alt = dmAppend(alt, "X", maxCodeLen);
                    } else if (idx == 0 && (dmContains(upper, idx + 1, 5, "HARAC", "HARIS") != 0
                        || dmContains4(upper, idx + 1, 3, "HOR", "HYM", "HIA", "HEM") != 0)
                        && dmContains(upper, 0, 5, "CHORE", "") == 0) {
                        pri = dmAppend(pri, "K", maxCodeLen);
                        alt = dmAppend(alt, "K", maxCodeLen);
                    } else if ((dmContains(upper, 0, 4, "VAN ", "VON ") != 0 || dmContains(upper, 0, 3, "SCH", "") != 0)
                        || dmContains3(upper, idx - 2, 6, "ORCHES", "ARCHIT", "ORCHID") != 0
                        || dmContains(upper, idx + 2, 1, "T", "S") != 0
                        || ((dmContains4(upper, idx - 1, 1, "A", "O", "U", "E") != 0 || idx == 0)
                        && (dmContains4(upper, idx + 2, 1, "L", "R", "N", "M") != 0
                            || dmContains4(upper, idx + 2, 1, "B", "H", "F", "V") != 0
                            || dmCharAt(upper, idx + 2) == 'W'
                            || idx + 1 == upper.length() - 1))) {
                        pri = dmAppend(pri, "K", maxCodeLen);
                        alt = dmAppend(alt, "K", maxCodeLen);
                    } else if (idx > 0) {
                        if (dmContains(upper, 0, 2, "MC", "") != 0) {
                            pri = dmAppend(pri, "K", maxCodeLen);
                            alt = dmAppend(alt, "K", maxCodeLen);
                        } else {
                            pri = dmAppend(pri, "X", maxCodeLen);
                            alt = dmAppend(alt, "K", maxCodeLen);
                        }
                    } else {
                        pri = dmAppend(pri, "X", maxCodeLen);
                        alt = dmAppend(alt, "X", maxCodeLen);
                    }
                    idx += 2;
                } else if (dmContains(upper, idx, 2, "CZ", "") != 0 && dmContains(upper, idx - 2, 4, "WICZ", "") == 0) {
                    pri = dmAppend(pri, "S", maxCodeLen);
                    alt = dmAppend(alt, "X", maxCodeLen);
                    idx += 2;
                } else if (dmContains(upper, idx + 1, 3, "CIA", "") != 0) {
                    pri = dmAppend(pri, "X", maxCodeLen);
                    alt = dmAppend(alt, "X", maxCodeLen);
                    idx += 3;
                } else if (dmContains(upper, idx, 2, "CC", "") != 0 && !(idx == 1 && dmCharAt(upper, 0) == 'M')) {
                    if (dmContains3(upper, idx + 2, 1, "I", "E", "H") != 0 && dmContains(upper, idx + 2, 2, "HU", "") == 0) {
                        if ((idx == 1 && dmCharAt(upper, idx - 1) == 'A') || dmContains(upper, idx - 1, 5, "UCCEE", "UCCES") != 0) {
                            pri = dmAppend(pri, "KS", maxCodeLen);
                            alt = dmAppend(alt, "KS", maxCodeLen);
                        } else {
                            pri = dmAppend(pri, "X", maxCodeLen);
                            alt = dmAppend(alt, "X", maxCodeLen);
                        }
                        idx += 3;
                    } else {
                        pri = dmAppend(pri, "K", maxCodeLen);
                        alt = dmAppend(alt, "K", maxCodeLen);
                        idx += 2;
                    }
                } else if (dmContains3(upper, idx, 2, "CK", "CG", "CQ") != 0) {
                    pri = dmAppend(pri, "K", maxCodeLen);
                    alt = dmAppend(alt, "K", maxCodeLen);
                    idx += 2;
                } else if (dmContains3(upper, idx, 2, "CI", "CE", "CY") != 0) {
                    if (dmContains3(upper, idx, 3, "CIO", "CIE", "CIA") != 0) {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "X", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "S", maxCodeLen);
                    }
                    idx += 2;
                } else {
                    pri = dmAppend(pri, "K", maxCodeLen);
                    alt = dmAppend(alt, "K", maxCodeLen);
                    if (dmContains3(upper, idx + 1, 2, " C", " Q", " G") != 0) {
                        idx += 3;
                    } else if (dmContains3(upper, idx + 1, 1, "C", "K", "Q") != 0
                        && dmContains(upper, idx + 1, 2, "CE", "CI") == 0) {
                        idx += 2;
                    } else {
                        idx += 1;
                    }
                }
            } else if (ch == 'D') {
                if (dmContains(upper, idx, 2, "DG", "") != 0) {
                    if (dmContains3(upper, idx + 2, 1, "I", "E", "Y") != 0) {
                        pri = dmAppend(pri, "J", maxCodeLen);
                        alt = dmAppend(alt, "J", maxCodeLen);
                        idx += 3;
                    } else {
                        pri = dmAppend(pri, "TK", maxCodeLen);
                        alt = dmAppend(alt, "TK", maxCodeLen);
                        idx += 2;
                    }
                } else if (dmContains(upper, idx, 2, "DT", "DD") != 0) {
                    pri = dmAppend(pri, "T", maxCodeLen);
                    alt = dmAppend(alt, "T", maxCodeLen);
                    idx += 2;
                } else {
                    pri = dmAppend(pri, "T", maxCodeLen);
                    alt = dmAppend(alt, "T", maxCodeLen);
                    idx += 1;
                }
            } else if (ch == 'F') {
                pri = dmAppend(pri, "F", maxCodeLen);
                alt = dmAppend(alt, "F", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'F') ? 2 : 1;
            } else if (ch == 'G') {
                if (dmCharAt(upper, idx + 1) == 'H') {
                    if (idx > 0 && dmIsVowel(dmCharAt(upper, idx - 1)) == 0) {
                        pri = dmAppend(pri, "K", maxCodeLen);
                        alt = dmAppend(alt, "K", maxCodeLen);
                    } else if (idx == 0) {
                        if (dmCharAt(upper, idx + 2) == 'I') {
                            pri = dmAppend(pri, "J", maxCodeLen);
                            alt = dmAppend(alt, "J", maxCodeLen);
                        } else {
                            pri = dmAppend(pri, "K", maxCodeLen);
                            alt = dmAppend(alt, "K", maxCodeLen);
                        }
                    } else if (!(idx > 1 && dmContains3(upper, idx - 2, 1, "B", "H", "D") != 0
                        || idx > 2 && dmContains3(upper, idx - 3, 1, "B", "H", "D") != 0
                        || idx > 3 && dmContains(upper, idx - 4, 1, "B", "H") != 0)) {
                        if (idx > 2 && dmCharAt(upper, idx - 1) == 'U'
                            && (dmContains4(upper, idx - 3, 1, "C", "G", "L", "R") != 0 || dmCharAt(upper, idx - 3) == 'T')) {
                            pri = dmAppend(pri, "F", maxCodeLen);
                            alt = dmAppend(alt, "F", maxCodeLen);
                        } else if (idx > 0 && dmCharAt(upper, idx - 1) != 'I') {
                            pri = dmAppend(pri, "K", maxCodeLen);
                            alt = dmAppend(alt, "K", maxCodeLen);
                        }
                    }
                    idx += 2;
                } else if (dmCharAt(upper, idx + 1) == 'N') {
                    if (idx == 1 && dmIsVowel(dmCharAt(upper, 0)) != 0 && slavo == 0) {
                        pri = dmAppend(pri, "KN", maxCodeLen);
                        alt = dmAppend(alt, "N", maxCodeLen);
                    } else if (dmContains(upper, idx + 2, 2, "EY", "") == 0 && dmCharAt(upper, idx + 1) != 'Y' && slavo == 0) {
                        pri = dmAppend(pri, "N", maxCodeLen);
                        alt = dmAppend(alt, "KN", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "KN", maxCodeLen);
                        alt = dmAppend(alt, "KN", maxCodeLen);
                    }
                    idx += 2;
                } else {
                    pri = dmAppend(pri, "K", maxCodeLen);
                    alt = dmAppend(alt, "K", maxCodeLen);
                    idx += (dmCharAt(upper, idx + 1) == 'G') ? 2 : 1;
                }
            } else if (ch == 'H') {
                if ((idx == 0 || dmIsVowel(dmCharAt(upper, idx - 1)) != 0) && dmIsVowel(dmCharAt(upper, idx + 1)) != 0) {
                    pri = dmAppend(pri, "H", maxCodeLen);
                    alt = dmAppend(alt, "H", maxCodeLen);
                    idx += 2;
                } else {
                    idx += 1;
                }
            } else if (ch == 'J') {
                pri = dmAppend(pri, "J", maxCodeLen);
                alt = dmAppend(alt, "J", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'J') ? 2 : 1;
            } else if (ch == 'K') {
                pri = dmAppend(pri, "K", maxCodeLen);
                alt = dmAppend(alt, "K", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'K') ? 2 : 1;
            } else if (ch == 'L') {
                pri = dmAppend(pri, "L", maxCodeLen);
                alt = dmAppend(alt, "L", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'L') ? 2 : 1;
            } else if (ch == 'M') {
                pri = dmAppend(pri, "M", maxCodeLen);
                alt = dmAppend(alt, "M", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'M') ? 2 : 1;
            } else if (ch == 'N') {
                pri = dmAppend(pri, "N", maxCodeLen);
                alt = dmAppend(alt, "N", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'N') ? 2 : 1;
            } else if (ch == 'P') {
                if (dmCharAt(upper, idx + 1) == 'H') {
                    pri = dmAppend(pri, "F", maxCodeLen);
                    alt = dmAppend(alt, "F", maxCodeLen);
                    idx += 2;
                } else {
                    pri = dmAppend(pri, "P", maxCodeLen);
                    alt = dmAppend(alt, "P", maxCodeLen);
                    idx += (dmContains(upper, idx + 1, 1, "P", "B") != 0) ? 2 : 1;
                }
            } else if (ch == 'Q') {
                pri = dmAppend(pri, "K", maxCodeLen);
                alt = dmAppend(alt, "K", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'Q') ? 2 : 1;
            } else if (ch == 'R') {
                pri = dmAppend(pri, "R", maxCodeLen);
                alt = dmAppend(alt, "R", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'R') ? 2 : 1;
            } else if (ch == 'S') {
                if (dmContains(upper, idx - 1, 3, "ISL", "YSL") != 0) {
                    idx += 1;
                } else if (idx == 0 && dmContains(upper, idx, 5, "SUGAR", "") != 0) {
                    pri = dmAppend(pri, "X", maxCodeLen);
                    alt = dmAppend(alt, "S", maxCodeLen);
                    idx += 1;
                } else if (dmContains(upper, idx, 2, "SH", "") != 0) {
                    if (dmContains4(upper, idx + 1, 4, "HEIM", "HOEK", "HOLM", "HOLZ") != 0) {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "S", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "X", maxCodeLen);
                        alt = dmAppend(alt, "X", maxCodeLen);
                    }
                    idx += 2;
                } else if (dmContains(upper, idx, 3, "SIO", "SIA") != 0 || dmContains(upper, idx, 4, "SIAN", "") != 0) {
                    if (slavo != 0) {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "S", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "X", maxCodeLen);
                    }
                    idx += 3;
                } else if ((idx == 0 && dmContains4(upper, idx + 1, 1, "M", "N", "L", "W") != 0)
                    || dmContains(upper, idx + 1, 1, "Z", "") != 0) {
                    pri = dmAppend(pri, "S", maxCodeLen);
                    alt = dmAppend(alt, "X", maxCodeLen);
                    idx += (dmContains(upper, idx + 1, 1, "Z", "") != 0) ? 2 : 1;
                } else if (dmContains(upper, idx, 2, "SC", "") != 0) {
                    if (dmCharAt(upper, idx + 2) == 'H') {
                        if (dmContains4(upper, idx + 3, 2, "OO", "ER", "EN", "UY") != 0
                            || dmContains(upper, idx + 3, 2, "ED", "EM") != 0) {
                            if (dmContains(upper, idx + 3, 2, "ER", "EN") != 0) {
                                pri = dmAppend(pri, "X", maxCodeLen);
                                alt = dmAppend(alt, "SK", maxCodeLen);
                            } else {
                                pri = dmAppend(pri, "SK", maxCodeLen);
                                alt = dmAppend(alt, "SK", maxCodeLen);
                            }
                        } else if (idx == 0 && dmIsVowel(dmCharAt(upper, 3)) == 0 && dmCharAt(upper, 3) != 'W') {
                            pri = dmAppend(pri, "X", maxCodeLen);
                            alt = dmAppend(alt, "S", maxCodeLen);
                        } else {
                            pri = dmAppend(pri, "X", maxCodeLen);
                            alt = dmAppend(alt, "X", maxCodeLen);
                        }
                    } else if (dmContains3(upper, idx + 2, 1, "I", "E", "Y") != 0) {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "S", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "SK", maxCodeLen);
                        alt = dmAppend(alt, "SK", maxCodeLen);
                    }
                    idx += 3;
                } else {
                    if (idx == upper.length() - 1 && dmContains(upper, idx - 2, 2, "AI", "OI") != 0) {
                        alt = dmAppend(alt, "S", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "S", maxCodeLen);
                        alt = dmAppend(alt, "S", maxCodeLen);
                    }
                    idx += (dmContains(upper, idx + 1, 1, "S", "Z") != 0) ? 2 : 1;
                }
            } else if (ch == 'T') {
                if (dmContains(upper, idx, 4, "TION", "") != 0 || dmContains(upper, idx, 3, "TIA", "TCH") != 0) {
                    pri = dmAppend(pri, "X", maxCodeLen);
                    alt = dmAppend(alt, "X", maxCodeLen);
                    idx += 3;
                } else if (dmContains(upper, idx, 2, "TH", "") != 0 || dmContains(upper, idx, 3, "TTH", "") != 0) {
                    if (dmContains(upper, idx + 2, 2, "OM", "AM") != 0
                        || dmContains(upper, 0, 4, "VAN ", "VON ") != 0
                        || dmContains(upper, 0, 3, "SCH", "") != 0) {
                        pri = dmAppend(pri, "T", maxCodeLen);
                        alt = dmAppend(alt, "T", maxCodeLen);
                    } else {
                        pri = dmAppend(pri, "0", maxCodeLen);
                        alt = dmAppend(alt, "T", maxCodeLen);
                    }
                    idx += 2;
                } else {
                    pri = dmAppend(pri, "T", maxCodeLen);
                    alt = dmAppend(alt, "T", maxCodeLen);
                    idx += (dmContains(upper, idx + 1, 1, "T", "D") != 0) ? 2 : 1;
                }
            } else if (ch == 'V') {
                pri = dmAppend(pri, "F", maxCodeLen);
                alt = dmAppend(alt, "F", maxCodeLen);
                idx += (dmCharAt(upper, idx + 1) == 'V') ? 2 : 1;
            } else if (ch == 'W' || ch == 'X' || ch == 'Z') {
                if (ch == 'X') {
                    pri = dmAppend(pri, "KS", maxCodeLen);
                    alt = dmAppend(alt, "KS", maxCodeLen);
                    idx += (dmContains(upper, idx + 1, 1, "C", "X") != 0) ? 2 : 1;
                } else if (ch == 'Z') {
                    pri = dmAppend(pri, "S", maxCodeLen);
                    alt = dmAppend(alt, "S", maxCodeLen);
                    idx += (dmCharAt(upper, idx + 1) == 'Z') ? 2 : 1;
                } else {
                    idx += 1;
                }
            } else {
                idx += 1;
            }
        }
        return alternate != 0 ? alt : pri;
    }

    static String md5Hex(String inHex) {
        int[] src = hexToBytes(inHex);
        int n = src.length;
        int padLen = ((n + 8) / 64 + 1) * 64;
        int[] msg = new int[padLen];
        for (int i = 0; i < n; i++) msg[i] = src[i];
        msg[n] = 0x80;
        long bits = ((long) n) * 8L;
        for (int i = 0; i < 8; i++) msg[padLen - 8 + i] = (int) ((bits >>> (i * 8)) & 255L);
        int[] S = {
            7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
            5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
            4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
            6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21
        };
        int[] K = {
            0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee, 0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
            0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be, 0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
            0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa, 0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
            0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed, 0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
            0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c, 0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
            0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05, 0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
            0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039, 0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
            0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1, 0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391
        };
        int a0 = 0x67452301;
        int b0 = 0xefcdab89;
        int c0 = 0x98badcfe;
        int d0 = 0x10325476;
        int[] M = new int[16];
        for (int off = 0; off < padLen; off += 64) {
            for (int j = 0; j < 16; j++) {
                int p = off + j * 4;
                M[j] = msg[p] | (msg[p + 1] << 8) | (msg[p + 2] << 16) | (msg[p + 3] << 24);
            }
            int A = a0;
            int B = b0;
            int C = c0;
            int D = d0;
            for (int i = 0; i < 64; i++) {
                int F = 0;
                int g = 0;
                if (i < 16) {
                    F = (B & C) | ((~B) & D);
                    g = i;
                } else if (i < 32) {
                    F = (D & B) | ((~D) & C);
                    g = (5 * i + 1) & 15;
                } else if (i < 48) {
                    F = B ^ C ^ D;
                    g = (3 * i + 5) & 15;
                } else {
                    F = C ^ (B | (~D));
                    g = (7 * i) & 15;
                }
                F = F + A + K[i] + M[g];
                A = D;
                D = C;
                C = B;
                B = B + rotl32(F, S[i]);
            }
            a0 = a0 + A;
            b0 = b0 + B;
            c0 = c0 + C;
            d0 = d0 + D;
        }
        return word32LE(a0) + word32LE(b0) + word32LE(c0) + word32LE(d0);
    }

    static String sha1Hex(String inHex) {
        int[] src = hexToBytes(inHex);
        int n = src.length;
        int padLen = ((n + 8) / 64 + 1) * 64;
        int[] msg = new int[padLen];
        for (int i = 0; i < n; i++) msg[i] = src[i];
        msg[n] = 0x80;
        long bits = ((long) n) * 8L;
        for (int i = 0; i < 8; i++) msg[padLen - 1 - i] = (int) ((bits >>> (i * 8)) & 255L);
        int h0 = 0x67452301;
        int h1 = 0xefcdab89;
        int h2 = 0x98badcfe;
        int h3 = 0x10325476;
        int h4 = 0xc3d2e1f0;
        int[] w = new int[80];
        for (int off = 0; off < padLen; off += 64) {
            for (int j = 0; j < 16; j++) {
                int p = off + j * 4;
                w[j] = (msg[p] << 24) | (msg[p + 1] << 16) | (msg[p + 2] << 8) | msg[p + 3];
            }
            for (int j = 16; j < 80; j++) {
                w[j] = rotl32(w[j - 3] ^ w[j - 8] ^ w[j - 14] ^ w[j - 16], 1);
            }
            int a = h0;
            int b = h1;
            int c = h2;
            int d = h3;
            int e = h4;
            for (int j = 0; j < 80; j++) {
                int f = 0;
                int k = 0;
                if (j < 20) {
                    f = (b & c) | ((~b) & d);
                    k = 0x5a827999;
                } else if (j < 40) {
                    f = b ^ c ^ d;
                    k = 0x6ed9eba1;
                } else if (j < 60) {
                    f = (b & c) | (b & d) | (c & d);
                    k = 0x8f1bbcdc;
                } else {
                    f = b ^ c ^ d;
                    k = 0xca62c1d6;
                }
                int temp = rotl32(a, 5) + f + e + k + w[j];
                e = d;
                d = c;
                c = rotl32(b, 30);
                b = a;
                a = temp;
            }
            h0 = h0 + a;
            h1 = h1 + b;
            h2 = h2 + c;
            h3 = h3 + d;
            h4 = h4 + e;
        }
        return word32BE(h0) + word32BE(h1) + word32BE(h2) + word32BE(h3) + word32BE(h4);
    }

    static String sha256Hex(String inHex) {
        int[] src = hexToBytes(inHex);
        int n = src.length;
        int padLen = ((n + 8) / 64 + 1) * 64;
        int[] msg = new int[padLen];
        for (int i = 0; i < n; i++) msg[i] = src[i];
        msg[n] = 0x80;
        long bits = ((long) n) * 8L;
        for (int i = 0; i < 8; i++) msg[padLen - 1 - i] = (int) ((bits >>> (i * 8)) & 255L);
        int[] K = {
            0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
            0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
            0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
            0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
            0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
            0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
            0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
            0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
        };
        int h0 = 0x6a09e667;
        int h1 = 0xbb67ae85;
        int h2 = 0x3c6ef372;
        int h3 = 0xa54ff53a;
        int h4 = 0x510e527f;
        int h5 = 0x9b05688c;
        int h6 = 0x1f83d9ab;
        int h7 = 0x5be0cd19;
        int[] w = new int[64];
        for (int off = 0; off < padLen; off += 64) {
            for (int j = 0; j < 16; j++) {
                int p = off + j * 4;
                w[j] = (msg[p] << 24) | (msg[p + 1] << 16) | (msg[p + 2] << 8) | msg[p + 3];
            }
            for (int j = 16; j < 64; j++) {
                int s0 = rotr32(w[j - 15], 7) ^ rotr32(w[j - 15], 18) ^ (w[j - 15] >>> 3);
                int s1 = rotr32(w[j - 2], 17) ^ rotr32(w[j - 2], 19) ^ (w[j - 2] >>> 10);
                w[j] = w[j - 16] + s0 + w[j - 7] + s1;
            }
            int a = h0;
            int b = h1;
            int c = h2;
            int d = h3;
            int e = h4;
            int f = h5;
            int g = h6;
            int h = h7;
            for (int j = 0; j < 64; j++) {
                int S1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
                int ch = (e & f) ^ ((~e) & g);
                int temp1 = h + S1 + ch + K[j] + w[j];
                int S0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
                int maj = (a & b) ^ (a & c) ^ (b & c);
                int temp2 = S0 + maj;
                h = g;
                g = f;
                f = e;
                e = d + temp1;
                d = c;
                c = b;
                b = a;
                a = temp1 + temp2;
            }
            h0 = h0 + a;
            h1 = h1 + b;
            h2 = h2 + c;
            h3 = h3 + d;
            h4 = h4 + e;
            h5 = h5 + f;
            h6 = h6 + g;
            h7 = h7 + h;
        }
        return word32BE(h0) + word32BE(h1) + word32BE(h2) + word32BE(h3)
             + word32BE(h4) + word32BE(h5) + word32BE(h6) + word32BE(h7);
    }

    static String sha512HexCore(String inHex, int is384) {
        int[] src = hexToBytes(inHex);
        int n = src.length;
        int padLen = ((n + 16) / 128 + 1) * 128;
        int[] msg = new int[padLen];
        for (int i = 0; i < n; i++) msg[i] = src[i];
        msg[n] = 0x80;
        long bits = ((long) n) * 8L;
        for (int i = 0; i < 8; i++) msg[padLen - 1 - i] = (int) ((bits >>> (i * 8)) & 255L);
        long[] K = {
            0x428a2f98d728ae22L, 0x7137449123ef65cdL, 0xb5c0fbcfec4d3b2fL, 0xe9b5dba58189dbbcL,
            0x3956c25bf348b538L, 0x59f111f1b605d019L, 0x923f82a4af194f9bL, 0xab1c5ed5da6d8118L,
            0xd807aa98a3030242L, 0x12835b0145706fbeL, 0x243185be4ee4b28cL, 0x550c7dc3d5ffb4e2L,
            0x72be5d74f27b896fL, 0x80deb1fe3b1696b1L, 0x9bdc06a725c71235L, 0xc19bf174cf692694L,
            0xe49b69c19ef14ad2L, 0xefbe4786384f25e3L, 0x0fc19dc68b8cd5b5L, 0x240ca1cc77ac9c65L,
            0x2de92c6f592b0275L, 0x4a7484aa6ea6e483L, 0x5cb0a9dcbd41fbd4L, 0x76f988da831153b5L,
            0x983e5152ee66dfabL, 0xa831c66d2db43210L, 0xb00327c898fb213fL, 0xbf597fc7beef0ee4L,
            0xc6e00bf33da88fc2L, 0xd5a79147930aa725L, 0x06ca6351e003826fL, 0x142929670a0e6e70L,
            0x27b70a8546d22ffcL, 0x2e1b21385c26c926L, 0x4d2c6dfc5ac42aedL, 0x53380d139d95b3dfL,
            0x650a73548baf63deL, 0x766a0abb3c77b2a8L, 0x81c2c92e47edaee6L, 0x92722c851482353bL,
            0xa2bfe8a14cf10364L, 0xa81a664bbc423001L, 0xc24b8b70d0f89791L, 0xc76c51a30654be30L,
            0xd192e819d6ef5218L, 0xd69906245565a910L, 0xf40e35855771202aL, 0x106aa07032bbd1b8L,
            0x19a4c116b8d2d0c8L, 0x1e376c085141ab53L, 0x2748774cdf8eeb99L, 0x34b0bcb5e19b48a8L,
            0x391c0cb3c5c95a63L, 0x4ed8aa4ae3418acbL, 0x5b9cca4f7763e373L, 0x682e6ff3d6b2b8a3L,
            0x748f82ee5defb2fcL, 0x78a5636f43172f60L, 0x84c87814a1f0ab72L, 0x8cc702081a6439ecL,
            0x90befffa23631e28L, 0xa4506cebde82bde9L, 0xbef9a3f7b2c67915L, 0xc67178f2e372532bL,
            0xca273eceea26619cL, 0xd186b8c721c0c207L, 0xeada7dd6cde0eb1eL, 0xf57d4f7fee6ed178L,
            0x06f067aa72176fbaL, 0x0a637dc5a2c898a6L, 0x113f9804bef90daeL, 0x1b710b35131c471bL,
            0x28db77f523047d84L, 0x32caab7b40c72493L, 0x3c9ebe0a15c9bebcL, 0x431d67c49c100d4cL,
            0x4cc5d4becb3e42b6L, 0x597f299cfc657e2aL, 0x5fcb6fab3ad6faecL, 0x6c44198c4a475817L
        };
        long h0 = is384 != 0 ? 0xcbbb9d5dc1059ed8L : 0x6a09e667f3bcc908L;
        long h1 = is384 != 0 ? 0x629a292a367cd507L : 0xbb67ae8584caa73bL;
        long h2 = is384 != 0 ? 0x9159015a3070dd17L : 0x3c6ef372fe94f82bL;
        long h3 = is384 != 0 ? 0x152fecd8f70e5939L : 0xa54ff53a5f1d36f1L;
        long h4 = is384 != 0 ? 0x67332667ffc00b31L : 0x510e527fade682d1L;
        long h5 = is384 != 0 ? 0x8eb44a8768581511L : 0x9b05688c2b3e6c1fL;
        long h6 = is384 != 0 ? 0xdb0c2e0d64f98fa7L : 0x1f83d9abfb41bd6bL;
        long h7 = is384 != 0 ? 0x47b5481dbefa4fa4L : 0x5be0cd19137e2179L;
        long[] w = new long[80];
        for (int off = 0; off < padLen; off += 128) {
            for (int j = 0; j < 16; j++) {
                int p = off + j * 8;
                long v = 0L;
                for (int b = 0; b < 8; b++) {
                    v = (v << 8) | ((long) msg[p + b]);
                }
                w[j] = v;
            }
            for (int j = 16; j < 80; j++) {
                long s0 = rotr64(w[j - 15], 1) ^ rotr64(w[j - 15], 8) ^ (w[j - 15] >>> 7);
                long s1 = rotr64(w[j - 2], 19) ^ rotr64(w[j - 2], 61) ^ (w[j - 2] >>> 6);
                w[j] = w[j - 16] + s0 + w[j - 7] + s1;
            }
            long a = h0;
            long b = h1;
            long c = h2;
            long d = h3;
            long e = h4;
            long f = h5;
            long g = h6;
            long h = h7;
            for (int j = 0; j < 80; j++) {
                long S1 = rotr64(e, 14) ^ rotr64(e, 18) ^ rotr64(e, 41);
                long ch = (e & f) ^ ((~e) & g);
                long temp1 = h + S1 + ch + K[j] + w[j];
                long S0 = rotr64(a, 28) ^ rotr64(a, 34) ^ rotr64(a, 39);
                long maj = (a & b) ^ (a & c) ^ (b & c);
                long temp2 = S0 + maj;
                h = g;
                g = f;
                f = e;
                e = d + temp1;
                d = c;
                c = b;
                b = a;
                a = temp1 + temp2;
            }
            h0 = h0 + a;
            h1 = h1 + b;
            h2 = h2 + c;
            h3 = h3 + d;
            h4 = h4 + e;
            h5 = h5 + f;
            h6 = h6 + g;
            h7 = h7 + h;
        }
        String out = word64BE(h0) + word64BE(h1) + word64BE(h2) + word64BE(h3) + word64BE(h4) + word64BE(h5);
        if (is384 == 0) out = out + word64BE(h6) + word64BE(h7);
        return out;
    }

    static String sha3_256Hex(String inHex) {
        int[] src = hexToBytes(inHex);
        int n = src.length;
        int rate = 136;
        int padLen = ((n / rate) + 1) * rate;
        int[] msg = new int[padLen];
        for (int i = 0; i < n; i++) msg[i] = src[i];
        msg[n] = msg[n] ^ 0x06;
        msg[padLen - 1] = msg[padLen - 1] ^ 0x80;
        long[] RC = {
            0x0000000000000001L, 0x0000000000008082L, 0x800000000000808aL, 0x8000000080008000L,
            0x000000000000808bL, 0x0000000080000001L, 0x8000000080008081L, 0x8000000000008009L,
            0x000000000000008aL, 0x0000000000000088L, 0x0000000080008009L, 0x000000008000000aL,
            0x000000008000808bL, 0x800000000000008bL, 0x8000000000008089L, 0x8000000000008003L,
            0x8000000000008002L, 0x8000000000000080L, 0x000000000000800aL, 0x800000008000000aL,
            0x8000000080008081L, 0x8000000000008080L, 0x0000000080000001L, 0x8000000080008008L
        };
        int[] RHO = {
            1, 3, 6, 10, 15, 21, 28, 36, 45, 55, 2, 14,
            27, 41, 56, 8, 25, 43, 62, 18, 39, 61, 20, 44
        };
        int[] PI = {
            10, 7, 11, 17, 18, 3, 5, 16, 8, 21, 24, 4,
            15, 23, 19, 13, 12, 2, 20, 14, 22, 9, 6, 1
        };
        long[] st = new long[25];
        long[] bc = new long[5];
        for (int off = 0; off < padLen; off += rate) {
            for (int i = 0; i < 17; i++) {
                int p = off + i * 8;
                long lane = 0L;
                for (int b = 0; b < 8; b++) {
                    lane = lane | (((long) msg[p + b]) << (b * 8));
                }
                st[i] = st[i] ^ lane;
            }
            for (int r = 0; r < 24; r++) {
                for (int i = 0; i < 5; i++) {
                    bc[i] = st[i] ^ st[i + 5] ^ st[i + 10] ^ st[i + 15] ^ st[i + 20];
                }
                for (int i = 0; i < 5; i++) {
                    long t = bc[(i + 4) % 5] ^ rotl64Safe(bc[(i + 1) % 5], 1);
                    for (int j = 0; j < 25; j += 5) {
                        st[j + i] = st[j + i] ^ t;
                    }
                }
                long t = st[1];
                for (int i = 0; i < 24; i++) {
                    int j = PI[i];
                    long tmp = st[j];
                    st[j] = rotl64Safe(t, RHO[i]);
                    t = tmp;
                }
                for (int j = 0; j < 25; j += 5) {
                    for (int i = 0; i < 5; i++) bc[i] = st[j + i];
                    for (int i = 0; i < 5; i++) {
                        st[j + i] = st[j + i] ^ ((~bc[(i + 1) % 5]) & bc[(i + 2) % 5]);
                    }
                }
                st[0] = st[0] ^ RC[r];
            }
        }
        return word64LE(st[0]) + word64LE(st[1]) + word64LE(st[2]) + word64LE(st[3]);
    }
'''


def _java_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=True)


def _expected_line(case: dict) -> str:
    if "error" in case:
        return "ERR"
    op = case["op"]
    if "expected_hex" in case:
        return case["expected_hex"]
    exp = case["expected"]
    if exp is None:
        return "NULL"
    if op == "isBase64":
        return "1" if exp else "0"
    if op == "hash128x64":
        return f"{exp[0]},{exp[1]}"
    return str(exp).replace("\r", "<CR>").replace("\n", "<LF>")


def _build_java(cases: list[dict]) -> str:
    lines = ["    public static void main(String[] args) {"]
    for case in cases:
        suite = case["suite"]
        op = case["op"]
        inp = case["input"]
        if suite == "Hex":
            if op == "encodeHexString_lower":
                expr = f"hexEncode({_java_str(inp)}, 0)"
            elif op == "encodeHexString_upper":
                expr = f"hexEncode({_java_str(inp)}, 1)"
            else:
                expr = f"hexDecode({_java_str(inp)})"
        elif suite == "Base16":
            if op == "encode_upper":
                expr = f"encodeBase16({_java_str(inp)}, 1)"
            elif op == "encode_lower":
                expr = f"encodeBase16({_java_str(inp)}, 0)"
            else:
                expr = f"decodeBase16({_java_str(inp)})"
        elif suite == "Base64":
            if op == "encodeBase64String":
                expr = f"encodeBase64({_java_str(inp)}, 0, 0)"
            elif op == "encodeBase64URLSafeString":
                expr = f"encodeBase64({_java_str(inp)}, 1, 0)"
            elif op == "encodeBase64Chunked":
                expr = f"encodeBase64({_java_str(inp)}, 0, 1)"
            elif op == "decodeBase64":
                expr = f"decodeBase64({_java_str(inp)})"
            else:
                expr = f"String.valueOf(isBase64({_java_str(inp)}))"
        elif suite == "Base32":
            if op == "encode_std":
                expr = f"encodeBase32({_java_str(inp)}, 0)"
            elif op == "encode_hex":
                expr = f"encodeBase32({_java_str(inp)}, 1)"
            elif op == "decode_std":
                expr = f"decodeBase32({_java_str(inp)}, 0)"
            else:
                expr = f"decodeBase32({_java_str(inp)}, 1)"
        elif suite == "Soundex":
            if op == "encode":
                expr = '"NULL"' if inp is None else f"soundex({_java_str(inp)})"
            else:
                expr = f"String.valueOf(soundexDiff({_java_str(inp[0])}, {_java_str(inp[1])}))"
        elif suite == "URLCodec":
            if op == "encode":
                expr = f"urlEncode({_java_str(inp)})"
            else:
                expr = f"urlDecode({_java_str(inp)})"
        elif suite == "MurmurHash3":
            if op == "hash32x86":
                expr = f"String.valueOf(murmur32({_java_str(inp['hex'])}, {inp['seed']}))"
            else:
                expr = f"murmur128({_java_str(inp['hex'])}, {inp['seed']})"
        elif suite == "CRC":
            poly = "0xedb88320" if op == "PureJavaCrc32" else "0x82f63b78"
            expr = f"String.valueOf(crcCalc({_java_str(inp)}, {poly}) & 0xffffffffL)"
        elif suite == "PercentCodec":
            expr = f"percentEncodeHex({_java_str(inp)})" if op == "encode_hex" else f"percentDecodeHex({_java_str(inp)})"
        elif suite == "QuotedPrintableCodec":
            expr = f"qpEncode({_java_str(inp)})" if op == "encode" else f"qpDecode({_java_str(inp)})"
        elif suite == "Metaphone":
            expr = '""' if inp is None else f"metaphone({_java_str(inp)})"
        elif suite == "DoubleMetaphone":
            alt = 1 if op == "encode_alternate" else 0
            expr = '"NULL"' if inp is None else f"doubleMetaphone({_java_str(inp)}, {alt})"
        elif suite == "DigestUtils":
            if op == "md5Hex":
                expr = f"md5Hex({_java_str(inp)})"
            elif op == "sha1Hex":
                expr = f"sha1Hex({_java_str(inp)})"
            elif op == "sha256Hex":
                expr = f"sha256Hex({_java_str(inp)})"
            elif op == "sha384Hex":
                expr = f"sha512HexCore({_java_str(inp)}, 1)"
            elif op == "sha512Hex":
                expr = f"sha512HexCore({_java_str(inp)}, 0)"
            elif op == "sha3_256Hex":
                expr = f"sha3_256Hex({_java_str(inp)})"
            else:
                raise ValueError(f"unsupported DigestUtils op: {op}")
        else:
            raise ValueError(f"unsupported suite: {suite}")
        lines.append(f"        System.out.println(esc({expr}));")
    lines.append("    }")
    lines.append("}")
    return CODEC_JAVA + "\n" + "\n".join(lines) + "\n"


def run_gate() -> dict:
    all_cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
    cases = [c for c in all_cases if c["suite"] in COVERED_SUITES]
    expected = [_expected_line(c) for c in cases]
    java_src = _build_java(cases)
    report: dict = {"cases": len(cases), "fixture_total": len(all_cases), "suites": list(COVERED_SUITES)}
    with TemporaryDirectory(prefix="umig-codec-py-") as td:
        root = Path(td)
        javac = shutil.which("javac")
        java = _sibling_java(javac)
        if javac and java:
            jp = root / "CodecCore.java"
            jp.write_text(java_src, encoding="utf-8")
            subprocess.run([javac, "-encoding", "UTF-8", str(jp)], check=True, timeout=60)
            jr = subprocess.run([java, "-Dfile.encoding=UTF-8", "-cp", str(root), "CodecCore"], capture_output=True, encoding="utf-8", check=True, timeout=30)
            j_lines = jr.stdout.replace("\r\n", "\n").splitlines()
            j_ok = sum(a == b for a, b in zip(j_lines, expected))
            j_diffs = [(i, cases[i]["suite"], cases[i]["op"], expected[i], j_lines[i] if i < len(j_lines) else "<EOF>") for i in range(len(expected)) if i >= len(j_lines) or j_lines[i] != expected[i]]
            report["java_source"] = {"matched": j_ok, "total": len(expected), "diffs": j_diffs[:10]}
        py_code = migrate_source(java_src, "java", "python", include_main=True, use_cache=False)
        pp = root / "codec_core.py"
        pp.write_text(py_code, encoding="utf-8")
        pr = subprocess.run([sys.executable, "-I", "-X", "utf8", str(pp)], capture_output=True, encoding="utf-8", timeout=30)
        if pr.returncode:
            report["python_target"] = {"status": "runtime_failed", "exit": pr.returncode, "stderr": pr.stderr[:2000]}
        else:
            p_lines = pr.stdout.replace("\r\n", "\n").splitlines()
            p_ok = sum(a == b for a, b in zip(p_lines, expected))
            p_diffs = [(i, cases[i]["suite"], cases[i]["op"], expected[i], p_lines[i] if i < len(p_lines) else "<EOF>") for i in range(len(expected)) if i >= len(p_lines) or p_lines[i] != expected[i]]
            report["python_target"] = {
                "status": "tested-only" if p_ok == len(expected) else "mismatch",
                "matched": p_ok,
                "total": len(expected),
                "diffs": p_diffs[:10],
            }
    return report


def main() -> int:
    rep = run_gate()
    print(json.dumps(rep, indent=2))
    j_ok = rep.get("java_source", {}).get("matched") == rep["cases"]
    p_ok = rep.get("python_target", {}).get("status") == "tested-only"
    return 0 if j_ok and p_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
