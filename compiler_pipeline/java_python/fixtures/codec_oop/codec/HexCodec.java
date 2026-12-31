package codec;

import java.nio.charset.StandardCharsets;

/** Concrete Hex codec with configurable case, byte-array processing, and checked errors. */
public class HexCodec extends BinaryCodec {
    private static final char[] LOWER_DIGITS = "0123456789abcdef".toCharArray();
    private static final char[] UPPER_DIGITS = "0123456789ABCDEF".toCharArray();

    private final boolean uppercase;

    public HexCodec() {
        this(false);
    }

    public HexCodec(boolean uppercase) {
        super(uppercase ? "HEX-UPPER" : "HEX-LOWER");
        this.uppercase = uppercase;
    }

    public boolean isUppercase() {
        return uppercase;
    }

    @Override
    public String describe() {
        return uppercase ? "uppercase-hex" : "lowercase-hex";
    }

    @Override
    public byte[] encode(byte[] data) throws CodecException {
        requireNonNull(data, "data");
        char[] digits = uppercase ? UPPER_DIGITS : LOWER_DIGITS;
        char[] out = new char[data.length * 2];
        int j = 0;
        for (int i = 0; i < data.length; i++) {
            int b = data[i] & 0xFF;
            out[j++] = digits[b >>> 4];
            out[j++] = digits[b & 0x0F];
        }
        encodeCount++;
        return new String(out).getBytes(StandardCharsets.UTF_8);
    }

    @Override
    public byte[] decode(byte[] data) throws CodecException {
        requireNonNull(data, "data");
        if ((data.length & 1) != 0) {
            throw new CodecException("Odd number of hex characters: " + data.length);
        }
        int len = data.length / 2;
        byte[] out = new byte[len];
        for (int i = 0; i < len; i++) {
            int hi = toDigit((char) (data[i * 2] & 0xFF), i * 2);
            int lo = toDigit((char) (data[i * 2 + 1] & 0xFF), i * 2 + 1);
            out[i] = (byte) ((hi << 4) | lo);
        }
        decodeCount++;
        return out;
    }

    private int toDigit(char ch, int index) throws CodecException {
        if (ch >= '0' && ch <= '9') {
            return ch - '0';
        }
        if (ch >= 'a' && ch <= 'f') {
            return ch - 'a' + 10;
        }
        if (ch >= 'A' && ch <= 'F') {
            return ch - 'A' + 10;
        }
        throw new CodecException("Illegal hexadecimal character at index " + index);
    }
}
