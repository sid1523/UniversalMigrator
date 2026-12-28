package codec;

import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Stateful MessageDigest wrapper composing HexCodec for hex formatting. */
public class DigestCodec {
    private final String algorithm;
    private final HexCodec hex;
    private int digestCount;

    public DigestCodec(String algorithm) {
        this(algorithm, false);
    }

    public DigestCodec(String algorithm, boolean uppercase) {
        this.algorithm = algorithm;
        this.hex = new HexCodec(uppercase);
        this.digestCount = 0;
    }

    public String getAlgorithm() {
        return algorithm;
    }

    public int getDigestCount() {
        return digestCount;
    }

    public byte[] digest(byte[] data) throws CodecException {
        try {
            MessageDigest md = MessageDigest.getInstance(algorithm);
            byte[] out = md.digest(data);
            digestCount++;
            return out;
        } catch (NoSuchAlgorithmException ex) {
            throw new CodecException("Unsupported algorithm: " + algorithm, ex);
        }
    }

    public byte[] digest(String text) throws CodecException {
        return digest(text.getBytes(StandardCharsets.UTF_8));
    }

    public byte[] digest(String text, Charset charset) throws CodecException {
        return digest(text.getBytes(charset));
    }

    public String digestHex(byte[] data) throws CodecException {
        return new String(hex.encode(digest(data)), StandardCharsets.UTF_8);
    }

    public String digestHex(String text) throws CodecException {
        return digestHex(text.getBytes(StandardCharsets.UTF_8));
    }

    public String digestHex(String text, Charset charset) throws CodecException {
        return digestHex(text.getBytes(charset));
    }
}
