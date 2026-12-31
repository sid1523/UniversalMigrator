import crypto from "node:crypto";
import { Box, DigestEntry, HashAlgorithm } from "./types";
import { UnsupportedAlgorithmError } from "./errors";

const ALLOWED_ALGS: HashAlgorithm[] = ["md5", "sha1", "sha256", "sha512"];

export class DigestService {
  private readonly algorithm: HashAlgorithm;
  private count: number;

  constructor(algorithm: HashAlgorithm = "sha256") {
    if (!ALLOWED_ALGS.includes(algorithm)) {
      throw new UnsupportedAlgorithmError(algorithm);
    }
    this.algorithm = algorithm;
    this.count = 0;
  }

  get digestCount(): number {
    return this.count;
  }

  digestBuffer(input: string): Buffer {
    const raw = Buffer.from(input, "utf8");
    const out = crypto.createHash(this.algorithm).update(raw).digest();
    this.count += 1;
    return out;
  }

  digestEntry(input: string): Box<DigestEntry> {
    const buf = this.digestBuffer(input);
    return new Box<DigestEntry>({
      algorithm: this.algorithm,
      hex: buf.toString("hex"),
      byteLength: buf.length,
    });
  }

  hmacHex(secret: string, message: string): string {
    this.count += 1;
    return crypto.createHmac(this.algorithm, secret).update(message).digest("hex");
  }

  async batchDigest(items: string[]): Promise<DigestEntry[]> {
    const promises = items.map(async (item) => this.digestEntry(item).get());
    return await Promise.all(promises);
  }
}
