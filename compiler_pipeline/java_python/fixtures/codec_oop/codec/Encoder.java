package codec;

/** Binary encoder contract mirroring Apache Commons Codec's Encoder/BinaryEncoder. */
public interface Encoder {
    byte[] encode(byte[] data) throws CodecException;
}
