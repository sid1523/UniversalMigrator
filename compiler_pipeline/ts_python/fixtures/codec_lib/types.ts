export type HashAlgorithm = "md5" | "sha1" | "sha256" | "sha512";

export type Encoding = "utf8" | "hex" | "base64" | "base64url";

export interface Codec<I, O> {
  readonly name: string;
  encode(input: I): O;
  decode(output: O): I;
}

export interface DigestEntry {
  algorithm: HashAlgorithm;
  hex: string;
  byteLength: number;
}

export interface TokenParts {
  endpoint: string;
  payload: string;
  signature: string;
}

export class Box<T> {
  private value: T;
  constructor(value: T) {
    this.value = value;
  }
  get(): T {
    return this.value;
  }
  map<U>(fn: (v: T) => U): Box<U> {
    return new Box<U>(fn(this.value));
  }
}
