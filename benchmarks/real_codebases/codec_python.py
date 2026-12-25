"""Differential gate: clean Java Commons Codec core suites translated to Python via ``umig universal``.

Checks 245 cases across Hex (47), Base16 (27), Base64 (63), Base32 (48), Soundex (15),
URLCodec (13), MurmurHash3 (24), and CRC32/CRC32C (8) in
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
COVERED_SUITES = ("Hex", "Base16", "Base64", "Base32", "Soundex", "URLCodec", "MurmurHash3", "CRC")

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
