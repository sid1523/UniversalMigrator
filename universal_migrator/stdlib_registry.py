"""Unified 8-language standard library and function mapping registry.

Single source of truth mapping standard library functions across all 8 frozen
languages: python, c, cpp, java, rust, csharp, javascript, and typescript.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re
from string import Formatter
from typing import Mapping

LANGUAGES: tuple[str, ...] = ('python', 'c', 'cpp', 'java', 'rust', 'csharp', 'javascript', 'typescript')

_CONTRACTS: dict[str, tuple[str, ...]] = {
    'F': ('operands_f64', 'floating_point_accuracy_and_special_values_contract_preserved', 'errno_and_floating_environment_not_observed'),
    'FC': ('operands_f64', 'floating_point_classification_preserved'),
    'I': ('operands_integer_contract_preserved',),
    'B': ('bit_width_and_unsigned_semantics_preserved',),
    'S': ('utf8_or_target_string_semantics_preserved',),
    'CH': ('unicode_scalar_or_ascii_character_semantics_preserved',),
    'BY': ('byte_buffer_bounds_and_ownership_preserved',),
    'C': ('collection_bounds_and_value_semantics_preserved',),
    'IO': ('io_error_and_encoding_contract_preserved',),
    'P': ('platform_path_separator_semantics_preserved',),
    'SY': ('process_environment_contract_preserved',),
    'T': ('clock_epoch_and_monotonic_contract_preserved',),
    'E': ('encoding_and_error_contract_preserved',),
    'RE': ('regex_dialect_and_unicode_flags_preserved',),
    'R': ('prng_distribution_contract_preserved',),
}


@dataclass(frozen=True, slots=True)
class LangSpec:
    template: str
    symbols: tuple[str, ...]
    imports: tuple[str, ...] = ()
    requirements: tuple[str, ...] = ()
    effect: str = 'pure'
    form: str = 'expression'
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class StdlibOp:
    op_id: str
    category: str
    parameters: tuple[str, ...]
    returns: str
    langs: dict[str, LangSpec]


# Compact 6-language operation table:
# (op_id, params, returns, contract | (contract, effect[, form]), (py, c, cpp, java, rust, csharp))
# Each language entry is (template, symbol_or_tuple[, import_or_tuple]).
_OP_SPECS: tuple[tuple[object, ...], ...] = (
    ('bitwise.bit_length', ('x',), 'i64', 'B', (('({x}).bit_length()', 'int.bit_length'), ('((uint64_t)({x}) == 0 ? 0 : 64 - __builtin_clzll((unsigned long long)({x})))', 'bit_length'), ('([](std::uint64_t v) {{ int r = 0; while (v) {{ ++r; v >>= 1; }} return r; }}({x}))', 'std::bit_width', 'cstdint'), ('(64 - Long.numberOfLeadingZeros({x}))', 'bit_length'), ('(64 - ({x}).leading_zeros()) as i64', 'bit_length'), ('(64 - BitOperations.LeadingZeroCount((ulong)({x})))', 'bit_length', 'System.Numerics'))),
    ('bitwise.bswap16', ('x',), 'u16', 'B', (('int.from_bytes((({x}) & 0xFFFF).to_bytes(2, "big"), "little")', 'bswap16'), ('__builtin_bswap16((uint16_t)({x}))', '__builtin_bswap16', 'stdint.h'), ('__builtin_bswap16((uint16_t)({x}))', '__builtin_bswap16', 'cstdint'), ('Short.reverseBytes((short)({x}))', 'Short.reverseBytes'), ('(({x}) as u16).swap_bytes()', 'u16::swap_bytes'), ('BinaryPrimitives.ReverseEndianness((ushort)({x}))', 'BinaryPrimitives.ReverseEndianness', 'System.Buffers.Binary'))),
    ('bitwise.bswap32', ('x',), 'u32', 'B', (('int.from_bytes((({x}) & 0xFFFFFFFF).to_bytes(4, "big"), "little")', 'bswap32'), ('__builtin_bswap32((uint32_t)({x}))', '__builtin_bswap32', 'stdint.h'), ('__builtin_bswap32((uint32_t)({x}))', '__builtin_bswap32', 'cstdint'), ('Integer.reverseBytes((int)({x}))', 'Integer.reverseBytes'), ('(({x}) as u32).swap_bytes()', 'u32::swap_bytes'), ('BinaryPrimitives.ReverseEndianness((uint)({x}))', 'BinaryPrimitives.ReverseEndianness', 'System.Buffers.Binary'))),
    ('bitwise.bswap64', ('x',), 'u64', 'B', (('int.from_bytes((({x}) & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big"), "little")', 'bswap64'), ('__builtin_bswap64((uint64_t)({x}))', '__builtin_bswap64', 'stdint.h'), ('__builtin_bswap64((uint64_t)({x}))', '__builtin_bswap64', 'cstdint'), ('Long.reverseBytes({x})', 'Long.reverseBytes'), ('(({x}) as u64).swap_bytes()', 'u64::swap_bytes'), ('BinaryPrimitives.ReverseEndianness((ulong)({x}))', 'BinaryPrimitives.ReverseEndianness', 'System.Buffers.Binary'))),
    ('bitwise.clz', ('x',), 'i64', 'B', (('(64 - (({x}) & 0xFFFFFFFFFFFFFFFF).bit_length())', 'clz64'), ('((uint64_t)({x}) == 0 ? 64 : __builtin_clzll((unsigned long long)({x})))', '__builtin_clzll'), ('([](std::uint64_t v) {{ int r = 64; while (v) {{ --r; v >>= 1; }} return r; }}({x}))', 'std::countl_zero', 'cstdint'), ('Long.numberOfLeadingZeros({x})', 'Long.numberOfLeadingZeros'), ('({x}).leading_zeros() as i64', 'u64::leading_zeros'), ('BitOperations.LeadingZeroCount((ulong)({x}))', 'BitOperations.LeadingZeroCount', 'System.Numerics'))),
    ('bitwise.ctz', ('x',), 'i64', 'B', (('(64 if (({x}) & 0xFFFFFFFFFFFFFFFF) == 0 else ((({x}) & -({x})).bit_length() - 1))', 'ctz64'), ('((uint64_t)({x}) == 0 ? 64 : __builtin_ctzll((unsigned long long)({x})))', '__builtin_ctzll'), ('([](std::uint64_t v) {{ int r = 0; if (!v) return 64; while (!(v & 1)) {{ ++r; v >>= 1; }} return r; }}({x}))', 'std::countr_zero', 'cstdint'), ('Long.numberOfTrailingZeros({x})', 'Long.numberOfTrailingZeros'), ('({x}).trailing_zeros() as i64', 'u64::trailing_zeros'), ('BitOperations.TrailingZeroCount((ulong)({x}))', 'BitOperations.TrailingZeroCount', 'System.Numerics'))),
    ('bitwise.popcount', ('x',), 'i64', 'B', (('(({x}) & 0xFFFFFFFFFFFFFFFF).bit_count()', 'int.bit_count'), ('__builtin_popcountll((unsigned long long)({x}))', '__builtin_popcountll'), ('std::bitset<64>((unsigned long long)({x})).count()', 'std::popcount', 'bitset'), ('Long.bitCount({x})', 'Long.bitCount'), ('({x}).count_ones() as i64', 'u64::count_ones'), ('BitOperations.PopCount((ulong)({x}))', 'BitOperations.PopCount', 'System.Numerics'))),
    ('bitwise.rotl32', ('x', 'n'), 'u32', 'B', (('(((({x}) & 0xFFFFFFFF) << (({n}) & 31)) | ((({x}) & 0xFFFFFFFF) >> ((32 - (({n}) & 31)) & 31))) & 0xFFFFFFFF', 'rotl32'), ('(((uint32_t)({x}) << (({n}) & 31)) | ((uint32_t)({x}) >> ((32 - (({n}) & 31)) & 31)))', 'rotl32', 'stdint.h'), ('([](std::uint32_t v, unsigned n) {{ n &= 31; return (v << n) | (v >> ((0u - n) & 31)); }}({x}, {n}))', 'std::rotl', 'cstdint'), ('Integer.rotateLeft((int)({x}), (int)({n}))', 'Integer.rotateLeft'), ('(({x}) as u32).rotate_left(({n}) as u32)', 'u32::rotate_left'), ('BitOperations.RotateLeft((uint)({x}), (int)({n}))', 'BitOperations.RotateLeft', 'System.Numerics'))),
    ('bitwise.rotl64', ('x', 'n'), 'u64', 'B', (('(((({x}) & 0xFFFFFFFFFFFFFFFF) << (({n}) & 63)) | ((({x}) & 0xFFFFFFFFFFFFFFFF) >> ((64 - (({n}) & 63)) & 63))) & 0xFFFFFFFFFFFFFFFF', 'rotl64'), ('(((uint64_t)({x}) << (({n}) & 63)) | ((uint64_t)({x}) >> ((64 - (({n}) & 63)) & 63)))', 'rotl64', 'stdint.h'), ('([](std::uint64_t v, unsigned n) {{ n &= 63; return (v << n) | (v >> ((0u - n) & 63)); }}({x}, {n}))', 'std::rotl', 'cstdint'), ('Long.rotateLeft({x}, (int)({n}))', 'Long.rotateLeft'), ('(({x}) as u64).rotate_left(({n}) as u32)', 'u64::rotate_left'), ('BitOperations.RotateLeft((ulong)({x}), (int)({n}))', 'BitOperations.RotateLeft', 'System.Numerics'))),
    ('bitwise.rotr32', ('x', 'n'), 'u32', 'B', (('(((({x}) & 0xFFFFFFFF) >> (({n}) & 31)) | ((({x}) & 0xFFFFFFFF) << ((32 - (({n}) & 31)) & 31))) & 0xFFFFFFFF', 'rotr32'), ('(((uint32_t)({x}) >> (({n}) & 31)) | ((uint32_t)({x}) << ((32 - (({n}) & 31)) & 31)))', 'rotr32', 'stdint.h'), ('([](std::uint32_t v, unsigned n) {{ n &= 31; return (v >> n) | (v << ((0u - n) & 31)); }}({x}, {n}))', 'std::rotr', 'cstdint'), ('Integer.rotateRight((int)({x}), (int)({n}))', 'Integer.rotateRight'), ('(({x}) as u32).rotate_right(({n}) as u32)', 'u32::rotate_right'), ('BitOperations.RotateRight((uint)({x}), (int)({n}))', 'BitOperations.RotateRight', 'System.Numerics'))),
    ('bitwise.rotr64', ('x', 'n'), 'u64', 'B', (('(((({x}) & 0xFFFFFFFFFFFFFFFF) >> (({n}) & 63)) | ((({x}) & 0xFFFFFFFFFFFFFFFF) << ((64 - (({n}) & 63)) & 63))) & 0xFFFFFFFFFFFFFFFF', 'rotr64'), ('(((uint64_t)({x}) >> (({n}) & 63)) | ((uint64_t)({x}) << ((64 - (({n}) & 63)) & 63)))', 'rotr64', 'stdint.h'), ('([](std::uint64_t v, unsigned n) {{ n &= 63; return (v >> n) | (v << ((0u - n) & 63)); }}({x}, {n}))', 'std::rotr', 'cstdint'), ('Long.rotateRight({x}, (int)({n}))', 'Long.rotateRight'), ('(({x}) as u64).rotate_right(({n}) as u32)', 'u64::rotate_right'), ('BitOperations.RotateRight((ulong)({x}), (int)({n}))', 'BitOperations.RotateRight', 'System.Numerics'))),
    ('bitwise.saturating_add', ('a', 'b'), 'i64', 'B', (('max(-(1 << 63), min((1 << 63) - 1, ({a}) + ({b})))', 'saturating_add'), ('_um_sat_add_i64({a}, {b})', '_um_sat_add_i64', 'stdint.h'), ('_um_sat_add_i64({a}, {b})', '_um_sat_add_i64', 'cstdint'), ('_umSatAddI64({a}, {b})', '_umSatAddI64'), ('({a}).saturating_add({b})', 'i64::saturating_add'), ('_UmSatAddI64({a}, {b})', '_UmSatAddI64'))),
    ('bitwise.saturating_mul', ('a', 'b'), 'i64', 'B', (('max(-(1 << 63), min((1 << 63) - 1, ({a}) * ({b})))', 'saturating_mul'), ('_um_sat_mul_i64({a}, {b})', '_um_sat_mul_i64', 'stdint.h'), ('_um_sat_mul_i64({a}, {b})', '_um_sat_mul_i64', 'cstdint'), ('_umSatMulI64({a}, {b})', '_umSatMulI64'), ('({a}).saturating_mul({b})', 'i64::saturating_mul'), ('_UmSatMulI64({a}, {b})', '_UmSatMulI64'))),
    ('bitwise.saturating_sub', ('a', 'b'), 'i64', 'B', (('max(-(1 << 63), min((1 << 63) - 1, ({a}) - ({b})))', 'saturating_sub'), ('_um_sat_sub_i64({a}, {b})', '_um_sat_sub_i64', 'stdint.h'), ('_um_sat_sub_i64({a}, {b})', '_um_sat_sub_i64', 'cstdint'), ('_umSatSubI64({a}, {b})', '_umSatSubI64'), ('({a}).saturating_sub({b})', 'i64::saturating_sub'), ('_UmSatSubI64({a}, {b})', '_UmSatSubI64'))),
    ('bitwise.wrapping_add', ('a', 'b'), 'i64', 'B', (('((((({a}) + ({b})) + (1 << 63)) & 0xFFFFFFFFFFFFFFFF) - (1 << 63))', 'wrapping_add'), ('((int64_t)((uint64_t)({a}) + (uint64_t)({b})))', 'wrapping_add', 'stdint.h'), ('static_cast<int64_t>(static_cast<uint64_t>({a}) + static_cast<uint64_t>({b}))', 'wrapping_add', 'cstdint'), ('(({a}) + ({b}))', 'wrapping_add'), ('({a}).wrapping_add({b})', 'i64::wrapping_add'), ('unchecked(({a}) + ({b}))', 'wrapping_add'))),
    ('bitwise.wrapping_mul', ('a', 'b'), 'i64', 'B', (('((((({a}) * ({b})) + (1 << 63)) & 0xFFFFFFFFFFFFFFFF) - (1 << 63))', 'wrapping_mul'), ('((int64_t)((uint64_t)({a}) * (uint64_t)({b})))', 'wrapping_mul', 'stdint.h'), ('static_cast<int64_t>(static_cast<uint64_t>({a}) * static_cast<uint64_t>({b}))', 'wrapping_mul', 'cstdint'), ('(({a}) * ({b}))', 'wrapping_mul'), ('({a}).wrapping_mul({b})', 'i64::wrapping_mul'), ('unchecked(({a}) * ({b}))', 'wrapping_mul'))),
    ('bitwise.wrapping_sub', ('a', 'b'), 'i64', 'B', (('((((({a}) - ({b})) + (1 << 63)) & 0xFFFFFFFFFFFFFFFF) - (1 << 63))', 'wrapping_sub'), ('((int64_t)((uint64_t)({a}) - (uint64_t)({b})))', 'wrapping_sub', 'stdint.h'), ('static_cast<int64_t>(static_cast<uint64_t>({a}) - static_cast<uint64_t>({b}))', 'wrapping_sub', 'cstdint'), ('(({a}) - ({b}))', 'wrapping_sub'), ('({a}).wrapping_sub({b})', 'i64::wrapping_sub'), ('unchecked(({a}) - ({b}))', 'wrapping_sub'))),
    ('bytes.fill', ('b', 'val'), 'unit', ('BY', 'write', 'statement'), (('({b})[:] = bytes([({val}) & 0xFF]) * len({b})', 'bytes.fill'), ('memset(({b}).data, (int)({val}), (size_t)({b}).len);', 'memset', 'string.h'), ('std::fill(({b}).begin(), ({b}).end(), static_cast<uint8_t>({val}));', 'std::fill', 'algorithm'), ('java.util.Arrays.fill({b}, (byte)({val}));', 'Arrays.fill', 'java.util.Arrays'), ('({b}).fill(({val}) as u8);', 'slice::fill'), ('Array.Fill({b}, (byte)({val}));', 'Array.Fill', 'System'))),
    ('bytes.from_utf8', ('s',), 'bytes', 'BY', (('bytearray(({s}).encode("utf-8"))', 'str.encode'), ('_um_bytes_from_str({s})', '_um_bytes_from_str', 'string.h'), ('std::vector<uint8_t>(({s}).begin(), ({s}).end())', 'bytes_from_utf8', ('string', 'vector')), ('({s}).getBytes(java.nio.charset.StandardCharsets.UTF_8)', 'String.getBytes', 'java.nio.charset.StandardCharsets'), ('({s}).as_bytes().to_vec()', 'str::as_bytes'), ('System.Text.Encoding.UTF8.GetBytes({s})', 'Encoding.UTF8.GetBytes', 'System.Text'))),
    ('bytes.len', ('b',), 'i64', 'BY', (('len({b})', 'bytes.len'), ('({b}).len', 'bytes.len'), ('static_cast<int64_t>(({b}).size())', 'vector::size', 'vector'), ('(long)({b}).length', 'byte[].length'), ('({b}).len() as i64', 'Vec::len'), ('(long)({b}).Length', 'byte[].Length'))),
    ('bytes.new', ('n',), 'bytes', 'BY', (('bytearray({n})', 'bytearray'), ('_um_bytes_new({n})', '_um_bytes_new', 'stdlib.h'), ('std::vector<uint8_t>(static_cast<size_t>({n}), 0)', 'std::vector<uint8_t>', 'vector'), ('new byte[(int)({n})]', 'new byte[]'), ('vec![0u8; ({n}) as usize]', 'vec!'), ('new byte[(int)({n})]', 'new byte[]'))),
    ('bytes.to_hex', ('b',), 'string', 'BY', (('bytes({b}).hex()', 'bytes.hex'), ('_um_bytes_to_hex({b})', '_um_bytes_to_hex'), ('_um_bytes_to_hex({b})', '_um_bytes_to_hex'), ('java.util.HexFormat.of().formatHex({b})', 'HexFormat.formatHex', 'java.util.HexFormat'), ('({b}).iter().map(|x| format!("{{:02x}}", x)).collect::<String>()', 'bytes_to_hex'), ('Convert.ToHexString({b}).ToLowerInvariant()', 'Convert.ToHexString', 'System'))),
    ('bytes.to_utf8', ('b',), 'string', 'BY', (('bytes({b}).decode("utf-8")', 'bytes.decode'), ('_um_bytes_to_str({b})', '_um_bytes_to_str', 'string.h'), ('std::string(({b}).begin(), ({b}).end())', 'bytes_to_utf8', ('string', 'vector')), ('new String({b}, java.nio.charset.StandardCharsets.UTF_8)', 'new String(byte[])', 'java.nio.charset.StandardCharsets'), ('String::from_utf8_lossy(&({b})).into_owned()', 'String::from_utf8'), ('System.Text.Encoding.UTF8.GetString({b})', 'Encoding.UTF8.GetString', 'System.Text'))),
    ('char.chr', ('code',), 'char', 'CH', (('chr({code})', 'chr'), ('(char)({code})', 'char_chr'), ('static_cast<char>({code})', 'char_chr'), ('(char)({code})', 'char_chr'), ('char::from_u32(({code}) as u32).unwrap()', 'char::from_u32'), ('(char)({code})', 'char_chr'))),
    ('char.is_alnum', ('ch',), 'bool', 'CH', (('({ch}).isalnum()', 'char.isalnum'), ('(isalnum((unsigned char)({ch})) != 0)', 'isalnum', 'ctype.h'), ('(std::isalnum(static_cast<unsigned char>({ch})) != 0)', 'std::isalnum', 'cctype'), ('Character.isLetterOrDigit({ch})', 'Character.isLetterOrDigit'), ('({ch}).is_alphanumeric()', 'char::is_alphanumeric'), ('char.IsLetterOrDigit({ch})', 'char.IsLetterOrDigit'))),
    ('char.is_alpha', ('ch',), 'bool', 'CH', (('({ch}).isalpha()', 'char.isalpha'), ('(isalpha((unsigned char)({ch})) != 0)', 'isalpha', 'ctype.h'), ('(std::isalpha(static_cast<unsigned char>({ch})) != 0)', 'std::isalpha', 'cctype'), ('Character.isLetter({ch})', 'Character.isLetter'), ('({ch}).is_alphabetic()', 'char::is_alphabetic'), ('char.IsLetter({ch})', 'char.IsLetter'))),
    ('char.is_digit', ('ch',), 'bool', 'CH', (('({ch}).isdigit()', 'char.isdigit'), ('(isdigit((unsigned char)({ch})) != 0)', 'isdigit', 'ctype.h'), ('(std::isdigit(static_cast<unsigned char>({ch})) != 0)', 'std::isdigit', 'cctype'), ('Character.isDigit({ch})', 'Character.isDigit'), ('({ch}).is_ascii_digit()', 'char::is_ascii_digit'), ('char.IsDigit({ch})', 'char.IsDigit'))),
    ('char.is_space', ('ch',), 'bool', 'CH', (('({ch}).isspace()', 'char.isspace'), ('(isspace((unsigned char)({ch})) != 0)', 'isspace', 'ctype.h'), ('(std::isspace(static_cast<unsigned char>({ch})) != 0)', 'std::isspace', 'cctype'), ('Character.isWhitespace({ch})', 'Character.isWhitespace'), ('({ch}).is_whitespace()', 'char::is_whitespace'), ('char.IsWhiteSpace({ch})', 'char.IsWhiteSpace'))),
    ('char.ord', ('ch',), 'i64', 'CH', (('ord({ch})', 'ord'), ('(int64_t)(unsigned char)({ch})', 'char_ord'), ('static_cast<int64_t>(static_cast<unsigned char>({ch}))', 'char_ord'), ('(long)({ch})', 'char_ord'), ('({ch}) as u32 as i64', 'char_ord'), ('(long)({ch})', 'char_ord'))),
    ('char.to_lower', ('ch',), 'char', 'CH', (('({ch}).lower()', 'char.lower'), ('(char)tolower((unsigned char)({ch}))', 'tolower', 'ctype.h'), ('static_cast<char>(std::tolower(static_cast<unsigned char>({ch})))', 'std::tolower', 'cctype'), ('Character.toLowerCase({ch})', 'Character.toLowerCase'), ('({ch}).to_ascii_lowercase()', 'char::to_ascii_lowercase'), ('char.ToLowerInvariant({ch})', 'char.ToLowerInvariant'))),
    ('char.to_upper', ('ch',), 'char', 'CH', (('({ch}).upper()', 'char.upper'), ('(char)toupper((unsigned char)({ch}))', 'toupper', 'ctype.h'), ('static_cast<char>(std::toupper(static_cast<unsigned char>({ch})))', 'std::toupper', 'cctype'), ('Character.toUpperCase({ch})', 'Character.toUpperCase'), ('({ch}).to_ascii_uppercase()', 'char::to_ascii_uppercase'), ('char.ToUpperInvariant({ch})', 'char.ToUpperInvariant'))),
    ('dict.clear', ('m',), 'unit', ('C', 'write', 'statement'), (('({m}).clear()', 'dict.clear'), ('_um_dict_clear(&({m}));', '_um_dict_clear'), ('({m}).clear();', 'std::unordered_map::clear', 'unordered_map'), ('({m}).clear();', 'Map.clear', 'java.util.Map'), ('({m}).clear();', 'HashMap::clear'), ('({m}).Clear();', 'Dictionary.Clear', 'System.Collections.Generic'))),
    ('dict.contains', ('m', 'k'), 'bool', 'C', (('({k} in {m})', 'dict.__contains__'), ('_um_dict_contains(&({m}), {k})', '_um_dict_contains'), ('(({m}).find({k}) != ({m}).end())', 'std::unordered_map::contains', 'unordered_map'), ('({m}).containsKey({k})', 'Map.containsKey', 'java.util.Map'), ('({m}).contains_key(&({k}))', 'HashMap::contains_key'), ('({m}).ContainsKey({k})', 'Dictionary.ContainsKey', 'System.Collections.Generic'))),
    ('dict.get_default', ('m', 'k', 'default'), 'any', 'C', (('({m}).get({k}, {default})', 'dict.get'), ('_um_dict_get_default(&({m}), {k}, {default})', '_um_dict_get_default'), ('(({m}).count({k}) ? ({m}).at({k}) : ({default}))', 'std::unordered_map::at', 'unordered_map'), ('({m}).getOrDefault({k}, {default})', 'Map.getOrDefault', 'java.util.Map'), ('({m}).get(&({k})).cloned().unwrap_or({default})', 'HashMap::get'), ('({m}).GetValueOrDefault({k}, {default})', 'Dictionary.GetValueOrDefault', 'System.Collections.Generic'))),
    ('dict.keys', ('m',), 'list', 'C', (('list(({m}).keys())', 'dict.keys'), ('_um_dict_keys(&({m}))', '_um_dict_keys'), ('_um_dict_keys({m})', '_um_dict_keys', ('unordered_map', 'vector')), ('new java.util.ArrayList<>(({m}).keySet())', 'Map.keySet', 'java.util'), ('({m}).keys().cloned().collect::<Vec<_>>()', 'HashMap::keys'), ('new List<_>(({m}).Keys)', 'Dictionary.Keys', 'System.Collections.Generic'))),
    ('dict.len', ('m',), 'i64', 'C', (('len({m})', 'dict.len'), ('({m}).len', 'dict.len'), ('static_cast<int64_t>(({m}).size())', 'std::unordered_map::size', 'unordered_map'), ('(long)({m}).size()', 'Map.size', 'java.util.Map'), ('({m}).len() as i64', 'HashMap::len'), ('(long)({m}).Count', 'Dictionary.Count', 'System.Collections.Generic'))),
    ('dict.remove', ('m', 'k'), 'unit', ('C', 'write', 'statement'), (('({m}).pop({k}, None)', 'dict.pop'), ('_um_dict_remove(&({m}), {k});', '_um_dict_remove'), ('({m}).erase({k});', 'std::unordered_map::erase', 'unordered_map'), ('({m}).remove({k});', 'Map.remove', 'java.util.Map'), ('({m}).remove(&({k}));', 'HashMap::remove'), ('({m}).Remove({k});', 'Dictionary.Remove', 'System.Collections.Generic'))),
    ('dict.set', ('m', 'k', 'v'), 'unit', ('C', 'write', 'statement'), (('({m})[{k}] = {v}', 'dict.__setitem__'), ('_um_dict_set(&({m}), {k}, {v});', '_um_dict_set'), ('({m})[{k}] = {v};', 'std::unordered_map::insert_or_assign', 'unordered_map'), ('({m}).put({k}, {v});', 'Map.put', 'java.util.Map'), ('({m}).insert({k}, {v});', 'HashMap::insert'), ('({m})[{k}] = {v};', 'Dictionary.set_Item', 'System.Collections.Generic'))),
    ('encoding.base64_decode', ('s',), 'bytes', 'E', (('base64.b64decode({s})', 'base64.b64decode', 'base64'), ('_um_base64_decode({s})', '_um_base64_decode'), ('_um_base64_decode({s})', '_um_base64_decode'), ('java.util.Base64.getDecoder().decode({s})', 'Base64.getDecoder', 'java.util.Base64'), ('base64::engine::general_purpose::STANDARD.decode({s}).unwrap()', 'base64::decode', 'base64'), ('Convert.FromBase64String({s})', 'Convert.FromBase64String', 'System'))),
    ('encoding.base64_encode', ('b',), 'string', 'E', (('base64.b64encode({b}).decode("ascii")', 'base64.b64encode', 'base64'), ('_um_base64_encode({b})', '_um_base64_encode'), ('_um_base64_encode({b})', '_um_base64_encode'), ('java.util.Base64.getEncoder().encodeToString({b})', 'Base64.getEncoder', 'java.util.Base64'), ('base64::engine::general_purpose::STANDARD.encode(&({b}))', 'base64::encode', 'base64'), ('Convert.ToBase64String({b})', 'Convert.ToBase64String', 'System'))),
    ('encoding.json_parse', ('s',), 'json', 'E', (('json.loads({s})', 'json.loads', 'json'), ('json_tokener_parse({s})', 'json_tokener_parse', 'json-c/json.h'), ('nlohmann::json::parse({s})', 'nlohmann::json::parse', 'nlohmann/json.hpp'), ('new com.fasterxml.jackson.databind.ObjectMapper().readTree({s})', 'ObjectMapper.readTree', 'com.fasterxml.jackson.databind.ObjectMapper'), ('serde_json::from_str::<serde_json::Value>({s}).unwrap()', 'serde_json::from_str', 'serde_json'), ('System.Text.Json.JsonDocument.Parse({s})', 'JsonDocument.Parse', 'System.Text.Json'))),
    ('encoding.json_stringify', ('v',), 'string', 'E', (('json.dumps({v})', 'json.dumps', 'json'), ('json_object_to_json_string({v})', 'json_object_to_json_string', 'json-c/json.h'), ('({v}).dump()', 'nlohmann::json::dump', 'nlohmann/json.hpp'), ('new com.fasterxml.jackson.databind.ObjectMapper().writeValueAsString({v})', 'ObjectMapper.writeValueAsString', 'com.fasterxml.jackson.databind.ObjectMapper'), ('serde_json::to_string(&({v})).unwrap()', 'serde_json::to_string', 'serde_json'), ('System.Text.Json.JsonSerializer.Serialize({v})', 'JsonSerializer.Serialize', 'System.Text.Json'))),
    ('encoding.sha256_hex', ('b',), 'string', 'E', (('hashlib.sha256({b}).hexdigest()', 'hashlib.sha256', 'hashlib'), ('_um_sha256_hex({b})', 'SHA256', 'openssl/sha.h'), ('_um_sha256_hex({b})', 'SHA256', 'openssl/sha.h'), ('java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest({b}))', 'MessageDigest.getInstance', 'java.security.MessageDigest'), ('format!("{{:x}}", sha2::Sha256::digest(&({b})))', 'sha2::Sha256::digest', 'sha2'), ('Convert.ToHexString(System.Security.Cryptography.SHA256.HashData({b})).ToLowerInvariant()', 'SHA256.HashData', 'System.Security.Cryptography'))),
    ('io.eprintln', ('x',), 'unit', ('IO', 'io', 'statement'), (('print({x}, file=sys.stderr)', 'sys.stderr', 'sys'), ('fprintf(stderr, "%s\\n", {x});', 'fprintf', 'stdio.h'), ('std::cerr << ({x}) << "\\n";', 'std::cerr', 'iostream'), ('System.err.println({x});', 'System.err.println'), ('eprintln!("{{}}", {x});', 'eprintln!'), ('Console.Error.WriteLine({x});', 'Console.Error.WriteLine', 'System'))),
    ('io.file_exists', ('path',), 'bool', ('IO', 'io'), (('os.path.exists({path})', 'os.path.exists', 'os'), ('_um_file_exists({path})', '_um_file_exists', 'stdio.h'), ('std::filesystem::exists({path})', 'std::filesystem::exists', 'filesystem'), ('java.nio.file.Files.exists(java.nio.file.Path.of({path}))', 'Files.exists', 'java.nio.file'), ('std::path::Path::new(&({path})).exists()', 'Path::exists'), ('File.Exists({path})', 'File.Exists', 'System.IO'))),
    ('io.file_read_text', ('path',), 'string', ('IO', 'io'), (('open({path}, "r", encoding="utf-8").read()', 'open_read'), ('_um_file_read({path})', '_um_file_read', 'stdio.h'), ('_um_file_read({path})', '_um_file_read', 'fstream'), ('java.nio.file.Files.readString(java.nio.file.Path.of({path}))', 'Files.readString', 'java.nio.file'), ('std::fs::read_to_string({path}).unwrap()', 'std::fs::read_to_string'), ('File.ReadAllText({path})', 'File.ReadAllText', 'System.IO'))),
    ('io.file_remove', ('path',), 'unit', ('IO', 'io', 'statement'), (('os.remove({path})', 'os.remove', 'os'), ('remove({path});', 'remove', 'stdio.h'), ('std::filesystem::remove({path});', 'std::filesystem::remove', 'filesystem'), ('java.nio.file.Files.deleteIfExists(java.nio.file.Path.of({path}));', 'Files.deleteIfExists', 'java.nio.file'), ('std::fs::remove_file({path}).unwrap();', 'std::fs::remove_file'), ('File.Delete({path});', 'File.Delete', 'System.IO'))),
    ('io.file_rename', ('src', 'dst'), 'unit', ('IO', 'io', 'statement'), (('os.replace({src}, {dst})', ('os.replace', 'os.rename'), 'os'), ('rename({src}, {dst});', 'rename', 'stdio.h'), ('std::filesystem::rename({src}, {dst});', 'std::filesystem::rename', 'filesystem'), ('java.nio.file.Files.move(java.nio.file.Path.of({src}), java.nio.file.Path.of({dst}));', 'Files.move', 'java.nio.file'), ('std::fs::rename({src}, {dst}).unwrap();', 'std::fs::rename'), ('File.Move({src}, {dst}, true);', 'File.Move', 'System.IO'))),
    ('io.file_write_text', ('path', 'content'), 'unit', ('IO', 'io', 'statement'), (('open({path}, "w", encoding="utf-8").write({content})', 'open_write'), ('_um_file_write({path}, {content});', '_um_file_write', 'stdio.h'), ('_um_file_write({path}, {content});', '_um_file_write', 'fstream'), ('java.nio.file.Files.writeString(java.nio.file.Path.of({path}), {content});', 'Files.writeString', 'java.nio.file'), ('std::fs::write({path}, {content}).unwrap();', 'std::fs::write'), ('File.WriteAllText({path}, {content});', 'File.WriteAllText', 'System.IO'))),
    ('io.println', ('x',), 'unit', ('IO', 'io', 'statement'), (('print({x})', 'print'), ('printf("%s\\n", {x});', 'printf', 'stdio.h'), ('std::cout << ({x}) << "\\n";', 'std::cout', 'iostream'), ('System.out.println({x});', 'System.out.println'), ('println!("{{}}", {x});', 'println!'), ('Console.WriteLine({x});', 'Console.WriteLine', 'System'))),
    ('list.bisect_left', ('xs', 'val'), 'i64', 'C', (('bisect.bisect_left({xs}, {val})', 'bisect.bisect_left', 'bisect'), ('_um_bisect_left({xs}, {val})', '_um_bisect_left'), ('static_cast<int64_t>(std::lower_bound(({xs}).begin(), ({xs}).end(), {val}) - ({xs}).begin())', 'std::lower_bound', 'algorithm'), ('_umBisectLeft({xs}, {val})', '_umBisectLeft'), ('({xs}).partition_point(|x| x < &({val})) as i64', 'slice::partition_point'), ('_UmBisectLeft({xs}, {val})', '_UmBisectLeft'))),
    ('list.bisect_right', ('xs', 'val'), 'i64', 'C', (('bisect.bisect_right({xs}, {val})', 'bisect.bisect_right', 'bisect'), ('_um_bisect_right({xs}, {val})', '_um_bisect_right'), ('static_cast<int64_t>(std::upper_bound(({xs}).begin(), ({xs}).end(), {val}) - ({xs}).begin())', 'std::upper_bound', 'algorithm'), ('_umBisectRight({xs}, {val})', '_umBisectRight'), ('({xs}).partition_point(|x| x <= &({val})) as i64', 'slice::partition_point_right'), ('_UmBisectRight({xs}, {val})', '_UmBisectRight'))),
    ('list.clear', ('xs',), 'unit', ('C', 'write', 'statement'), (('({xs}).clear()', 'list.clear'), ('({xs}).len = 0;', '_um_list_clear'), ('({xs}).clear();', 'std::vector::clear', 'vector'), ('({xs}).clear();', 'List.clear', 'java.util.List'), ('({xs}).clear();', 'Vec::clear'), ('({xs}).Clear();', 'List.Clear', 'System.Collections.Generic'))),
    ('list.contains', ('xs', 'val'), 'bool', 'C', (('({val} in {xs})', 'list.__contains__'), ('_um_list_contains({xs}, {val})', '_um_list_contains'), ('(std::find(({xs}).begin(), ({xs}).end(), {val}) != ({xs}).end())', 'std::find', 'algorithm'), ('({xs}).contains({val})', 'List.contains', 'java.util.List'), ('({xs}).contains(&({val}))', 'slice::contains'), ('({xs}).Contains({val})', 'List.Contains', 'System.Collections.Generic'))),
    ('list.len', ('xs',), 'i64', 'C', (('len({xs})', 'list.len'), ('({xs}).len', 'list.len'), ('static_cast<int64_t>(({xs}).size())', 'std::vector::size', 'vector'), ('(long)({xs}).size()', 'List.size', 'java.util.List'), ('({xs}).len() as i64', 'Vec::len'), ('(long)({xs}).Count', 'List.Count', 'System.Collections.Generic'))),
    ('list.pop', ('xs',), 'any', ('C', 'write'), (('({xs}).pop()', 'list.pop'), ('_um_list_pop(&({xs}))', '_um_list_pop'), ('_um_vec_pop({xs})', 'std::vector::pop_back', 'vector'), ('({xs}).remove(({xs}).size() - 1)', 'List.remove', 'java.util.List'), ('({xs}).pop().unwrap()', 'Vec::pop'), ('_UmListPop({xs})', 'List.RemoveAt', 'System.Collections.Generic'))),
    ('list.push', ('xs', 'val'), 'unit', ('C', 'write', 'statement'), (('({xs}).append({val})', 'list.append'), ('_um_list_push(&({xs}), {val});', '_um_list_push'), ('({xs}).push_back({val});', 'std::vector::push_back', 'vector'), ('({xs}).add({val});', 'List.add', 'java.util.List'), ('({xs}).push({val});', 'Vec::push'), ('({xs}).Add({val});', 'List.Add', 'System.Collections.Generic'))),
    ('list.reverse', ('xs',), 'unit', ('C', 'write', 'statement'), (('({xs}).reverse()', 'list.reverse'), ('_um_list_reverse(&({xs}));', '_um_list_reverse'), ('std::reverse(({xs}).begin(), ({xs}).end());', 'std::reverse', 'algorithm'), ('java.util.Collections.reverse({xs});', 'Collections.reverse', 'java.util.Collections'), ('({xs}).reverse();', 'slice::reverse'), ('({xs}).Reverse();', 'List.Reverse', 'System.Collections.Generic'))),
    ('list.sort', ('xs',), 'unit', ('C', 'write', 'statement'), (('({xs}).sort()', 'list.sort'), ('_um_list_sort(&({xs}));', 'qsort', 'stdlib.h'), ('std::sort(({xs}).begin(), ({xs}).end());', 'std::sort', 'algorithm'), ('java.util.Collections.sort({xs});', 'Collections.sort', 'java.util.Collections'), ('({xs}).sort();', 'slice::sort'), ('({xs}).Sort();', 'List.Sort', 'System.Collections.Generic'))),
    ('list.sum', ('xs',), 'i64', 'C', (('sum({xs})', 'sum'), ('_um_list_sum({xs})', '_um_list_sum'), ('std::accumulate(({xs}).begin(), ({xs}).end(), int64_t{{0}})', 'std::accumulate', 'numeric'), ('({xs}).stream().mapToLong(Long::longValue).sum()', 'Stream.sum'), ('({xs}).iter().copied().sum::<i64>()', 'Iterator::sum'), ('({xs}).Sum()', 'Enumerable.Sum', 'System.Linq'))),
    ('math.f64.abs', ('x',), 'f64', 'F', (('math.fabs({x})', 'math.fabs', 'math'), ('fabs({x})', 'fabs', 'math.h'), ('std::fabs({x})', ('std::fabs', 'fabs'), 'cmath'), ('Math.abs({x})', 'Math.abs', 'java.lang.Math'), ('({x}).abs()', ('f64::abs', 'abs')), ('Math.Abs({x})', 'Math.Abs', 'System'))),
    ('math.f64.acos', ('x',), 'f64', 'F', (('math.acos({x})', 'math.acos', 'math'), ('acos({x})', 'acos', 'math.h'), ('std::acos({x})', ('std::acos', 'acos'), 'cmath'), ('Math.acos({x})', 'Math.acos', 'java.lang.Math'), ('({x}).acos()', ('f64::acos', 'acos')), ('Math.Acos({x})', 'Math.Acos', 'System'))),
    ('math.f64.acosh', ('x',), 'f64', 'F', (('math.acosh({x})', 'math.acosh', 'math'), ('acosh({x})', 'acosh', 'math.h'), ('std::acosh({x})', ('std::acosh', 'acosh'), 'cmath'), ('Math.log(({x}) + Math.sqrt(({x}) * ({x}) - 1.0))', 'acosh', 'java.lang.Math'), ('({x}).acosh()', ('f64::acosh', 'acosh')), ('Math.Acosh({x})', 'Math.Acosh', 'System'))),
    ('math.f64.asin', ('x',), 'f64', 'F', (('math.asin({x})', 'math.asin', 'math'), ('asin({x})', 'asin', 'math.h'), ('std::asin({x})', ('std::asin', 'asin'), 'cmath'), ('Math.asin({x})', 'Math.asin', 'java.lang.Math'), ('({x}).asin()', ('f64::asin', 'asin')), ('Math.Asin({x})', 'Math.Asin', 'System'))),
    ('math.f64.asinh', ('x',), 'f64', 'F', (('math.asinh({x})', 'math.asinh', 'math'), ('asinh({x})', 'asinh', 'math.h'), ('std::asinh({x})', ('std::asinh', 'asinh'), 'cmath'), ('Math.log(({x}) + Math.sqrt(({x}) * ({x}) + 1.0))', 'asinh', 'java.lang.Math'), ('({x}).asinh()', ('f64::asinh', 'asinh')), ('Math.Asinh({x})', 'Math.Asinh', 'System'))),
    ('math.f64.atan', ('x',), 'f64', 'F', (('math.atan({x})', 'math.atan', 'math'), ('atan({x})', 'atan', 'math.h'), ('std::atan({x})', ('std::atan', 'atan'), 'cmath'), ('Math.atan({x})', 'Math.atan', 'java.lang.Math'), ('({x}).atan()', ('f64::atan', 'atan')), ('Math.Atan({x})', 'Math.Atan', 'System'))),
    ('math.f64.atan2', ('a', 'b'), 'f64', 'F', (('math.atan2({a}, {b})', 'math.atan2', 'math'), ('atan2({a}, {b})', 'atan2', 'math.h'), ('std::atan2({a}, {b})', ('std::atan2', 'atan2'), 'cmath'), ('Math.atan2({a}, {b})', 'Math.atan2', 'java.lang.Math'), ('({a}).atan2({b})', 'f64::atan2'), ('Math.Atan2({a}, {b})', 'Math.Atan2', 'System'))),
    ('math.f64.atanh', ('x',), 'f64', 'F', (('math.atanh({x})', 'math.atanh', 'math'), ('atanh({x})', 'atanh', 'math.h'), ('std::atanh({x})', ('std::atanh', 'atanh'), 'cmath'), ('(0.5 * Math.log((1.0 + ({x})) / (1.0 - ({x}))))', 'atanh', 'java.lang.Math'), ('({x}).atanh()', ('f64::atanh', 'atanh')), ('Math.Atanh({x})', 'Math.Atanh', 'System'))),
    ('math.f64.cbrt', ('x',), 'f64', 'F', (('math.cbrt({x})', 'math.cbrt', 'math'), ('cbrt({x})', 'cbrt', 'math.h'), ('std::cbrt({x})', ('std::cbrt', 'cbrt'), 'cmath'), ('Math.cbrt({x})', 'Math.cbrt', 'java.lang.Math'), ('({x}).cbrt()', ('f64::cbrt', 'cbrt')), ('Math.Cbrt({x})', 'Math.Cbrt', 'System'))),
    ('math.f64.ceil', ('x',), 'f64', 'F', (('math.ceil({x})', 'math.ceil', 'math'), ('ceil({x})', 'ceil', 'math.h'), ('std::ceil({x})', ('std::ceil', 'ceil'), 'cmath'), ('Math.ceil({x})', 'Math.ceil', 'java.lang.Math'), ('({x}).ceil()', ('f64::ceil', 'ceil')), ('Math.Ceiling({x})', 'Math.Ceiling', 'System'))),
    ('math.f64.clamp', ('x', 'lo', 'hi'), 'f64', 'F', (('max({lo}, min({hi}, {x}))', 'clamp_f64'), ('fmax({lo}, fmin({hi}, {x}))', 'fclamp', 'math.h'), ('std::clamp({x}, {lo}, {hi})', 'std::clamp', 'algorithm'), ('Math.max({lo}, Math.min({hi}, {x}))', 'Math.clamp', 'java.lang.Math'), ('({x}).clamp({lo}, {hi})', 'f64::clamp'), ('Math.Clamp({x}, {lo}, {hi})', 'Math.Clamp', 'System'))),
    ('math.f64.copysign', ('a', 'b'), 'f64', 'F', (('math.copysign({a}, {b})', 'math.copysign', 'math'), ('copysign({a}, {b})', 'copysign', 'math.h'), ('std::copysign({a}, {b})', ('std::copysign', 'copysign'), 'cmath'), ('Math.copySign({a}, {b})', 'Math.copySign', 'java.lang.Math'), ('({a}).copysign({b})', 'f64::copysign'), ('Math.CopySign({a}, {b})', 'Math.CopySign', 'System'))),
    ('math.f64.cos', ('x',), 'f64', 'F', (('math.cos({x})', 'math.cos', 'math'), ('cos({x})', 'cos', 'math.h'), ('std::cos({x})', ('std::cos', 'cos'), 'cmath'), ('Math.cos({x})', 'Math.cos', 'java.lang.Math'), ('({x}).cos()', ('f64::cos', 'cos')), ('Math.Cos({x})', 'Math.Cos', 'System'))),
    ('math.f64.cosh', ('x',), 'f64', 'F', (('math.cosh({x})', 'math.cosh', 'math'), ('cosh({x})', 'cosh', 'math.h'), ('std::cosh({x})', ('std::cosh', 'cosh'), 'cmath'), ('Math.cosh({x})', 'Math.cosh', 'java.lang.Math'), ('({x}).cosh()', ('f64::cosh', 'cosh')), ('Math.Cosh({x})', 'Math.Cosh', 'System'))),
    ('math.f64.degrees', ('x',), 'f64', 'F', (('math.degrees({x})', 'math.degrees', 'math'), ('(({x}) * (180.0 / 3.14159265358979323846))', 'degrees', 'math.h'), ('(({x}) * (180.0 / 3.14159265358979323846))', 'degrees', 'cmath'), ('Math.toDegrees({x})', 'Math.toDegrees', 'java.lang.Math'), ('({x}).to_degrees()', 'f64::to_degrees'), ('double.RadiansToDegrees({x})', 'double.RadiansToDegrees', 'System'))),
    ('math.f64.e', (), 'f64', 'F', (('math.e', 'math.e', 'math'), ('2.71828182845904523536', 'M_E', 'math.h'), ('2.71828182845904523536', 'std::numbers::e', 'cmath'), ('Math.E', 'Math.E', 'java.lang.Math'), ('std::f64::consts::E', 'std::f64::consts::E'), ('Math.E', 'Math.E', 'System'))),
    ('math.f64.exp', ('x',), 'f64', 'F', (('math.exp({x})', 'math.exp', 'math'), ('exp({x})', 'exp', 'math.h'), ('std::exp({x})', ('std::exp', 'exp'), 'cmath'), ('Math.exp({x})', 'Math.exp', 'java.lang.Math'), ('({x}).exp()', ('f64::exp', 'exp')), ('Math.Exp({x})', 'Math.Exp', 'System'))),
    ('math.f64.expm1', ('x',), 'f64', 'F', (('math.expm1({x})', 'math.expm1', 'math'), ('expm1({x})', 'expm1', 'math.h'), ('std::expm1({x})', ('std::expm1', 'expm1'), 'cmath'), ('Math.expm1({x})', 'Math.expm1', 'java.lang.Math'), ('({x}).exp_m1()', ('f64::exp_m1', 'exp_m1')), ('(Math.Exp({x}) - 1.0)', 'expm1', 'System'))),
    ('math.f64.floor', ('x',), 'f64', 'F', (('math.floor({x})', 'math.floor', 'math'), ('floor({x})', 'floor', 'math.h'), ('std::floor({x})', ('std::floor', 'floor'), 'cmath'), ('Math.floor({x})', 'Math.floor', 'java.lang.Math'), ('({x}).floor()', ('f64::floor', 'floor')), ('Math.Floor({x})', 'Math.Floor', 'System'))),
    ('math.f64.fma', ('a', 'b', 'c'), 'f64', 'F', (('math.fma({a}, {b}, {c})', 'math.fma', 'math'), ('fma({a}, {b}, {c})', 'fma', 'math.h'), ('std::fma({a}, {b}, {c})', 'std::fma', 'cmath'), ('Math.fma({a}, {b}, {c})', 'Math.fma', 'java.lang.Math'), ('({a}).mul_add({b}, {c})', 'f64::mul_add'), ('Math.FusedMultiplyAdd({a}, {b}, {c})', 'Math.FusedMultiplyAdd', 'System'))),
    ('math.f64.fmod', ('a', 'b'), 'f64', 'F', (('math.fmod({a}, {b})', 'math.fmod', 'math'), ('fmod({a}, {b})', 'fmod', 'math.h'), ('std::fmod({a}, {b})', ('std::fmod', 'fmod'), 'cmath'), ('Math.IEEEremainder({a}, {b})', 'Math.IEEEremainder', 'java.lang.Math'), ('(({a}) % ({b}))', 'rem_f64'), ('Math.IEEERemainder({a}, {b})', 'Math.IEEERemainder', 'System'))),
    ('math.f64.hypot', ('a', 'b'), 'f64', 'F', (('math.hypot({a}, {b})', 'math.hypot', 'math'), ('hypot({a}, {b})', 'hypot', 'math.h'), ('std::hypot({a}, {b})', ('std::hypot', 'hypot'), 'cmath'), ('Math.hypot({a}, {b})', 'Math.hypot', 'java.lang.Math'), ('({a}).hypot({b})', 'f64::hypot'), ('double.Hypot({a}, {b})', 'double.Hypot', 'System'))),
    ('math.f64.inf', (), 'f64', 'F', (('math.inf', 'math.inf', 'math'), ('((double)INFINITY)', 'INFINITY', 'math.h'), ('std::numeric_limits<double>::infinity()', 'infinity', 'limits'), ('Double.POSITIVE_INFINITY', 'Double.POSITIVE_INFINITY'), ('f64::INFINITY', 'f64::INFINITY'), ('double.PositiveInfinity', 'double.PositiveInfinity', 'System'))),
    ('math.f64.is_finite', ('x',), 'bool', 'FC', (('math.isfinite({x})', 'math.isfinite', 'math'), ('isfinite({x})', 'isfinite', 'math.h'), ('std::isfinite({x})', ('std::isfinite', 'isfinite'), 'cmath'), ('Double.isFinite({x})', 'Double.isFinite', 'java.lang.Math'), ('({x}).is_finite()', ('f64::is_finite', 'is_finite')), ('double.IsFinite({x})', 'double.IsFinite', 'System'))),
    ('math.f64.is_infinite', ('x',), 'bool', 'FC', (('math.isinf({x})', 'math.isinf', 'math'), ('isinf({x})', 'isinf', 'math.h'), ('std::isinf({x})', ('std::isinf', 'isinf'), 'cmath'), ('Double.isInfinite({x})', 'Double.isInfinite', 'java.lang.Math'), ('({x}).is_infinite()', ('f64::is_infinite', 'is_infinite')), ('double.IsInfinity({x})', 'double.IsInfinity', 'System'))),
    ('math.f64.is_nan', ('x',), 'bool', 'FC', (('math.isnan({x})', 'math.isnan', 'math'), ('isnan({x})', 'isnan', 'math.h'), ('std::isnan({x})', ('std::isnan', 'isnan'), 'cmath'), ('Double.isNaN({x})', 'Double.isNaN', 'java.lang.Math'), ('({x}).is_nan()', ('f64::is_nan', 'is_nan')), ('double.IsNaN({x})', 'double.IsNaN', 'System'))),
    ('math.f64.ln', ('x',), 'f64', 'F', (('math.log({x})', 'math.log', 'math'), ('log({x})', 'log', 'math.h'), ('std::log({x})', ('std::log', 'log'), 'cmath'), ('Math.log({x})', 'Math.log', 'java.lang.Math'), ('({x}).ln()', ('f64::ln', 'ln')), ('Math.Log({x})', 'Math.Log', 'System'))),
    ('math.f64.log10', ('x',), 'f64', 'F', (('math.log10({x})', 'math.log10', 'math'), ('log10({x})', 'log10', 'math.h'), ('std::log10({x})', ('std::log10', 'log10'), 'cmath'), ('Math.log10({x})', 'Math.log10', 'java.lang.Math'), ('({x}).log10()', ('f64::log10', 'log10')), ('Math.Log10({x})', 'Math.Log10', 'System'))),
    ('math.f64.log1p', ('x',), 'f64', 'F', (('math.log1p({x})', 'math.log1p', 'math'), ('log1p({x})', 'log1p', 'math.h'), ('std::log1p({x})', ('std::log1p', 'log1p'), 'cmath'), ('Math.log1p({x})', 'Math.log1p', 'java.lang.Math'), ('({x}).ln_1p()', ('f64::ln_1p', 'ln_1p')), ('Math.Log(1.0 + ({x}))', 'log1p', 'System'))),
    ('math.f64.log2', ('x',), 'f64', 'F', (('math.log2({x})', 'math.log2', 'math'), ('log2({x})', 'log2', 'math.h'), ('std::log2({x})', ('std::log2', 'log2'), 'cmath'), ('(Math.log({x}) / Math.log(2.0))', 'log2', 'java.lang.Math'), ('({x}).log2()', ('f64::log2', 'log2')), ('Math.Log2({x})', 'Math.Log2', 'System'))),
    ('math.f64.max', ('a', 'b'), 'f64', 'F', (('max({a}, {b})', 'max'), ('fmax({a}, {b})', 'fmax', 'math.h'), ('std::fmax({a}, {b})', ('std::fmax', 'fmax'), 'cmath'), ('Math.max({a}, {b})', 'Math.max', 'java.lang.Math'), ('({a}).max({b})', 'f64::max'), ('Math.Max({a}, {b})', 'Math.Max', 'System'))),
    ('math.f64.min', ('a', 'b'), 'f64', 'F', (('min({a}, {b})', 'min'), ('fmin({a}, {b})', 'fmin', 'math.h'), ('std::fmin({a}, {b})', ('std::fmin', 'fmin'), 'cmath'), ('Math.min({a}, {b})', 'Math.min', 'java.lang.Math'), ('({a}).min({b})', 'f64::min'), ('Math.Min({a}, {b})', 'Math.Min', 'System'))),
    ('math.f64.nan', (), 'f64', 'F', (('math.nan', 'math.nan', 'math'), ('((double)NAN)', 'NAN', 'math.h'), ('std::numeric_limits<double>::quiet_NaN()', 'quiet_NaN', 'limits'), ('Double.NaN', 'Double.NaN'), ('f64::NAN', 'f64::NAN'), ('double.NaN', 'double.NaN', 'System'))),
    ('math.f64.pi', (), 'f64', 'F', (('math.pi', 'math.pi', 'math'), ('3.14159265358979323846', 'M_PI', 'math.h'), ('3.14159265358979323846', 'std::numbers::pi', 'cmath'), ('Math.PI', 'Math.PI', 'java.lang.Math'), ('std::f64::consts::PI', 'std::f64::consts::PI'), ('Math.PI', 'Math.PI', 'System'))),
    ('math.f64.pow', ('a', 'b'), 'f64', 'F', (('math.pow({a}, {b})', 'math.pow', 'math'), ('pow({a}, {b})', 'pow', 'math.h'), ('std::pow({a}, {b})', ('std::pow', 'pow'), 'cmath'), ('Math.pow({a}, {b})', 'Math.pow', 'java.lang.Math'), ('({a}).powf({b})', 'f64::powf'), ('Math.Pow({a}, {b})', 'Math.Pow', 'System'))),
    ('math.f64.radians', ('x',), 'f64', 'F', (('math.radians({x})', 'math.radians', 'math'), ('(({x}) * (3.14159265358979323846 / 180.0))', 'radians', 'math.h'), ('(({x}) * (3.14159265358979323846 / 180.0))', 'radians', 'cmath'), ('Math.toRadians({x})', 'Math.toRadians', 'java.lang.Math'), ('({x}).to_radians()', 'f64::to_radians'), ('double.DegreesToRadians({x})', 'double.DegreesToRadians', 'System'))),
    ('math.f64.round', ('x',), 'f64', 'F', (('round({x})', 'round'), ('round({x})', 'round', 'math.h'), ('std::round({x})', ('std::round', 'round'), 'cmath'), ('Math.rint({x})', 'Math.rint', 'java.lang.Math'), ('({x}).round()', ('f64::round', 'round')), ('Math.Round({x})', 'Math.Round', 'System'))),
    ('math.f64.sin', ('x',), 'f64', 'F', (('math.sin({x})', 'math.sin', 'math'), ('sin({x})', 'sin', 'math.h'), ('std::sin({x})', ('std::sin', 'sin'), 'cmath'), ('Math.sin({x})', 'Math.sin', 'java.lang.Math'), ('({x}).sin()', ('f64::sin', 'sin')), ('Math.Sin({x})', 'Math.Sin', 'System'))),
    ('math.f64.sinh', ('x',), 'f64', 'F', (('math.sinh({x})', 'math.sinh', 'math'), ('sinh({x})', 'sinh', 'math.h'), ('std::sinh({x})', ('std::sinh', 'sinh'), 'cmath'), ('Math.sinh({x})', 'Math.sinh', 'java.lang.Math'), ('({x}).sinh()', ('f64::sinh', 'sinh')), ('Math.Sinh({x})', 'Math.Sinh', 'System'))),
    ('math.f64.sqrt', ('x',), 'f64', 'F', (('math.sqrt({x})', 'math.sqrt', 'math'), ('sqrt({x})', 'sqrt', 'math.h'), ('std::sqrt({x})', ('std::sqrt', 'sqrt'), 'cmath'), ('Math.sqrt({x})', 'Math.sqrt', 'java.lang.Math'), ('({x}).sqrt()', ('f64::sqrt', 'sqrt')), ('Math.Sqrt({x})', 'Math.Sqrt', 'System'))),
    ('math.f64.tan', ('x',), 'f64', 'F', (('math.tan({x})', 'math.tan', 'math'), ('tan({x})', 'tan', 'math.h'), ('std::tan({x})', ('std::tan', 'tan'), 'cmath'), ('Math.tan({x})', 'Math.tan', 'java.lang.Math'), ('({x}).tan()', ('f64::tan', 'tan')), ('Math.Tan({x})', 'Math.Tan', 'System'))),
    ('math.f64.tanh', ('x',), 'f64', 'F', (('math.tanh({x})', 'math.tanh', 'math'), ('tanh({x})', 'tanh', 'math.h'), ('std::tanh({x})', ('std::tanh', 'tanh'), 'cmath'), ('Math.tanh({x})', 'Math.tanh', 'java.lang.Math'), ('({x}).tanh()', ('f64::tanh', 'tanh')), ('Math.Tanh({x})', 'Math.Tanh', 'System'))),
    ('math.f64.tau', (), 'f64', 'F', (('math.tau', 'math.tau', 'math'), ('6.28318530717958647692', 'M_TAU', 'math.h'), ('6.28318530717958647692', 'M_TAU', 'cmath'), ('(2.0 * Math.PI)', 'Math.TAU', 'java.lang.Math'), ('std::f64::consts::TAU', 'std::f64::consts::TAU'), ('Math.Tau', 'Math.Tau', 'System'))),
    ('math.f64.trunc', ('x',), 'f64', 'F', (('math.trunc({x})', 'math.trunc', 'math'), ('trunc({x})', 'trunc', 'math.h'), ('std::trunc({x})', ('std::trunc', 'trunc'), 'cmath'), ('(({x}) >= 0.0 ? Math.floor({x}) : Math.ceil({x}))', 'trunc', 'java.lang.Math'), ('({x}).trunc()', ('f64::trunc', 'trunc')), ('Math.Truncate({x})', 'Math.Truncate', 'System'))),
    ('math.int.abs', ('x',), 'i64', 'I', (('abs({x})', 'abs'), ('llabs({x})', 'llabs', 'stdlib.h'), ('std::llabs({x})', ('std::llabs', 'std::abs'), 'cstdlib'), ('Math.abs({x})', 'Math.abs', 'java.lang.Math'), ('({x}).abs()', 'i64::abs'), ('Math.Abs({x})', 'Math.Abs', 'System'))),
    ('math.int.clamp', ('x', 'lo', 'hi'), 'i64', 'I', (('max({lo}, min({hi}, {x}))', 'clamp_i64'), ('(({x}) < ({lo}) ? ({lo}) : (({x}) > ({hi}) ? ({hi}) : ({x})))', 'clamp_i64'), ('std::clamp({x}, {lo}, {hi})', 'std::clamp', 'algorithm'), ('Math.max({lo}, Math.min({hi}, {x}))', 'Math.clamp', 'java.lang.Math'), ('({x}).clamp({lo}, {hi})', 'i64::clamp'), ('Math.Clamp({x}, {lo}, {hi})', 'Math.Clamp', 'System'))),
    ('math.int.divmod', ('a', 'b'), 'tuple_i64_i64', 'I', (('divmod({a}, {b})', 'divmod'), ('lldiv({a}, {b})', 'lldiv', 'stdlib.h'), ('std::lldiv({a}, {b})', 'std::lldiv', 'cstdlib'), ('new long[]{{Math.floorDiv({a}, {b}), Math.floorMod({a}, {b})}}', 'Math.floorDiv'), ('(({a}).div_euclid({b}), ({a}).rem_euclid({b}))', 'i64::div_euclid'), ('Math.DivRem({a}, {b})', 'Math.DivRem', 'System'))),
    ('math.int.gcd', ('a', 'b'), 'i64', 'I', (('math.gcd({a}, {b})', 'math.gcd', 'math'), ('_um_gcd({a}, {b})', '_um_gcd'), ('std::gcd({a}, {b})', 'std::gcd', 'numeric'), ('_umGcd({a}, {b})', '_umGcd'), ('_um_gcd({a}, {b})', '_um_gcd'), ('_UmGcd({a}, {b})', '_UmGcd'))),
    ('math.int.isqrt', ('x',), 'i64', 'I', (('math.isqrt({x})', 'math.isqrt', 'math'), ('_um_isqrt({x})', '_um_isqrt'), ('_um_isqrt({x})', '_um_isqrt'), ('_umIsqrt({x})', '_umIsqrt'), ('({x}).isqrt()', 'i64::isqrt'), ('_UmIsqrt({x})', '_UmIsqrt'))),
    ('math.int.lcm', ('a', 'b'), 'i64', 'I', (('math.lcm({a}, {b})', 'math.lcm', 'math'), ('_um_lcm({a}, {b})', '_um_lcm'), ('std::lcm({a}, {b})', 'std::lcm', 'numeric'), ('_umLcm({a}, {b})', '_umLcm'), ('_um_lcm({a}, {b})', '_um_lcm'), ('_UmLcm({a}, {b})', '_UmLcm'))),
    ('math.int.max', ('a', 'b'), 'i64', 'I', (('max({a}, {b})', 'max'), ('(({a}) > ({b}) ? ({a}) : ({b}))', 'max_i64'), ('std::max({a}, {b})', 'std::max', 'algorithm'), ('Math.max({a}, {b})', 'Math.max', 'java.lang.Math'), ('({a}).max({b})', 'std::cmp::max'), ('Math.Max({a}, {b})', 'Math.Max', 'System'))),
    ('math.int.min', ('a', 'b'), 'i64', 'I', (('min({a}, {b})', 'min'), ('(({a}) < ({b}) ? ({a}) : ({b}))', 'min_i64'), ('std::min({a}, {b})', 'std::min', 'algorithm'), ('Math.min({a}, {b})', 'Math.min', 'java.lang.Math'), ('({a}).min({b})', 'std::cmp::min'), ('Math.Min({a}, {b})', 'Math.Min', 'System'))),
    ('math.int.pow_mod', ('base', 'exp', 'mod'), 'i64', 'I', (('pow({base}, {exp}, {mod})', 'pow'), ('_um_pow_mod({base}, {exp}, {mod})', '_um_pow_mod'), ('_um_pow_mod({base}, {exp}, {mod})', '_um_pow_mod'), ('BigInteger.valueOf({base}).modPow(BigInteger.valueOf({exp}), BigInteger.valueOf({mod})).longValue()', 'BigInteger.modPow', 'java.math.BigInteger'), ('_um_pow_mod({base}, {exp}, {mod})', '_um_pow_mod'), ('(long)BigInteger.ModPow({base}, {exp}, {mod})', 'BigInteger.ModPow', 'System.Numerics'))),
    ('math.int.sign', ('x',), 'i64', 'I', (('(1 if ({x}) > 0 else (-1 if ({x}) < 0 else 0))', 'sign'), ('((({x}) > 0) - (({x}) < 0))', 'sign_i64'), ('((({x}) > 0) - (({x}) < 0))', 'sign_i64'), ('(long)Long.signum({x})', 'Long.signum'), ('({x}).signum()', 'i64::signum'), ('(long)Math.Sign({x})', 'Math.Sign', 'System'))),
    ('path.basename', ('p',), 'string', 'P', (('os.path.basename({p})', 'os.path.basename', 'os'), ('_um_path_basename({p})', '_um_path_basename'), ('std::filesystem::path({p}).filename().string()', 'filesystem::path::filename', 'filesystem'), ('java.nio.file.Path.of({p}).getFileName().toString()', 'Path.getFileName', 'java.nio.file'), ('std::path::Path::new(&({p})).file_name().unwrap_or_default().to_string_lossy().into_owned()', 'Path::file_name'), ('Path.GetFileName({p})', 'Path.GetFileName', 'System.IO'))),
    ('path.dirname', ('p',), 'string', 'P', (('os.path.dirname({p})', 'os.path.dirname', 'os'), ('_um_path_dirname({p})', '_um_path_dirname'), ('std::filesystem::path({p}).parent_path().string()', 'filesystem::path::parent_path', 'filesystem'), ('String.valueOf(java.nio.file.Path.of({p}).getParent())', 'Path.getParent', 'java.nio.file'), ('std::path::Path::new(&({p})).parent().map(|x| x.to_string_lossy().into_owned()).unwrap_or_default()', 'Path::parent'), ('(Path.GetDirectoryName({p}) ?? "")', 'Path.GetDirectoryName', 'System.IO'))),
    ('path.ext', ('p',), 'string', 'P', (('os.path.splitext({p})[1]', 'os.path.splitext', 'os'), ('_um_path_ext({p})', '_um_path_ext'), ('std::filesystem::path({p}).extension().string()', 'filesystem::path::extension', 'filesystem'), ('_umPathExt({p})', '_umPathExt'), ('std::path::Path::new(&({p})).extension().map(|x| format!(".{{}}", x.to_string_lossy())).unwrap_or_default()', 'Path::extension'), ('Path.GetExtension({p})', 'Path.GetExtension', 'System.IO'))),
    ('path.join', ('a', 'b'), 'string', 'P', (('os.path.join({a}, {b})', 'os.path.join', 'os'), ('_um_path_join({a}, {b})', '_um_path_join'), ('(std::filesystem::path({a}) / ({b})).string()', 'filesystem::path::operator/', 'filesystem'), ('java.nio.file.Path.of({a}).resolve({b}).toString()', 'Path.resolve', 'java.nio.file'), ('std::path::Path::new(&({a})).join({b}).to_string_lossy().into_owned()', 'Path::join'), ('Path.Combine({a}, {b})', 'Path.Combine', 'System.IO'))),
    ('random.range_int', ('lo', 'hi'), 'i64', ('R', 'random'), (('random.randrange({lo}, {hi})', ('random.randrange', 'random.randint'), 'random'), ('(({lo}) + (int64_t)(rand() % (({hi}) - ({lo}))))', 'rand', 'stdlib.h'), ('std::uniform_int_distribution<int64_t>({lo}, ({hi}) - 1)(_um_rng)', 'std::uniform_int_distribution', 'random'), ('java.util.concurrent.ThreadLocalRandom.current().nextLong({lo}, {hi})', 'ThreadLocalRandom.nextLong', 'java.util.concurrent.ThreadLocalRandom'), ('rand::Rng::gen_range(&mut rand::thread_rng(), ({lo})..({hi}))', 'Rng::gen_range', 'rand'), ('Random.Shared.NextInt64({lo}, {hi})', 'Random.Shared.NextInt64', 'System'))),
    ('regex.replace', ('pattern', 'repl', 'text'), 'string', 'RE', (('re.sub({pattern}, {repl}, {text})', 're.sub', 're'), ('_um_regex_replace({pattern}, {repl}, {text})', '_um_regex_replace', 'regex.h'), ('std::regex_replace({text}, std::regex({pattern}), {repl})', 'std::regex_replace', 'regex'), ('java.util.regex.Pattern.compile({pattern}).matcher({text}).replaceAll({repl})', 'Matcher.replaceAll', 'java.util.regex.Pattern'), ('regex::Regex::new({pattern}).unwrap().replace_all({text}, {repl}).into_owned()', 'Regex::replace_all', 'regex'), ('System.Text.RegularExpressions.Regex.Replace({text}, {pattern}, {repl})', 'Regex.Replace', 'System.Text.RegularExpressions'))),
    ('regex.search', ('pattern', 'text'), 'bool', 'RE', (('(re.search({pattern}, {text}) is not None)', 're.search', 're'), ('_um_regex_search({pattern}, {text})', 'regexec', 'regex.h'), ('std::regex_search({text}, std::regex({pattern}))', 'std::regex_search', 'regex'), ('java.util.regex.Pattern.compile({pattern}).matcher({text}).find()', 'Pattern.compile', 'java.util.regex.Pattern'), ('regex::Regex::new({pattern}).unwrap().is_match({text})', 'Regex::is_match', 'regex'), ('System.Text.RegularExpressions.Regex.IsMatch({text}, {pattern})', 'Regex.IsMatch', 'System.Text.RegularExpressions'))),
    ('set.add', ('s', 'v'), 'unit', ('C', 'write', 'statement'), (('({s}).add({v})', 'set.add'), ('_um_set_add(&({s}), {v});', '_um_set_add'), ('({s}).insert({v});', 'std::unordered_set::insert', 'unordered_set'), ('({s}).add({v});', 'Set.add', 'java.util.Set'), ('({s}).insert({v});', 'HashSet::insert'), ('({s}).Add({v});', 'HashSet.Add', 'System.Collections.Generic'))),
    ('set.contains', ('s', 'v'), 'bool', 'C', (('({v} in {s})', 'set.__contains__'), ('_um_set_contains(&({s}), {v})', '_um_set_contains'), ('(({s}).find({v}) != ({s}).end())', 'std::unordered_set::contains', 'unordered_set'), ('({s}).contains({v})', 'Set.contains', 'java.util.Set'), ('({s}).contains(&({v}))', 'HashSet::contains'), ('({s}).Contains({v})', 'HashSet.Contains', 'System.Collections.Generic'))),
    ('set.remove', ('s', 'v'), 'unit', ('C', 'write', 'statement'), (('({s}).discard({v})', 'set.discard'), ('_um_set_remove(&({s}), {v});', '_um_set_remove'), ('({s}).erase({v});', 'std::unordered_set::erase', 'unordered_set'), ('({s}).remove({v});', 'Set.remove', 'java.util.Set'), ('({s}).remove(&({v}));', 'HashSet::remove'), ('({s}).Remove({v});', 'HashSet.Remove', 'System.Collections.Generic'))),
    ('string.char_at', ('s', 'i'), 'string', 'S', (('({s})[{i}]', 'str_char_at'), ('_um_str_char_at({s}, {i})', '_um_str_char_at'), ('std::string(1, ({s}).at(static_cast<size_t>({i})))', 'std::string::at', 'string'), ('String.valueOf(({s}).charAt((int)({i})))', 'String.charAt'), ('({s}).chars().nth(({i}) as usize).unwrap().to_string()', 'str::chars'), ('({s})[(int)({i})].ToString()', 'string.Chars'))),
    ('string.concat', ('a', 'b'), 'string', 'S', (('({a} + {b})', 'str.__add__'), ('_um_str_concat({a}, {b})', '_um_str_concat', 'string.h'), ('({a} + {b})', 'std::string::operator+', 'string'), ('({a} + {b})', 'String.concat'), ('format!("{{}}{{}}", {a}, {b})', 'format!'), ('({a} + {b})', 'string.Concat'))),
    ('string.contains', ('s', 'sub'), 'bool', 'S', (('({sub} in {s})', 'str.__contains__'), ('(strstr({s}, {sub}) != NULL)', 'strstr', 'string.h'), ('(({s}).find({sub}) != std::string::npos)', 'std::string::find', 'string'), ('({s}).contains({sub})', 'String.contains'), ('({s}).contains({sub})', 'str::contains'), ('({s}).Contains({sub}, StringComparison.Ordinal)', 'string.Contains', 'System'))),
    ('string.count', ('s', 'sub'), 'i64', 'S', (('({s}).count({sub})', 'str.count'), ('_um_str_count({s}, {sub})', '_um_str_count', 'string.h'), ('_um_str_count({s}, {sub})', '_um_str_count', 'string'), ('_umStrCount({s}, {sub})', '_umStrCount'), ('({s}).matches({sub}).count() as i64', 'str::matches'), ('_UmStrCount({s}, {sub})', '_UmStrCount'))),
    ('string.endswith', ('s', 'suffix'), 'bool', 'S', (('({s}).endswith({suffix})', 'str.endswith'), ('_um_str_endswith({s}, {suffix})', '_um_str_endswith', 'string.h'), ('({s}).ends_with({suffix})', 'std::string::ends_with', 'string'), ('({s}).endsWith({suffix})', 'String.endsWith'), ('({s}).ends_with({suffix})', 'str::ends_with'), ('({s}).EndsWith({suffix}, StringComparison.Ordinal)', 'string.EndsWith', 'System'))),
    ('string.find', ('s', 'sub'), 'i64', 'S', (('({s}).find({sub})', 'str.find'), ('_um_str_find({s}, {sub})', '_um_str_find', 'string.h'), ('_um_str_find({s}, {sub})', '_um_str_find', 'string'), ('(long)({s}).indexOf({sub})', 'String.indexOf'), ('({s}).find({sub}).map(|i| i as i64).unwrap_or(-1)', 'str::find'), ('(long)({s}).IndexOf({sub}, StringComparison.Ordinal)', 'string.IndexOf', 'System'))),
    ('string.format_hex', ('x',), 'string', 'S', (('format({x}, "x")', 'hex'), ('_um_format_hex({x})', '_um_format_hex', 'stdio.h'), ('_um_format_hex({x})', '_um_format_hex', 'sstream'), ('Long.toHexString({x})', 'Long.toHexString'), ('format!("{{:x}}", {x})', 'format_hex'), ('({x}).ToString("x")', 'ToString_hex'))),
    ('string.from_float', ('x',), 'string', 'S', (('str({x})', 'str_f64'), ('_um_f64_to_str({x})', '_um_f64_to_str', 'stdio.h'), ('std::to_string({x})', 'std::to_string_f64', 'string'), ('Double.toString({x})', 'Double.toString'), ('({x}).to_string()', 'f64::to_string'), ('({x}).ToString(System.Globalization.CultureInfo.InvariantCulture)', 'double.ToString', 'System.Globalization'))),
    ('string.from_int', ('x',), 'string', 'S', (('str({x})', 'str'), ('_um_i64_to_str({x})', '_um_i64_to_str', 'stdio.h'), ('std::to_string({x})', 'std::to_string', 'string'), ('Long.toString({x})', 'Long.toString'), ('({x}).to_string()', 'ToString::to_string'), ('({x}).ToString(System.Globalization.CultureInfo.InvariantCulture)', 'long.ToString', 'System.Globalization'))),
    ('string.is_alnum', ('s',), 'bool', 'S', (('({s}).isalnum()', 'str.isalnum'), ('_um_str_is_alnum({s})', '_um_str_is_alnum', 'ctype.h'), ('_um_str_is_alnum({s})', '_um_str_is_alnum', 'cctype'), ('(!({s}).isEmpty() && ({s}).chars().allMatch(Character::isLetterOrDigit))', 'Character.isLetterOrDigit'), ('(!({s}).is_empty() && ({s}).chars().all(|c| c.is_alphanumeric()))', 'char::is_alphanumeric'), ('({s}.Length > 0 && {s}.All(char.IsLetterOrDigit))', 'char.IsLetterOrDigit', 'System.Linq'))),
    ('string.is_alpha', ('s',), 'bool', 'S', (('({s}).isalpha()', 'str.isalpha'), ('_um_str_is_alpha({s})', '_um_str_is_alpha', 'ctype.h'), ('_um_str_is_alpha({s})', '_um_str_is_alpha', 'cctype'), ('(!({s}).isEmpty() && ({s}).chars().allMatch(Character::isLetter))', 'Character.isLetter'), ('(!({s}).is_empty() && ({s}).chars().all(|c| c.is_alphabetic()))', 'char::is_alphabetic'), ('({s}.Length > 0 && {s}.All(char.IsLetter))', 'char.IsLetter', 'System.Linq'))),
    ('string.is_digit', ('s',), 'bool', 'S', (('({s}).isdigit()', 'str.isdigit'), ('_um_str_is_digit({s})', '_um_str_is_digit', 'ctype.h'), ('_um_str_is_digit({s})', '_um_str_is_digit', 'cctype'), ('(!({s}).isEmpty() && ({s}).chars().allMatch(Character::isDigit))', 'Character.isDigit'), ('(!({s}).is_empty() && ({s}).chars().all(|c| c.is_ascii_digit()))', 'char::is_ascii_digit'), ('({s}.Length > 0 && {s}.All(char.IsDigit))', 'char.IsDigit', 'System.Linq'))),
    ('string.is_lower', ('s',), 'bool', 'S', (('({s}).islower()', 'str.islower'), ('_um_str_is_lower({s})', '_um_str_is_lower', 'ctype.h'), ('_um_str_is_lower({s})', '_um_str_is_lower', 'cctype'), ('_umStrIsLower({s})', '_umStrIsLower'), ('({s}.chars().any(|c| c.is_lowercase()) && !{s}.chars().any(|c| c.is_uppercase()))', 'char::is_lowercase'), ('({s}.Any(char.IsLower) && !{s}.Any(char.IsUpper))', 'char.IsLower', 'System.Linq'))),
    ('string.is_space', ('s',), 'bool', 'S', (('({s}).isspace()', 'str.isspace'), ('_um_str_is_space({s})', '_um_str_is_space', 'ctype.h'), ('_um_str_is_space({s})', '_um_str_is_space', 'cctype'), ('(!({s}).isEmpty() && ({s}).chars().allMatch(Character::isWhitespace))', 'Character.isWhitespace'), ('(!({s}).is_empty() && ({s}).chars().all(|c| c.is_whitespace()))', 'char::is_whitespace'), ('({s}.Length > 0 && {s}.All(char.IsWhiteSpace))', 'char.IsWhiteSpace', 'System.Linq'))),
    ('string.is_upper', ('s',), 'bool', 'S', (('({s}).isupper()', 'str.isupper'), ('_um_str_is_upper({s})', '_um_str_is_upper', 'ctype.h'), ('_um_str_is_upper({s})', '_um_str_is_upper', 'cctype'), ('_umStrIsUpper({s})', '_umStrIsUpper'), ('({s}.chars().any(|c| c.is_uppercase()) && !{s}.chars().any(|c| c.is_lowercase()))', 'char::is_uppercase'), ('({s}.Any(char.IsUpper) && !{s}.Any(char.IsLower))', 'char.IsUpper', 'System.Linq'))),
    ('string.join', ('sep', 'items'), 'string', 'S', (('({sep}).join({items})', 'str.join'), ('_um_str_join({sep}, {items})', '_um_str_join'), ('_um_str_join({sep}, {items})', '_um_str_join', ('string', 'vector')), ('String.join({sep}, {items})', 'String.join'), ('({items}).join({sep})', 'slice::join'), ('string.Join({sep}, {items})', 'string.Join'))),
    ('string.len', ('s',), 'i64', 'S', (('len({s})', 'len'), ('(int64_t)strlen({s})', 'strlen', 'string.h'), ('static_cast<int64_t>(({s}).size())', 'std::string::size', 'string'), ('(long)({s}).length()', 'String.length'), ('({s}).len() as i64', 'str::len'), ('(long)({s}).Length', 'string.Length'))),
    ('string.lower', ('s',), 'string', 'S', (('({s}).lower()', 'str.lower'), ('_um_str_lower({s})', '_um_str_lower', 'ctype.h'), ('_um_str_lower({s})', '_um_str_lower', 'string'), ('({s}).toLowerCase(java.util.Locale.ROOT)', 'String.toLowerCase'), ('({s}).to_lowercase()', 'str::to_lowercase'), ('({s}).ToLowerInvariant()', 'string.ToLowerInvariant'))),
    ('string.lstrip', ('s',), 'string', 'S', (('({s}).lstrip()', 'str.lstrip'), ('_um_str_lstrip({s})', '_um_str_lstrip', 'ctype.h'), ('_um_str_lstrip({s})', '_um_str_lstrip', 'string'), ('({s}).stripLeading()', 'String.stripLeading'), ('({s}).trim_start().to_string()', 'str::trim_start'), ('({s}).TrimStart()', 'string.TrimStart'))),
    ('string.repeat', ('s', 'n'), 'string', 'S', (('(({s}) * ({n}))', 'str.__mul__'), ('_um_str_repeat({s}, {n})', '_um_str_repeat'), ('_um_str_repeat({s}, {n})', '_um_str_repeat', 'string'), ('({s}).repeat((int)({n}))', 'String.repeat'), ('({s}).repeat(({n}) as usize)', 'str::repeat'), ('string.Concat(System.Linq.Enumerable.Repeat({s}, (int)({n})))', 'Enumerable.Repeat', 'System.Linq'))),
    ('string.replace', ('s', 'old', 'new'), 'string', 'S', (('({s}).replace({old}, {new})', 'str.replace'), ('_um_str_replace({s}, {old}, {new})', '_um_str_replace', 'string.h'), ('_um_str_replace({s}, {old}, {new})', '_um_str_replace', 'string'), ('({s}).replace({old}, {new})', 'String.replace'), ('({s}).replace({old}, {new})', 'str::replace'), ('({s}).Replace({old}, {new}, StringComparison.Ordinal)', 'string.Replace', 'System'))),
    ('string.reverse', ('s',), 'string', 'S', (('({s})[::-1]', 'str_reverse'), ('_um_str_reverse({s})', '_um_str_reverse'), ('std::string(({s}).rbegin(), ({s}).rend())', 'std::reverse', 'string'), ('new StringBuilder({s}).reverse().toString()', 'StringBuilder.reverse'), ('({s}).chars().rev().collect::<String>()', 'Iterator::rev'), ('new string(({s}).Reverse().ToArray())', 'Enumerable.Reverse', 'System.Linq'))),
    ('string.rfind', ('s', 'sub'), 'i64', 'S', (('({s}).rfind({sub})', 'str.rfind'), ('_um_str_rfind({s}, {sub})', '_um_str_rfind', 'string.h'), ('_um_str_rfind({s}, {sub})', '_um_str_rfind', 'string'), ('(long)({s}).lastIndexOf({sub})', 'String.lastIndexOf'), ('({s}).rfind({sub}).map(|i| i as i64).unwrap_or(-1)', 'str::rfind'), ('(long)({s}).LastIndexOf({sub}, StringComparison.Ordinal)', 'string.LastIndexOf', 'System'))),
    ('string.rstrip', ('s',), 'string', 'S', (('({s}).rstrip()', 'str.rstrip'), ('_um_str_rstrip({s})', '_um_str_rstrip', 'ctype.h'), ('_um_str_rstrip({s})', '_um_str_rstrip', 'string'), ('({s}).stripTrailing()', 'String.stripTrailing'), ('({s}).trim_end().to_string()', 'str::trim_end'), ('({s}).TrimEnd()', 'string.TrimEnd'))),
    ('string.slice', ('s', 'start', 'end'), 'string', 'S', (('({s})[{start}:{end}]', 'str.__getitem__'), ('_um_str_slice({s}, {start}, {end})', '_um_str_slice'), ('_um_str_slice({s}, {start}, {end})', '_um_str_slice', 'string'), ('({s}).substring((int)({start}), (int)({end}))', 'String.substring'), ('_um_str_slice({s}, {start}, {end})', '_um_str_slice'), ('({s}).Substring((int)({start}), (int)(({end}) - ({start})))', 'string.Substring'))),
    ('string.split', ('s', 'sep'), 'list_string', 'S', (('({s}).split({sep})', 'str.split'), ('_um_str_split({s}, {sep})', '_um_str_split', 'string.h'), ('_um_str_split({s}, {sep})', '_um_str_split', ('string', 'vector')), ('new java.util.ArrayList<>(java.util.Arrays.asList(({s}).split(java.util.regex.Pattern.quote({sep}), -1)))', 'String.split', 'java.util'), ('({s}).split({sep}).map(|x| x.to_string()).collect::<Vec<String>>()', 'str::split'), ('new List<string>(({s}).Split({sep}))', 'string.Split', 'System.Collections.Generic'))),
    ('string.splitlines', ('s',), 'list_string', 'S', (('({s}).splitlines()', 'str.splitlines'), ('_um_str_splitlines({s})', '_um_str_splitlines'), ('_um_str_splitlines({s})', '_um_str_splitlines', ('string', 'vector')), ('({s}).lines().collect(java.util.stream.Collectors.toList())', 'String.lines', 'java.util.stream'), ('({s}).lines().map(|x| x.to_string()).collect::<Vec<String>>()', 'str::lines'), ('new List<string>(({s}).Split(new[] {{ "\\r\\n", "\\n" }}, StringSplitOptions.None))', 'string.Split', 'System.Collections.Generic'))),
    ('string.startswith', ('s', 'prefix'), 'bool', 'S', (('({s}).startswith({prefix})', 'str.startswith'), ('(strncmp({s}, {prefix}, strlen({prefix})) == 0)', 'strncmp', 'string.h'), ('({s}).starts_with({prefix})', 'std::string::starts_with', 'string'), ('({s}).startsWith({prefix})', 'String.startsWith'), ('({s}).starts_with({prefix})', 'str::starts_with'), ('({s}).StartsWith({prefix}, StringComparison.Ordinal)', 'string.StartsWith', 'System'))),
    ('string.strip', ('s',), 'string', 'S', (('({s}).strip()', 'str.strip'), ('_um_str_strip({s})', '_um_str_strip', 'ctype.h'), ('_um_str_strip({s})', '_um_str_strip', 'string'), ('({s}).strip()', ('String.strip', 'String.trim')), ('({s}).trim().to_string()', 'str::trim'), ('({s}).Trim()', 'string.Trim'))),
    ('string.to_float', ('s',), 'f64', 'S', (('float({s})', 'float'), ('strtod({s}, NULL)', 'strtod', 'stdlib.h'), ('std::stod({s})', 'std::stod', 'string'), ('Double.parseDouble(({s}).trim())', 'Double.parseDouble'), ('({s}).trim().parse::<f64>().unwrap()', 'str::parse::<f64>'), ('double.Parse(({s}).Trim(), System.Globalization.CultureInfo.InvariantCulture)', 'double.Parse', 'System.Globalization'))),
    ('string.to_int', ('s',), 'i64', 'S', (('int({s})', 'int'), ('strtoll({s}, NULL, 10)', 'strtoll', 'stdlib.h'), ('std::stoll({s})', 'std::stoll', 'string'), ('Long.parseLong(({s}).trim())', 'Long.parseLong'), ('({s}).trim().parse::<i64>().unwrap()', 'str::parse'), ('long.Parse(({s}).Trim(), System.Globalization.CultureInfo.InvariantCulture)', 'long.Parse', 'System.Globalization'))),
    ('string.upper', ('s',), 'string', 'S', (('({s}).upper()', 'str.upper'), ('_um_str_upper({s})', '_um_str_upper', 'ctype.h'), ('_um_str_upper({s})', '_um_str_upper', 'string'), ('({s}).toUpperCase(java.util.Locale.ROOT)', 'String.toUpperCase'), ('({s}).to_uppercase()', 'str::to_uppercase'), ('({s}).ToUpperInvariant()', 'string.ToUpperInvariant'))),
    ('sys.cwd', (), 'string', ('SY', 'io'), (('os.getcwd()', 'os.getcwd', 'os'), ('_um_getcwd()', 'getcwd'), ('std::filesystem::current_path().string()', 'std::filesystem::current_path', 'filesystem'), ('System.getProperty("user.dir")', 'user.dir'), ('std::env::current_dir().unwrap().to_string_lossy().into_owned()', 'std::env::current_dir'), ('Directory.GetCurrentDirectory()', 'Directory.GetCurrentDirectory', 'System.IO'))),
    ('sys.env_get', ('name', 'default'), 'string', ('SY', 'io'), (('os.environ.get({name}, {default})', ('os.environ.get', 'os.getenv'), 'os'), ('_um_getenv({name}, {default})', 'getenv', 'stdlib.h'), ('_um_getenv({name}, {default})', 'std::getenv', 'cstdlib'), ('java.util.Objects.requireNonNullElse(System.getenv({name}), {default})', 'System.getenv'), ('std::env::var({name}).unwrap_or_else(|_| ({default}).to_string())', 'std::env::var'), ('(Environment.GetEnvironmentVariable({name}) ?? ({default}))', 'Environment.GetEnvironmentVariable', 'System'))),
    ('sys.exit', ('code',), 'unit', ('SY', 'io', 'statement'), (('sys.exit({code})', 'sys.exit', 'sys'), ('exit((int)({code}));', 'exit', 'stdlib.h'), ('std::exit(static_cast<int>({code}));', 'std::exit', 'cstdlib'), ('System.exit((int)({code}));', 'System.exit'), ('std::process::exit(({code}) as i32);', 'std::process::exit'), ('Environment.Exit((int)({code}));', 'Environment.Exit', 'System'))),
    ('time.epoch_secs', (), 'i64', ('T', 'time'), (('int(time.time())', 'time.time', 'time'), ('(int64_t)time(NULL)', 'time', 'time.h'), ('std::chrono::duration_cast<std::chrono::seconds>(std::chrono::system_clock::now().time_since_epoch()).count()', 'system_clock::now', 'chrono'), ('java.time.Instant.now().getEpochSecond()', 'Instant.now', 'java.time.Instant'), ('std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs() as i64', 'SystemTime::now'), ('DateTimeOffset.UtcNow.ToUnixTimeSeconds()', 'DateTimeOffset.UtcNow', 'System'))),
    ('time.monotonic_nanos', (), 'i64', ('T', 'time'), (('time.monotonic_ns()', 'time.monotonic_ns', 'time'), ('_um_monotonic_ns()', 'clock_gettime', 'time.h'), ('std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count()', 'steady_clock::now', 'chrono'), ('System.nanoTime()', 'System.nanoTime'), ('_um_monotonic_ns()', 'Instant::now'), ('(long)(System.Diagnostics.Stopwatch.GetTimestamp() * (1_000_000_000.0 / System.Diagnostics.Stopwatch.Frequency))', 'Stopwatch.GetTimestamp', 'System.Diagnostics'))),
)


_EXTRA_OP_SPECS: tuple[tuple[object, ...], ...] = (
    ('bitwise.clz32', ('x',), 'i64', 'B', (
        ('(32 - (({x}) & 0xFFFFFFFF).bit_length())', 'clz32'),
        ('((uint32_t)({x}) == 0 ? 32 : __builtin_clz((unsigned int)({x})))', '__builtin_clz'),
        ('([](std::uint32_t v) {{ int r = 32; while (v) {{ --r; v >>= 1; }} return r; }}({x}))', 'std::countl_zero', 'cstdint'),
        ('Integer.numberOfLeadingZeros((int)({x}))', 'Integer.numberOfLeadingZeros'),
        ('(({x}) as u32).leading_zeros() as i64', 'u32::leading_zeros'),
        ('BitOperations.LeadingZeroCount((uint)({x}))', 'BitOperations.LeadingZeroCount', 'System.Numerics'),
    )),
    ('bitwise.ctz32', ('x',), 'i64', 'B', (
        ('(32 if (({x}) & 0xFFFFFFFF) == 0 else (((({x}) & 0xFFFFFFFF) & -(({x}) & 0xFFFFFFFF)).bit_length() - 1))', 'ctz32'),
        ('((uint32_t)({x}) == 0 ? 32 : __builtin_ctz((unsigned int)({x})))', '__builtin_ctz'),
        ('([](std::uint32_t v) {{ int r = 0; if (!v) return 32; while (!(v & 1)) {{ ++r; v >>= 1; }} return r; }}({x}))', 'std::countr_zero', 'cstdint'),
        ('Integer.numberOfTrailingZeros((int)({x}))', 'Integer.numberOfTrailingZeros'),
        ('(({x}) as u32).trailing_zeros() as i64', 'u32::trailing_zeros'),
        ('BitOperations.TrailingZeroCount((uint)({x}))', 'BitOperations.TrailingZeroCount', 'System.Numerics'),
    )),
    ('bitwise.wrapping_add32', ('a', 'b'), 'u32', 'B', (
        ('((({a}) + ({b})) & 0xFFFFFFFF)', 'wrapping_add32'),
        ('((uint32_t)((uint32_t)({a}) + (uint32_t)({b})))', 'wrapping_add32', 'stdint.h'),
        ('static_cast<uint32_t>(static_cast<uint32_t>({a}) + static_cast<uint32_t>({b}))', 'wrapping_add32', 'cstdint'),
        ('((int)({a}) + (int)({b}))', 'wrapping_add32'),
        ('(({a}) as u32).wrapping_add(({b}) as u32)', 'u32::wrapping_add'),
        ('unchecked((uint)({a}) + (uint)({b}))', 'wrapping_add32'),
    )),
    ('bitwise.wrapping_sub32', ('a', 'b'), 'u32', 'B', (
        ('((({a}) - ({b})) & 0xFFFFFFFF)', 'wrapping_sub32'),
        ('((uint32_t)((uint32_t)({a}) - (uint32_t)({b})))', 'wrapping_sub32', 'stdint.h'),
        ('static_cast<uint32_t>(static_cast<uint32_t>({a}) - static_cast<uint32_t>({b}))', 'wrapping_sub32', 'cstdint'),
        ('((int)({a}) - (int)({b}))', 'wrapping_sub32'),
        ('(({a}) as u32).wrapping_sub(({b}) as u32)', 'u32::wrapping_sub'),
        ('unchecked((uint)({a}) - (uint)({b}))', 'wrapping_sub32'),
    )),
    ('bitwise.saturating_add32', ('a', 'b'), 'u32', 'B', (
        ('min(0xFFFFFFFF, max(0, ({a}) + ({b})))', 'saturating_add32'),
        ('((uint64_t)(uint32_t)({a}) + (uint64_t)(uint32_t)({b}) > UINT32_MAX ? UINT32_MAX : (uint32_t)({a}) + (uint32_t)({b}))', 'saturating_add32', 'stdint.h'),
        ('static_cast<uint32_t>(std::min<uint64_t>(UINT32_MAX, static_cast<uint64_t>(static_cast<uint32_t>({a})) + static_cast<uint64_t>(static_cast<uint32_t>({b}))))', 'saturating_add32', ('cstdint', 'algorithm')),
        ('(int)Math.min(0xFFFFFFFFL, Integer.toUnsignedLong((int)({a})) + Integer.toUnsignedLong((int)({b})))', 'saturating_add32'),
        ('(({a}) as u32).saturating_add(({b}) as u32)', 'u32::saturating_add'),
        ('(uint)Math.Min(uint.MaxValue, (ulong)(uint)({a}) + (ulong)(uint)({b}))', 'saturating_add32', 'System'),
    )),
)

# Shared JS/TS specifications (same template/symbols/imports for javascript and typescript).
_ECMA_SPECS: dict[str, tuple[object, ...]] = {
    'bitwise.bit_length': ('(64 - _umClz64({x}))', 'bit_length'),
    'bitwise.bswap16': ('_umBswap16({x})', 'bswap16'),
    'bitwise.bswap32': ('_umBswap32({x})', 'bswap32'),
    'bitwise.bswap64': ('_umBswap64({x})', 'bswap64'),
    'bitwise.clz': ('_umClz64({x})', 'clz64'),
    'bitwise.clz32': ('Math.clz32({x})', 'Math.clz32'),
    'bitwise.ctz': ('_umCtz64({x})', 'ctz64'),
    'bitwise.ctz32': ('_umCtz32({x})', 'ctz32'),
    'bitwise.popcount': ('_umPopcount64({x})', 'popcount64'),
    'bitwise.rotl32': ('(((({x}) << (({n}) & 31)) | (({x}) >>> ((32 - (({n}) & 31)) & 31))) >>> 0)', 'rotl32'),
    'bitwise.rotl64': ('_umRotl64({x}, {n})', 'rotl64'),
    'bitwise.rotr32': ('(((({x}) >>> (({n}) & 31)) | (({x}) << ((32 - (({n}) & 31)) & 31))) >>> 0)', 'rotr32'),
    'bitwise.rotr64': ('_umRotr64({x}, {n})', 'rotr64'),
    'bitwise.saturating_add': ('_umSatAddI64({a}, {b})', 'saturating_add'),
    'bitwise.saturating_add32': ('Math.min(0xFFFFFFFF, Math.max(0, (({a}) >>> 0) + (({b}) >>> 0)))', 'saturating_add32'),
    'bitwise.saturating_mul': ('_umSatMulI64({a}, {b})', 'saturating_mul'),
    'bitwise.saturating_sub': ('_umSatSubI64({a}, {b})', 'saturating_sub'),
    'bitwise.wrapping_add': ('BigInt.asIntN(64, BigInt({a}) + BigInt({b}))', 'BigInt.asIntN'),
    'bitwise.wrapping_add32': ('((({a}) + ({b})) >>> 0)', 'wrapping_add32'),
    'bitwise.wrapping_mul': ('BigInt.asIntN(64, BigInt({a}) * BigInt({b}))', 'BigInt.asIntN'),
    'bitwise.wrapping_sub': ('BigInt.asIntN(64, BigInt({a}) - BigInt({b}))', 'BigInt.asIntN'),
    'bitwise.wrapping_sub32': ('((({a}) - ({b})) >>> 0)', 'wrapping_sub32'),
    'bytes.fill': ('({b}).fill(({val}) & 0xFF);', 'Uint8Array.fill'),
    'bytes.from_utf8': ('new TextEncoder().encode({s})', 'TextEncoder.encode'),
    'bytes.len': ('({b}).length', 'Uint8Array.length'),
    'bytes.new': ('new Uint8Array({n})', 'Uint8Array'),
    'bytes.to_hex': ('Buffer.from({b}).toString("hex")', 'Buffer.toString', 'node:buffer'),
    'bytes.to_utf8': ('new TextDecoder("utf-8", {{ fatal: true }}).decode({b})', 'TextDecoder.decode'),
    'char.chr': ('String.fromCodePoint({code})', 'String.fromCodePoint'),
    'char.is_alnum': ('/^[\\p{{L}}\\p{{N}}]$/u.test({ch})', 'char_is_alnum'),
    'char.is_alpha': ('/^\\p{{L}}$/u.test({ch})', 'char_is_alpha'),
    'char.is_digit': ('/^\\p{{Nd}}$/u.test({ch})', 'char_is_digit'),
    'char.is_space': ('/^\\s$/u.test({ch})', 'char_is_space'),
    'char.ord': ('({ch}).codePointAt(0)', 'String.codePointAt'),
    'char.to_lower': ('({ch}).toLowerCase()', 'String.toLowerCase'),
    'char.to_upper': ('({ch}).toUpperCase()', 'String.toUpperCase'),
    'dict.clear': ('({m}).clear();', 'Map.clear'),
    'dict.contains': ('({m}).has({k})', 'Map.has'),
    'dict.get_default': ('(({m}).has({k}) ? ({m}).get({k}) : ({default}))', 'Map.get'),
    'dict.keys': ('Array.from(({m}).keys())', 'Map.keys'),
    'dict.len': ('({m}).size', 'Map.size'),
    'dict.remove': ('({m}).delete({k});', 'Map.delete'),
    'dict.set': ('({m}).set({k}, {v});', 'Map.set'),
    'encoding.base64_decode': ('new Uint8Array(Buffer.from({s}, "base64"))', 'Buffer.from', 'node:buffer'),
    'encoding.base64_encode': ('Buffer.from({b}).toString("base64")', 'Buffer.toString', 'node:buffer'),
    'encoding.json_parse': ('JSON.parse({s})', 'JSON.parse'),
    'encoding.json_stringify': ('JSON.stringify({v})', 'JSON.stringify'),
    'encoding.sha256_hex': ('crypto.createHash("sha256").update({b}).digest("hex")', 'crypto.createHash', 'node:crypto'),
    'io.eprintln': ('console.error({x});', 'console.error'),
    'io.file_exists': ('fs.existsSync({path})', 'fs.existsSync', 'node:fs'),
    'io.file_read_text': ('fs.readFileSync({path}, "utf8")', 'fs.readFileSync', 'node:fs'),
    'io.file_remove': ('fs.unlinkSync({path});', 'fs.unlinkSync', 'node:fs'),
    'io.file_rename': ('fs.renameSync({src}, {dst});', 'fs.renameSync', 'node:fs'),
    'io.file_write_text': ('fs.writeFileSync({path}, {content}, "utf8");', 'fs.writeFileSync', 'node:fs'),
    'io.println': ('console.log({x});', 'console.log'),
    'list.bisect_left': ('_umBisectLeft({xs}, {val})', '_umBisectLeft'),
    'list.bisect_right': ('_umBisectRight({xs}, {val})', '_umBisectRight'),
    'list.clear': ('({xs}).length = 0;', 'Array.clear'),
    'list.contains': ('({xs}).includes({val})', 'Array.includes'),
    'list.len': ('({xs}).length', 'Array.length'),
    'list.pop': ('({xs}).pop()', 'Array.pop'),
    'list.push': ('({xs}).push({val});', 'Array.push'),
    'list.reverse': ('({xs}).reverse();', 'Array.reverse'),
    'list.sort': ('({xs}).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));', 'Array.sort'),
    'list.sum': ('({xs}).reduce((a, b) => a + b, 0)', 'Array.reduce'),
    'math.f64.abs': ('Math.abs({x})', 'Math.abs'),
    'math.f64.acos': ('Math.acos({x})', 'Math.acos'),
    'math.f64.acosh': ('Math.acosh({x})', 'Math.acosh'),
    'math.f64.asin': ('Math.asin({x})', 'Math.asin'),
    'math.f64.asinh': ('Math.asinh({x})', 'Math.asinh'),
    'math.f64.atan': ('Math.atan({x})', 'Math.atan'),
    'math.f64.atan2': ('Math.atan2({a}, {b})', 'Math.atan2'),
    'math.f64.atanh': ('Math.atanh({x})', 'Math.atanh'),
    'math.f64.cbrt': ('Math.cbrt({x})', 'Math.cbrt'),
    'math.f64.ceil': ('Math.ceil({x})', 'Math.ceil'),
    'math.f64.clamp': ('Math.max({lo}, Math.min({hi}, {x}))', 'Math.clamp'),
    'math.f64.copysign': ('(Object.is({b}, -0) || ({b}) < 0 ? -Math.abs({a}) : Math.abs({a}))', 'copysign'),
    'math.f64.cos': ('Math.cos({x})', 'Math.cos'),
    'math.f64.cosh': ('Math.cosh({x})', 'Math.cosh'),
    'math.f64.degrees': ('(({x}) * (180 / Math.PI))', 'degrees'),
    'math.f64.e': ('Math.E', 'Math.E'),
    'math.f64.exp': ('Math.exp({x})', 'Math.exp'),
    'math.f64.expm1': ('Math.expm1({x})', 'Math.expm1'),
    'math.f64.floor': ('Math.floor({x})', 'Math.floor'),
    'math.f64.fma': ('(({a}) * ({b}) + ({c}))', 'fma'),
    'math.f64.fmod': ('(({a}) % ({b}))', 'fmod'),
    'math.f64.hypot': ('Math.hypot({a}, {b})', 'Math.hypot'),
    'math.f64.inf': ('Infinity', 'Infinity'),
    'math.f64.is_finite': ('Number.isFinite({x})', 'Number.isFinite'),
    'math.f64.is_infinite': ('(!Number.isFinite({x}) && !Number.isNaN({x}))', 'isInfinite'),
    'math.f64.is_nan': ('Number.isNaN({x})', 'Number.isNaN'),
    'math.f64.ln': ('Math.log({x})', 'Math.log'),
    'math.f64.log10': ('Math.log10({x})', 'Math.log10'),
    'math.f64.log1p': ('Math.log1p({x})', 'Math.log1p'),
    'math.f64.log2': ('Math.log2({x})', 'Math.log2'),
    'math.f64.max': ('Math.max({a}, {b})', 'Math.max'),
    'math.f64.min': ('Math.min({a}, {b})', 'Math.min'),
    'math.f64.nan': ('NaN', 'NaN'),
    'math.f64.pi': ('Math.PI', 'Math.PI'),
    'math.f64.pow': ('Math.pow({a}, {b})', 'Math.pow'),
    'math.f64.radians': ('(({x}) * (Math.PI / 180))', 'radians'),
    'math.f64.round': ('Math.round({x})', 'Math.round'),
    'math.f64.sin': ('Math.sin({x})', 'Math.sin'),
    'math.f64.sinh': ('Math.sinh({x})', 'Math.sinh'),
    'math.f64.sqrt': ('Math.sqrt({x})', 'Math.sqrt'),
    'math.f64.tan': ('Math.tan({x})', 'Math.tan'),
    'math.f64.tanh': ('Math.tanh({x})', 'Math.tanh'),
    'math.f64.tau': ('(2 * Math.PI)', 'TAU'),
    'math.f64.trunc': ('Math.trunc({x})', 'Math.trunc'),
    'math.int.abs': ('Math.abs({x})', 'Math.abs'),
    'math.int.clamp': ('Math.max({lo}, Math.min({hi}, {x}))', 'Math.clamp'),
    'math.int.divmod': ('[Math.floor(({a}) / ({b})), ((((({a}) % ({b})) + ({b})) % ({b})))]', 'divmod'),
    'math.int.gcd': ('_umGcd({a}, {b})', '_umGcd'),
    'math.int.isqrt': ('_umIsqrt({x})', '_umIsqrt'),
    'math.int.lcm': ('_umLcm({a}, {b})', '_umLcm'),
    'math.int.max': ('Math.max({a}, {b})', 'Math.max'),
    'math.int.min': ('Math.min({a}, {b})', 'Math.min'),
    'math.int.pow_mod': ('_umPowMod({base}, {exp}, {mod})', '_umPowMod'),
    'math.int.sign': ('Math.sign({x})', 'Math.sign'),
    'path.basename': ('path.basename({p})', 'path.basename', 'node:path'),
    'path.dirname': ('path.dirname({p})', 'path.dirname', 'node:path'),
    'path.ext': ('path.extname({p})', 'path.extname', 'node:path'),
    'path.join': ('path.join({a}, {b})', 'path.join', 'node:path'),
    'random.range_int': ('(({lo}) + Math.floor(Math.random() * (({hi}) - ({lo}))))', 'Math.random'),
    'regex.replace': ('({text}).replace(new RegExp({pattern}, "g"), {repl})', 'String.replace'),
    'regex.search': ('new RegExp({pattern}).test({text})', 'RegExp.test'),
    'set.add': ('({s}).add({v});', 'Set.add'),
    'set.contains': ('({s}).has({v})', 'Set.has'),
    'set.remove': ('({s}).delete({v});', 'Set.delete'),
    'string.char_at': ('({s}).charAt({i})', 'String.charAt'),
    'string.concat': ('({a} + {b})', 'String.concat'),
    'string.contains': ('({s}).includes({sub})', 'String.includes'),
    'string.count': ('_umStrCount({s}, {sub})', '_umStrCount'),
    'string.endswith': ('({s}).endsWith({suffix})', 'String.endsWith'),
    'string.find': ('({s}).indexOf({sub})', 'String.indexOf'),
    'string.format_hex': ('({x}).toString(16)', 'Number.toString'),
    'string.from_float': ('String({x})', 'String'),
    'string.from_int': ('String({x})', 'String'),
    'string.is_alnum': ('/^[\\p{{L}}\\p{{N}}]+$/u.test({s})', 'str_is_alnum'),
    'string.is_alpha': ('/^\\p{{L}}+$/u.test({s})', 'str_is_alpha'),
    'string.is_digit': ('/^\\p{{Nd}}+$/u.test({s})', 'str_is_digit'),
    'string.is_lower': ('({s}.toLowerCase() === {s} && {s}.toUpperCase() !== {s})', 'str_is_lower'),
    'string.is_space': ('/^\\s+$/.test({s})', 'str_is_space'),
    'string.is_upper': ('({s}.toUpperCase() === {s} && {s}.toLowerCase() !== {s})', 'str_is_upper'),
    'string.join': ('({items}).join({sep})', 'Array.join'),
    'string.len': ('({s}).length', 'String.length'),
    'string.lower': ('({s}).toLowerCase()', 'String.toLowerCase'),
    'string.lstrip': ('({s}).trimStart()', 'String.trimStart'),
    'string.repeat': ('({s}).repeat({n})', 'String.repeat'),
    'string.replace': ('({s}).replaceAll({old}, {new})', 'String.replaceAll'),
    'string.reverse': ('Array.from({s}).reverse().join("")', 'str_reverse'),
    'string.rfind': ('({s}).lastIndexOf({sub})', 'String.lastIndexOf'),
    'string.rstrip': ('({s}).trimEnd()', 'String.trimEnd'),
    'string.slice': ('({s}).slice({start}, {end})', 'String.slice'),
    'string.split': ('({s}).split({sep})', 'String.split'),
    'string.splitlines': ('({s}).split(/\\r?\\n/)', 'String.splitlines'),
    'string.startswith': ('({s}).startsWith({prefix})', 'String.startsWith'),
    'string.strip': ('({s}).trim()', 'String.trim'),
    'string.to_float': ('Number.parseFloat({s})', 'Number.parseFloat'),
    'string.to_int': ('Number.parseInt({s}, 10)', 'Number.parseInt'),
    'string.upper': ('({s}).toUpperCase()', 'String.toUpperCase'),
    'sys.cwd': ('process.cwd()', 'process.cwd'),
    'sys.env_get': ('(process.env[{name}] ?? ({default}))', 'process.env'),
    'sys.exit': ('process.exit({code});', 'process.exit'),
    'time.epoch_secs': ('Math.floor(Date.now() / 1000)', 'Date.now'),
    'time.monotonic_nanos': ('Number(process.hrtime.bigint())', 'process.hrtime.bigint'),
}


def _to_tuple(val: str | tuple[str, ...]) -> tuple[str, ...]:
    return (val,) if isinstance(val, str) else tuple(val)


def _build_registry() -> dict[str, StdlibOp]:
    registry: dict[str, StdlibOp] = {}
    for op_id, params, returns, meta, specs in (*_OP_SPECS, *_EXTRA_OP_SPECS):
        if op_id in registry:
            raise ValueError(f"duplicate standard operation: {op_id}")
        if isinstance(meta, str):
            req, effect, form = _CONTRACTS[meta], 'pure', 'expression'
        elif len(meta) == 2:
            req, effect, form = _CONTRACTS[meta[0]], meta[1], 'expression'
        else:
            req, effect, form = _CONTRACTS[meta[0]], meta[1], meta[2]
        if len(specs) == 6:
            ecma = _ECMA_SPECS.get(op_id)
            if ecma is None:
                raise ValueError(f"missing javascript/typescript spec for {op_id}")
            full_specs = (*specs, ecma, ecma)
        elif len(specs) == 8:
            full_specs = specs
        else:
            raise ValueError(f"{op_id}: expected 6 or 8 language specs, got {len(specs)}")
        langs = {}
        for lang, raw in zip(LANGUAGES, full_specs, strict=True):
            tmpl = raw[0]
            syms = _to_tuple(raw[1])
            imps = _to_tuple(raw[2]) if len(raw) > 2 else ()
            langs[lang] = LangSpec(tmpl, syms, imps, req, effect, form)
        registry[op_id] = StdlibOp(op_id, op_id.split('.', 1)[0], params, returns, langs)
    return registry


REGISTRY: dict[str, StdlibOp] = _build_registry()

_SYMBOL_INDEX: dict[str, dict[str, tuple[str, ...]]] = {}
for _lang in LANGUAGES:
    _by_sym: dict[str, list[str]] = {}
    for _op_id, _entry in REGISTRY.items():
        for _sym in _entry.langs[_lang].symbols:
            _by_sym.setdefault(_sym, []).append(_op_id)
    _SYMBOL_INDEX[_lang] = {k: tuple(v) for k, v in _by_sym.items()}


def lookup_operation(op_id: str) -> StdlibOp | None:
    """Return the canonical 6-language specification for an operation ID."""
    return REGISTRY.get(op_id)


def resolve_symbol(language: str, symbol: str) -> tuple[str, ...]:
    """Return canonical operation IDs matching `symbol` in `language` in O(1)."""
    if language not in _SYMBOL_INDEX:
        raise ValueError(f'unsupported language: {language!r}')
    return _SYMBOL_INDEX[language].get(symbol, ())


@lru_cache(maxsize=512)
def template_fields(template: str) -> tuple[tuple[str, ...], frozenset[str]]:
    fields = sorted({field for _, field, _, _ in Formatter().parse(template) if field is not None})
    return tuple(fields), frozenset(fields)


@lru_cache(maxsize=512)
def repeated_fields(template: str) -> tuple[str, ...]:
    names = [key for _, key, _, _ in Formatter().parse(template) if key is not None]
    return tuple(sorted({key for key in names if names.count(key) > 1}))


_SIMPLE_VALUE = re.compile(r"(?:[a-zA-Z_]\w*|[+-]?(?:0[xX][0-9a-fA-F]+|[0-9]+(?:\.[0-9]*)?)(?:[uUlLfF]+)?)")


def render_template(template: str, arguments: Mapping[str, str]) -> str:
    """Require a stable binding wherever a template may read an input twice."""
    if any(not isinstance(v, str) or not v.strip() for v in arguments.values()):
        raise ValueError("expected nonempty argument expressions")
    for field in repeated_fields(template):
        if not _SIMPLE_VALUE.fullmatch(arguments[field].strip()):
            raise ValueError(f"bind {field} to a temporary before repeated evaluation")
    return template.format(**arguments)


def translate_call(
    source_lang: str,
    target_lang: str,
    symbol_or_op: str,
    arguments: Mapping[str, str],
) -> dict[str, object]:
    """Lower a standard library call from any of the 6 languages to any other."""
    if source_lang not in LANGUAGES or target_lang not in LANGUAGES:
        raise ValueError(f'unsupported language pair: {source_lang!r} -> {target_lang!r}')
    op = REGISTRY.get(symbol_or_op)
    if op is None:
        matches = resolve_symbol(source_lang, symbol_or_op)
        if len(matches) > 1 and isinstance(arguments, Mapping):
            matches = tuple(key for key in matches if arguments.keys() == set(REGISTRY[key].parameters))
        if len(matches) != 1:
            raise KeyError(
                f'unresolved or ambiguous stdlib symbol {symbol_or_op!r} for {source_lang}->{target_lang}: {matches}'
            )
        op = REGISTRY[matches[0]]
    dst = op.langs[target_lang]
    expected_list, expected_set = template_fields(dst.template)
    if not isinstance(arguments, Mapping) or arguments.keys() != expected_set:
        raise ValueError(f'{op.op_id}: expected arguments {list(expected_list)}, got {sorted(arguments)}')
    return {
        'operation': op.op_id,
        'category': op.category,
        'source_language': source_lang,
        'target_language': target_lang,
        'target_expression': render_template(dst.template, arguments),
        'repeated_parameters': list(repeated_fields(dst.template)),
        'target_imports': list(dst.imports),
        'preconditions': list(dst.requirements),
        'effect': dst.effect,
        'form': dst.form,
        'returns': op.returns,
    }


def as_adapter_operations(language: str) -> dict[str, dict[str, object]]:
    """Export the registry into the adapter_catalogs operation record schema."""
    if language not in LANGUAGES:
        raise ValueError(f'unsupported language: {language!r}')
    return {
        op_id: {
            'effect': spec.effect,
            'fidelity': 'conditional',
            'form': spec.form,
            'imports': list(spec.imports),
            'notes': list(spec.notes),
            'parameters': list(entry.parameters),
            'requirements': list(spec.requirements),
            'returns': entry.returns,
            'symbols': list(spec.symbols),
            'template': spec.template,
            'type_parameters': [],
        }
        for op_id, entry in REGISTRY.items()
        for spec in (entry.langs[language],)
    }


def coverage_report() -> dict[str, object]:
    """Count declared templates only. Execution requires independent evidence."""
    by_category: dict[str, int] = {}
    missing: list[tuple[str, str]] = []
    for op_id, entry in REGISTRY.items():
        by_category[entry.category] = by_category.get(entry.category, 0) + 1
        for lang in LANGUAGES:
            if lang not in entry.langs or not entry.langs[lang].template:
                missing.append((op_id, lang))
    return {
        'languages': list(LANGUAGES),
        'total_operations': len(REGISTRY),
        'categories': dict(sorted(by_category.items())),
        'scope': 'template_presence_only',
        'complete_6x6': not any(lang in LANGUAGES[:6] for _, lang in missing),
        'complete_8x8': not missing,
        'missing': missing,
    }
