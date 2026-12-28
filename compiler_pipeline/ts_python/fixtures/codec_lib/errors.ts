export class CodecError extends Error {
  public code: string;
  constructor(message: string, code: string = "CODEC_ERROR") {
    super(message);
    this.name = "CodecError";
    this.code = code;
  }
}

export class ValidationError extends CodecError {
  constructor(message: string) {
    super(message, "VALIDATION_ERROR");
    this.name = "ValidationError";
  }
}

export class UnsupportedAlgorithmError extends CodecError {
  constructor(algorithm: string) {
    super(`Unsupported algorithm: ${algorithm}`, "UNSUPPORTED_ALGORITHM");
    this.name = "UnsupportedAlgorithmError";
  }
}
