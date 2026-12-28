import { CodecError, UnsupportedAlgorithmError, ValidationError } from "./errors";
import { HexCodec } from "./hex";
import { DigestService } from "./digest";
import { UrlTokenBuilder } from "./url_token";
import { Box } from "./types";

function assertEq(label: string, expected: string, actual: string): void {
  if (expected !== actual) {
    throw new Error(`${label}: expected=${expected} actual=${actual}`);
  }
}

async function runSuite(): Promise<void> {
  const hexLower = new HexCodec(false);
  const hexUpper = new HexCodec(true);

  const sample = Buffer.from("universal-migrator:2026", "utf8");
  const lowEnc = hexLower.encode(sample);
  const upEnc = hexUpper.encode(sample);
  console.log("HEX_LOW:" + lowEnc);
  console.log("HEX_UP:" + upEnc);
  assertEq("hex-roundtrip", "universal-migrator:2026", hexLower.decode(lowEnc).toString("utf8"));
  assertEq("hex-upper-roundtrip", "universal-migrator:2026", hexUpper.decode(upEnc).toString("utf8"));

  const asyncEnc = await hexLower.encodeAsync(Buffer.from("async-ok", "utf8"));
  const asyncDec = (await hexLower.decodeAsync(asyncEnc)).toString("utf8");
  console.log("ASYNC_HEX:" + asyncEnc + "=>" + asyncDec);
  assertEq("async-hex", "async-ok", asyncDec);

  // Generic Box<T> + DigestService + Promise.all
  const sha = new DigestService("sha256");
  const boxed = sha.digestEntry("universal-migrator").map((entry) => `${entry.algorithm}:${entry.byteLength}:${entry.hex.slice(0, 16)}`);
  console.log("BOXED:" + boxed.get());
  const batch = await sha.batchDigest(["alpha", "beta", "gamma"]);
  console.log("BATCH:" + batch.map((e) => e.hex.slice(0, 8)).join(","));
  console.log("DIGEST_COUNT:" + String(sha.digestCount));

  // URL + URLSearchParams + HMAC signed tokens
  const builder = new UrlTokenBuilder("umig-secret-key");
  const signedUrl = builder.buildUrl("https://api.example.com/v1/verify", "alice", "read:all");
  console.log("SIGNED_URL:" + signedUrl);
  const verified = builder.verifyUrl(signedUrl);
  console.log("VERIFIED:" + verified.endpoint + "|" + verified.payload + "|" + verified.signature);

  // Error hierarchy tests
  let caught = 0;
  try {
    hexLower.decode("abc");
  } catch (e) {
    if (e instanceof ValidationError) {
      console.log("ERR1:" + e.code + ":" + e.message);
      caught += 1;
    }
  }
  try {
    hexLower.decode("zzzz");
  } catch (e) {
    if (e instanceof CodecError) {
      console.log("ERR2:" + e.code + ":" + e.message);
      caught += 1;
    }
  }
  try {
    builder.verifyUrl("https://api.example.com/v1/verify?token=a.b");
  } catch (e) {
    if (e instanceof ValidationError) {
      console.log("ERR3:" + e.code + ":" + e.message);
      caught += 1;
    }
  }
  try {
    const _bad = new DigestService("sha999" as any);
    console.log(_bad.digestCount);
  } catch (e) {
    if (e instanceof UnsupportedAlgorithmError) {
      console.log("ERR4:" + e.code + ":" + e.message);
      caught += 1;
    }
  }

  // Generic identity check
  const countBox = new Box<number>(caught);
  console.log("SUITE_ERRORS_CAUGHT:" + String(countBox.get()));
  console.log("HEX_OPS:" + String(hexLower.operationCount + hexUpper.operationCount));
}

runSuite().then(() => {});
