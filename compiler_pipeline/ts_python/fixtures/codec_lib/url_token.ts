import { DigestService } from "./digest";
import { HexCodec } from "./hex";
import { TokenParts } from "./types";
import { ValidationError } from "./errors";

export class UrlTokenBuilder {
  private readonly signer: DigestService;
  private readonly hex: HexCodec;
  private readonly secret: string;

  constructor(secret: string) {
    this.secret = secret;
    this.signer = new DigestService("sha256");
    this.hex = new HexCodec(false);
  }

  buildUrl(baseUrl: string, subject: string, scope: string): string {
    const u = new URL(baseUrl);
    const payloadBuf = Buffer.from(`${subject}|${scope}`, "utf8");
    const payloadB64 = payloadBuf.toString("base64url");
    const sigHex = this.signer.hmacHex(this.secret, payloadB64);
    u.searchParams.set("token", `${payloadB64}.${sigHex}`);
    u.searchParams.set("alg", "sha256");
    return u.toString();
  }

  verifyUrl(fullUrl: string): TokenParts {
    const u = new URL(fullUrl);
    const token = u.searchParams.get("token");
    if (token === null) {
      throw new ValidationError("Missing token parameter");
    }
    const parts = token.split(".");
    if (parts.length !== 2) {
      throw new ValidationError("Malformed token format");
    }
    const payload = parts[0];
    const signature = parts[1];
    const expected = this.signer.hmacHex(this.secret, payload);
    if (signature !== expected) {
      throw new ValidationError("Token signature mismatch");
    }
    const decoded = Buffer.from(payload, "base64url").toString("utf8");
    return {
      endpoint: u.pathname,
      payload: decoded,
      signature: this.hex.encode(Buffer.from(signature, "hex")).slice(0, 16),
    };
  }
}
