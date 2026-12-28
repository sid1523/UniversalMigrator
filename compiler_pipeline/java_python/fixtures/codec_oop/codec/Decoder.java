package codec;

/** Binary decoder contract mirroring Apache Commons Codec's Decoder/BinaryDecoder. */
public interface Decoder {
    byte[] decode(byte[] data) throws CodecException;
}
