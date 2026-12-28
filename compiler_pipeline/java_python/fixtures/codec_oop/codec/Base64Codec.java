package codec;

import java.util.Base64;

/** Concrete Base64 codec supporting standard and URL-safe variants with optional padding. */
public class Base64Codec extends BinaryCodec {
    private final boolean urlSafe;
    private final boolean pad;

    public Base64Codec() {
        this(false, true);
    }

    public Base64Codec(boolean urlSafe, boolean pad) {
        super(urlSafe ? (pad ? "B64-URL" : "B64-URL-NOPAD") : (pad ? "B64-STD" : "B64-STD-NOPAD"));
        this.urlSafe = urlSafe;
        this.pad = pad;
    }

    @Override
    public String describe() {
        return "base64(urlSafe=" + urlSafe + ",pad=" + pad + ")";
    }

    @Override
    public byte[] encode(byte[] data) throws CodecException {
        requireNonNull(data, "data");
        Base64.Encoder encoder = urlSafe ? Base64.getUrlEncoder() : Base64.getEncoder();
        if (!pad) {
            encoder = encoder.withoutPadding();
        }
        encodeCount++;
        return encoder.encode(data);
    }

    @Override
    public byte[] decode(byte[] data) throws CodecException {
        requireNonNull(data, "data");
        Base64.Decoder decoder = urlSafe ? Base64.getUrlDecoder() : Base64.getDecoder();
        try {
            byte[] out = decoder.decode(data);
            decodeCount++;
            return out;
        } catch (IllegalArgumentException ex) {
            throw new CodecException("Invalid Base64 input", ex);
        }
    }
}
