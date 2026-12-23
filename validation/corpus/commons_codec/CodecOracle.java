import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import org.apache.commons.codec.DecoderException;
import org.apache.commons.codec.binary.Base16;
import org.apache.commons.codec.binary.Base32;
import org.apache.commons.codec.binary.Base64;
import org.apache.commons.codec.binary.Hex;
import org.apache.commons.codec.digest.DigestUtils;
import org.apache.commons.codec.digest.MurmurHash3;
import org.apache.commons.codec.digest.PureJavaCrc32;
import org.apache.commons.codec.digest.PureJavaCrc32C;
import org.apache.commons.codec.language.DoubleMetaphone;
import org.apache.commons.codec.language.Metaphone;
import org.apache.commons.codec.language.Soundex;
import org.apache.commons.codec.net.PercentCodec;
import org.apache.commons.codec.net.QuotedPrintableCodec;
import org.apache.commons.codec.net.URLCodec;

/**
 * Generates deterministic test inputs and expected outputs by running
 * Apache Commons Codec 1.17.1 directly on JDK 17.
 */
public class CodecOracle {
    static final String JAR_SHA256 = "f9f6cb103f2ddc3c99a9d80ada2ae7bf0685111fd6bffccb72033d1da4e6ff23";

    static String q(String s) {
        if (s == null) return "null";
        StringBuilder b = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"' -> b.append("\\\"");
                case '\\' -> b.append("\\\\");
                case '\b' -> b.append("\\b");
                case '\f' -> b.append("\\f");
                case '\n' -> b.append("\\n");
                case '\r' -> b.append("\\r");
                case '\t' -> b.append("\\t");
                default -> {
                    if (c < 0x20 || c > 0x7E) b.append(String.format("\\u%04x", (int) c));
                    else b.append(c);
                }
            }
        }
        return b.append('"').toString();
    }

    static String toHex(byte[] b) {
        return Hex.encodeHexString(b, true);
    }

    static byte[] allBytes(int n) {
        byte[] b = new byte[n];
        for (int i = 0; i < n; i++) b[i] = (byte) i;
        return b;
    }

    @FunctionalInterface interface Op { Object run() throws Exception; }

    static void addCase(List<String> out, String suite, String op, String inputJson, Op fn) {
        StringBuilder sb = new StringBuilder();
        sb.append("    {\"suite\": ").append(q(suite))
          .append(", \"op\": ").append(q(op))
          .append(", \"input\": ").append(inputJson);
        try {
            Object v = fn.run();
            if (v == null) sb.append(", \"expected\": null");
            else if (v instanceof Boolean || v instanceof Number) sb.append(", \"expected\": ").append(v);
            else if (v instanceof byte[] bs) sb.append(", \"expected_hex\": ").append(q(toHex(bs)));
            else if (v instanceof long[] ls) {
                sb.append(", \"expected\": [").append(ls[0]).append(", ").append(ls[1]).append("]");
            } else sb.append(", \"expected\": ").append(q(v.toString()));
        } catch (Throwable t) {
            sb.append(", \"error\": ").append(q(t.getClass().getName()))
              .append(", \"message\": ").append(q(t.getMessage()));
        }
        sb.append("}");
        out.add(sb.toString());
    }

    public static void main(String[] args) throws Exception {
        List<String> cases = new ArrayList<>();
        byte[][] samples = {
            new byte[0],
            new byte[] { 0x00 },
            new byte[] { 0x00, (byte) 0xFF },
            "f".getBytes(StandardCharsets.UTF_8),
            "fo".getBytes(StandardCharsets.UTF_8),
            "foo".getBytes(StandardCharsets.UTF_8),
            "foob".getBytes(StandardCharsets.UTF_8),
            "fooba".getBytes(StandardCharsets.UTF_8),
            "foobar".getBytes(StandardCharsets.UTF_8),
            "123456789".getBytes(StandardCharsets.UTF_8),
            "hello world".getBytes(StandardCharsets.UTF_8),
            "h\u00e9llo \u20ac \uD83C\uDF0D".getBytes(StandardCharsets.UTF_8),
            allBytes(32),
            allBytes(256)
        };

        // 1. Hex
        for (byte[] b : samples) {
            String hx = toHex(b);
            addCase(cases, "Hex", "encodeHexString_lower", q(hx), () -> Hex.encodeHexString(b, true));
            addCase(cases, "Hex", "encodeHexString_upper", q(hx), () -> Hex.encodeHexString(b, false));
            addCase(cases, "Hex", "decodeHex", q(hx), () -> Hex.decodeHex(hx));
        }
        for (String bad : new String[] { "a", "0g", "ZZ", "012" }) {
            addCase(cases, "Hex", "decodeHex_invalid", q(bad), () -> Hex.decodeHex(bad));
        }
        addCase(cases, "Hex", "decodeHex_mixedCase", q("0a1B2cDeF0"), () -> Hex.decodeHex("0a1B2cDeF0"));

        // 2. Base64
        for (byte[] b : samples) {
            String hx = toHex(b);
            addCase(cases, "Base64", "encodeBase64String", q(hx), () -> Base64.encodeBase64String(b));
            addCase(cases, "Base64", "encodeBase64URLSafeString", q(hx), () -> Base64.encodeBase64URLSafeString(b));
            addCase(cases, "Base64", "encodeBase64Chunked", q(hx), () -> new String(Base64.encodeBase64Chunked(b), StandardCharsets.US_ASCII));
            String enc = Base64.encodeBase64String(b);
            addCase(cases, "Base64", "decodeBase64", q(enc), () -> Base64.decodeBase64(enc));
        }
        for (String s : new String[] { "", "Zg==", "Zm8=", "Zm9v", "a-b_c", "not base64!!!", "ab\r\ncd==" }) {
            addCase(cases, "Base64", "isBase64", q(s), () -> Base64.isBase64(s));
        }

        // 3. Base32 (standard & hex)
        Base32 b32 = new Base32();
        Base32 b32Hex = new Base32(true);
        for (byte[] b : Arrays.copyOfRange(samples, 0, 12)) {
            String hx = toHex(b);
            addCase(cases, "Base32", "encode_std", q(hx), () -> b32.encodeAsString(b));
            addCase(cases, "Base32", "encode_hex", q(hx), () -> b32Hex.encodeAsString(b));
            String es = b32.encodeAsString(b);
            addCase(cases, "Base32", "decode_std", q(es), () -> b32.decode(es));
            String eh = b32Hex.encodeAsString(b);
            addCase(cases, "Base32", "decode_hex", q(eh), () -> b32Hex.decode(eh));
        }

        // 4. Base16
        Base16 b16Upper = new Base16(false);
        Base16 b16Lower = new Base16(true);
        for (byte[] b : Arrays.copyOfRange(samples, 0, 9)) {
            String hx = toHex(b);
            addCase(cases, "Base16", "encode_upper", q(hx), () -> b16Upper.encodeAsString(b));
            addCase(cases, "Base16", "encode_lower", q(hx), () -> b16Lower.encodeAsString(b));
            String eu = b16Upper.encodeAsString(b);
            addCase(cases, "Base16", "decode_upper", q(eu), () -> b16Upper.decode(eu));
        }

        // 5. DigestUtils
        for (byte[] b : new byte[][] { samples[0], "abc".getBytes(StandardCharsets.UTF_8), samples[10], samples[11], samples[13] }) {
            String hx = toHex(b);
            addCase(cases, "DigestUtils", "md5Hex", q(hx), () -> DigestUtils.md5Hex(b));
            addCase(cases, "DigestUtils", "sha1Hex", q(hx), () -> DigestUtils.sha1Hex(b));
            addCase(cases, "DigestUtils", "sha256Hex", q(hx), () -> DigestUtils.sha256Hex(b));
            addCase(cases, "DigestUtils", "sha384Hex", q(hx), () -> DigestUtils.sha384Hex(b));
            addCase(cases, "DigestUtils", "sha512Hex", q(hx), () -> DigestUtils.sha512Hex(b));
            addCase(cases, "DigestUtils", "sha3_256Hex", q(hx), () -> DigestUtils.sha3_256Hex(b));
        }

        // 6. MurmurHash3
        for (byte[] b : new byte[][] { samples[0], samples[3], samples[8], samples[12] }) {
            String hx = toHex(b);
            for (int seed : new int[] { 0, 42, -1 }) {
                String inp = "{\"hex\":" + q(hx) + ",\"seed\":" + seed + "}";
                addCase(cases, "MurmurHash3", "hash32x86", inp, () -> MurmurHash3.hash32x86(b, 0, b.length, seed));
                addCase(cases, "MurmurHash3", "hash128x64", inp, () -> MurmurHash3.hash128x64(b, 0, b.length, seed));
            }
        }

        // 7. PureJavaCrc32 & PureJavaCrc32C
        for (byte[] b : new byte[][] { samples[0], samples[9], samples[10], samples[13] }) {
            String hx = toHex(b);
            addCase(cases, "CRC", "PureJavaCrc32", q(hx), () -> { PureJavaCrc32 c = new PureJavaCrc32(); c.update(b, 0, b.length); return c.getValue(); });
            addCase(cases, "CRC", "PureJavaCrc32C", q(hx), () -> { PureJavaCrc32C c = new PureJavaCrc32C(); c.update(b, 0, b.length); return c.getValue(); });
        }

        // 8. Phonetic encoders
        Soundex soundex = new Soundex();
        Metaphone metaphone = new Metaphone();
        DoubleMetaphone doubleMetaphone = new DoubleMetaphone();
        String[] words = { "", "Robert", "Rupert", "Rubin", "Ashcraft", "Ashcroft", "Tymczak", "Pfister", "Honeyman", "Smith", "Schmidt", "123", null };
        for (String w : words) {
            addCase(cases, "Soundex", "encode", q(w), () -> soundex.encode(w));
            addCase(cases, "Metaphone", "encode", q(w), () -> metaphone.encode(w));
            addCase(cases, "DoubleMetaphone", "encode_primary", q(w), () -> doubleMetaphone.doubleMetaphone(w, false));
            addCase(cases, "DoubleMetaphone", "encode_alternate", q(w), () -> doubleMetaphone.doubleMetaphone(w, true));
        }
        addCase(cases, "Soundex", "difference", "[\"Robert\",\"Rupert\"]", () -> soundex.difference("Robert", "Rupert"));
        addCase(cases, "Soundex", "difference", "[\"Smith\",\"Jones\"]", () -> soundex.difference("Smith", "Jones"));

        // 9. URLCodec, PercentCodec, QuotedPrintableCodec
        URLCodec url = new URLCodec("UTF-8");
        PercentCodec pct = new PercentCodec();
        QuotedPrintableCodec qp = new QuotedPrintableCodec("UTF-8");
        String[] texts = { "", "hello world", "a+b=c&d/e?f#g", "caf\u00e9 \u20ac", "line1\r\nline2\t!" };
        for (String s : texts) {
            byte[] raw = s.getBytes(StandardCharsets.UTF_8);
            addCase(cases, "URLCodec", "encode", q(s), () -> url.encode(s));
            String ue = url.encode(s);
            addCase(cases, "URLCodec", "decode", q(ue), () -> url.decode(ue));
            addCase(cases, "PercentCodec", "encode_hex", q(toHex(raw)), () -> pct.encode(raw));
            byte[] pe = pct.encode(raw);
            addCase(cases, "PercentCodec", "decode_hex", q(toHex(pe)), () -> pct.decode(pe));
            addCase(cases, "QuotedPrintableCodec", "encode", q(s), () -> qp.encode(s));
            String qe = qp.encode(s);
            addCase(cases, "QuotedPrintableCodec", "decode", q(qe), () -> qp.decode(qe));
        }
        for (String bad : new String[] { "%", "%2", "%ZZ" }) {
            addCase(cases, "URLCodec", "decode_invalid", q(bad), () -> url.decode(bad));
        }

        StringBuilder json = new StringBuilder();
        json.append("{\n")
            .append("  \"library\": \"org.apache.commons:commons-codec\",\n")
            .append("  \"version\": \"1.17.1\",\n")
            .append("  \"direction\": \"java->python\",\n")
            .append("  \"jar_sha256\": ").append(q(JAR_SHA256)).append(",\n")
            .append("  \"jdk\": ").append(q(System.getProperty("java.version"))).append(",\n")
            .append("  \"case_count\": ").append(cases.size()).append(",\n")
            .append("  \"cases\": [\n")
            .append(String.join(",\n", cases)).append("\n")
            .append("  ]\n}\n");
        Path out = Path.of(args[0]);
        Files.createDirectories(out.getParent());
        Files.writeString(out, json.toString(), StandardCharsets.UTF_8);
        System.out.println("Wrote " + cases.size() + " Commons Codec 1.17.1 cases to " + out);
    }
}
