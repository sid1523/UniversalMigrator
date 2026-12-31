package codec;

import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;

/**
 * Abstract base class holding shared instance state, overloaded String/Charset helpers,
 * and input validation across concrete codec implementations.
 */
public abstract class BinaryCodec implements Encoder, Decoder {
    protected final String name;
    protected int encodeCount;
    protected int decodeCount;

    protected BinaryCodec(String name) {
        this.name = name;
        this.encodeCount = 0;
        this.decodeCount = 0;
    }

    public abstract String describe();

    public String getName() {
        return name;
    }

    public int getEncodeCount() {
        return encodeCount;
    }

    public int getDecodeCount() {
        return decodeCount;
    }

    public int getTotalOperations() {
        return encodeCount + decodeCount;
    }

    protected void requireNonNull(byte[] data, String label) throws CodecException {
        if (data == null) {
            throw new CodecException(label + " must not be null");
        }
    }

    public String encode(String text) throws CodecException {
        return encode(text, StandardCharsets.UTF_8);
    }

    public String encode(String text, Charset charset) throws CodecException {
        if (text == null) {
            throw new CodecException("text must not be null");
        }
        byte[] encoded = encode(text.getBytes(charset));
        return new String(encoded, StandardCharsets.UTF_8);
    }

    public String decodeToString(byte[] data) throws CodecException {
        return decodeToString(data, StandardCharsets.UTF_8);
    }

    public String decodeToString(byte[] data, Charset charset) throws CodecException {
        byte[] decoded = decode(data);
        return new String(decoded, charset);
    }

    @Override
    public String toString() {
        return name + "(enc=" + encodeCount + ",dec=" + decodeCount + ")";
    }
}
