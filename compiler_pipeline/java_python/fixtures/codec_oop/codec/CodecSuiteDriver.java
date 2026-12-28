package codec;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** JUnit-style verification driver exercising OOP polymorphism, exceptions, and JDK codecs. */
public class CodecSuiteDriver {
    private static int passed = 0;

    private static void assertEquals(String label, String expected, String actual) {
        if (!expected.equals(actual)) {
            throw new AssertionError(label + ": expected=" + expected + " actual=" + actual);
        }
        passed++;
    }

    private static void assertEqualsInt(String label, int expected, int actual) {
        if (expected != actual) {
            throw new AssertionError(label + ": expected=" + expected + " actual=" + actual);
        }
        passed++;
    }

    private static void assertArrayEquals(String label, byte[] expected, byte[] actual) {
        if (!Arrays.equals(expected, actual)) {
            throw new AssertionError(label + ": byte arrays differ");
        }
        passed++;
    }

    public static void main(String[] args) throws Exception {
        HexCodec hexLower = new HexCodec();
        HexCodec hexUpper = new HexCodec(true);
        Base64Codec b64Std = new Base64Codec();
        Base64Codec b64Url = new Base64Codec(true, false);

        BinaryCodec[] codecs = {hexLower, hexUpper, b64Std, b64Url};
        byte[] sample = "Universal-Migrator/2026+?".getBytes(StandardCharsets.UTF_8);
        String[] encodedSamples = new String[codecs.length];

        for (int i = 0; i < codecs.length; i++) {
            BinaryCodec c = codecs[i];
            byte[] enc = c.encode(sample);
            byte[] dec = c.decode(enc);
            assertArrayEquals("roundtrip:" + c.getName(), sample, dec);
            encodedSamples[i] = new String(enc, StandardCharsets.UTF_8);
            System.out.println(c.describe() + "=>" + encodedSamples[i]);
            System.out.println(c.toString());
        }

        // Overloaded String/Charset methods
        String latin = "caf\u00e9";
        String hexUtf8 = hexLower.encode(latin);
        String hexLatin1 = hexLower.encode(latin, StandardCharsets.ISO_8859_1);
        assertEquals("hex-utf8", "636166c3a9", hexUtf8);
        assertEquals("hex-latin1", "636166e9", hexLatin1);
        assertEquals("decode-utf8", latin, hexLower.decodeToString(hexUtf8.getBytes(StandardCharsets.UTF_8)));
        assertEquals("decode-latin1", latin, hexLower.decodeToString(hexLatin1.getBytes(StandardCharsets.UTF_8), StandardCharsets.ISO_8859_1));
        assertEqualsInt("hex-lower-ops", 6, hexLower.getTotalOperations());

        // Polymorphic Encoder/Decoder interfaces
        Encoder encIf = hexUpper;
        Decoder decIf = hexUpper;
        byte[] poly = encIf.encode(new byte[] {0, 15, (byte) 160, (byte) 255});
        assertEquals("poly-hex", "000FA0FF", new String(poly, StandardCharsets.UTF_8));
        assertArrayEquals("poly-dec", new byte[] {0, 15, (byte) 160, (byte) 255}, decIf.decode(poly));

        // Checked exceptions
        int caught = 0;
        try {
            hexLower.decode("abc".getBytes(StandardCharsets.UTF_8));
        } catch (CodecException e) {
            System.out.println("ERR1:" + e.getMessage());
            caught++;
        }
        try {
            hexLower.decode("zz".getBytes(StandardCharsets.UTF_8));
        } catch (CodecException e) {
            System.out.println("ERR2:" + e.getMessage());
            caught++;
        }
        try {
            b64Std.decode("%%%invalid%%%".getBytes(StandardCharsets.UTF_8));
        } catch (CodecException e) {
            System.out.println("ERR3:" + e.getMessage());
            caught++;
        }
        try {
            hexLower.encode((byte[]) null);
        } catch (CodecException e) {
            System.out.println("ERR4:" + e.getMessage());
            caught++;
        }
        assertEqualsInt("checked-exceptions", 4, caught);

        // DigestCodec composing MessageDigest + HexCodec
        DigestCodec sha256 = new DigestCodec("SHA-256");
        DigestCodec md5Upper = new DigestCodec("MD5", true);
        DigestCodec sha1 = new DigestCodec("SHA-1");
        System.out.println("SHA256:" + sha256.digestHex("universal-migrator"));
        System.out.println("SHA256-LATIN1:" + sha256.digestHex(latin, StandardCharsets.ISO_8859_1));
        System.out.println("MD5:" + md5Upper.digestHex("hello"));
        System.out.println("SHA1:" + sha1.digestHex("codec-oop"));
        assertEqualsInt("sha256-count", 2, sha256.getDigestCount());

        System.out.println("SUITE_PASSED:" + passed);
    }
}
