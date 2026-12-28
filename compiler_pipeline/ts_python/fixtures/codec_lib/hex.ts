import { Codec } from "./types";
import { ValidationError } from "./errors";

export class HexCodec implements Codec<Buffer, string> {
  public readonly name: string;
  private readonly uppercase: boolean;
  private ops: number;

  constructor(uppercase: boolean = false) {
    this.uppercase = uppercase;
    this.name = uppercase ? "HEX-UPPER" : "HEX-LOWER";
    this.ops = 0;
  }

  get operationCount(): number {
    return this.ops;
  }

  encode(input: Buffer): string {
    const out = input.toString("hex");
    this.ops += 1;
    return this.uppercase ? out.toUpperCase() : out;
  }

  decode(hex: string): Buffer {
    if (hex.length % 2 !== 0) {
      throw new ValidationError(`Odd hex length: ${hex.length}`);
    }
    const pattern = /^[0-9a-fA-F]*$/;
    if (!pattern.test(hex)) {
      throw new ValidationError("Invalid hex characters");
    }
    this.ops += 1;
    return Buffer.from(hex, "hex");
  }

  async encodeAsync(input: Buffer): Promise<string> {
    return this.encode(input);
  }

  async decodeAsync(hex: string): Promise<Buffer> {
    return this.decode(hex);
  }
}
