/*
 * Deterministic oracle for antirez/smaz at commit 2f625846a775501fb69456567409a8b12f10ea25.
 * Compiles with GCC against upstream smaz.c and emits JSON test inputs and expected outputs
 * for C -> Rust verification.
 *
 * NOTE: smaz_decompress does not bounds-check truncated verbatim inputs in upstream C, so
 * this oracle tests only valid compressed payloads and output-buffer-too-small returns.
 */
#include "smaz.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void print_hex(FILE *out, const unsigned char *data, int len) {
    fputc('"', out);
    for (int i = 0; i < len; ++i) {
        fprintf(out, "%02x", data[i]);
    }
    fputc('"', out);
}

static int first_case = 1;

static void run_roundtrip(FILE *out, const char *label, const unsigned char *input, int len) {
    unsigned char compressed[4096];
    unsigned char restored[4096];

    int clen = smaz_compress((char *)input, len, (char *)compressed, (int)sizeof compressed);
    if (clen < 0 || clen > (int)sizeof compressed) {
        fprintf(stderr, "smaz_compress failed for %s: %d\n", label, clen);
        exit(2);
    }
    int dlen = smaz_decompress((char *)compressed, clen, (char *)restored, (int)sizeof restored);
    if (dlen != len || (len > 0 && memcmp(input, restored, (size_t)len) != 0)) {
        fprintf(stderr, "roundtrip mismatch for %s: %d -> %d -> %d\n", label, len, clen, dlen);
        exit(3);
    }

    fprintf(out, "%s    {\"op\": \"compress\", \"label\": \"%s\", \"input_hex\": ", first_case ? "" : ",\n", label);
    first_case = 0;
    print_hex(out, input, len);
    fprintf(out, ", \"outlen\": %d, \"expected_len\": %d, \"expected_hex\": ", (int)sizeof compressed, clen);
    print_hex(out, compressed, clen);
    fputc('}', out);

    fprintf(out, ",\n    {\"op\": \"decompress\", \"label\": \"%s\", \"input_hex\": ", label);
    print_hex(out, compressed, clen);
    fprintf(out, ", \"outlen\": %d, \"expected_len\": %d, \"expected_hex\": ", (int)sizeof restored, dlen);
    print_hex(out, restored, dlen);
    fputc('}', out);

    if (len > 0) {
        int exact_len = smaz_decompress((char *)compressed, clen, (char *)restored, len);
        fprintf(out, ",\n    {\"op\": \"decompress_exact_buf\", \"label\": \"%s\", \"input_hex\": ", label);
        print_hex(out, compressed, clen);
        fprintf(out, ", \"outlen\": %d, \"expected_len\": %d, \"expected_hex\": ", len, exact_len);
        print_hex(out, restored, exact_len);
        fputc('}', out);

        int short_d = smaz_decompress((char *)compressed, clen, (char *)restored, len - 1);
        fprintf(out, ",\n    {\"op\": \"decompress_short_buf\", \"label\": \"%s\", \"input_hex\": ", label);
        print_hex(out, compressed, clen);
        fprintf(out, ", \"outlen\": %d, \"expected_len\": %d}", len - 1, short_d);
    }

    if (clen > 0) {
        int short_c = smaz_compress((char *)input, len, (char *)compressed, clen - 1);
        fprintf(out, ",\n    {\"op\": \"compress_short_buf\", \"label\": \"%s\", \"input_hex\": ", label);
        print_hex(out, input, len);
        fprintf(out, ", \"outlen\": %d, \"expected_len\": %d}", clen - 1, short_c);
    }
}

static void run_str(FILE *out, const char *label, const char *s) {
    run_roundtrip(out, label, (const unsigned char *)s, (int)strlen(s));
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: smaz_oracle OUT_JSON\n");
        return 1;
    }
    FILE *out = fopen(argv[1], "wb");
    if (!out) {
        perror("fopen");
        return 1;
    }

    fprintf(out, "{\n");
    fprintf(out, "  \"library\": \"antirez/smaz\",\n");
    fprintf(out, "  \"commit\": \"2f625846a775501fb69456567409a8b12f10ea25\",\n");
    fprintf(out, "  \"archive_sha256\": \"40a37fdd1e24380f262efadbf9ecf2735fe6dd44f6f87682e7f4be9b9ea43104\",\n");
    fprintf(out, "  \"direction\": \"c->rust\",\n");
    fprintf(out, "  \"cases\": [\n");

    run_roundtrip(out, "empty", (const unsigned char *)"", 0);
    unsigned char zero_byte[1] = { 0x00 };
    unsigned char ff_byte[1] = { 0xFF };
    run_roundtrip(out, "single_0x00", zero_byte, 1);
    run_roundtrip(out, "single_0xFF", ff_byte, 1);
    run_str(out, "single_a", "a");
    run_str(out, "single_space", " ");
    run_str(out, "word_the", "the");
    run_str(out, "small_string", "This is a small string");
    run_str(out, "foobar", "foobar");
    run_str(out, "the_end", "the end");
    run_str(out, "url", "http://google.com");
    run_str(out, "mixed_alnum", "not-a-g00d-Exampl333");
    run_str(out, "smaz_desc", "Smaz is a simple compression library");
    run_str(out, "machiavelli", "Nothing is more difficult, and therefore more precious, than to be able to decide");
    run_str(out, "numbers", "1000 numbers 2000 will 10 20 30 compress very little");
    run_str(out, "pangram", "the quick brown fox jumps over the lazy dog");
    run_str(out, "verbatim_run", "ZZZZZZZZ");
    run_str(out, "punctuation", "!@#$%^&*()_+{}|:\"<>?");

    unsigned char all_bytes[256];
    for (unsigned i = 0; i < 256; ++i) all_bytes[i] = (unsigned char)i;
    run_roundtrip(out, "all_256_bytes", all_bytes, 256);

    /* 300-byte deterministic sequence forcing verbatim chunk split (>255 bytes). */
    unsigned char long_verb[300];
    for (int i = 0; i < 300; ++i) long_verb[i] = (unsigned char)(0x80 + (i % 127));
    run_roundtrip(out, "long_verbatim_300", long_verb, 300);

    /* Exact literal code coverage: single-byte codes for first 8 dictionary entries. */
    unsigned char dict_codes[8] = { 0, 1, 2, 3, 4, 5, 6, 7 };
    unsigned char dict_out[64];
    int dict_len = smaz_decompress((char *)dict_codes, 8, (char *)dict_out, (int)sizeof dict_out);
    fprintf(out, ",\n    {\"op\": \"decompress\", \"label\": \"dict_codes_0_to_7\", \"input_hex\": ");
    print_hex(out, dict_codes, 8);
    fprintf(out, ", \"outlen\": %d, \"expected_len\": %d, \"expected_hex\": ", (int)sizeof dict_out, dict_len);
    print_hex(out, dict_out, dict_len);
    fputc('}', out);

    fprintf(out, "\n  ]\n}\n");
    fclose(out);
    return 0;
}
