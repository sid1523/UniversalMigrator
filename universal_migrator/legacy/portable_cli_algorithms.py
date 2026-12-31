"""Shared portable IR input for command-line parsing and conversion."""

SOURCE = r'''
def cli_schema_field(fields: str, index: int) -> str:
    cursor = 0
    for skip in range(index):
        cursor = cursor + fields[cursor:].find("\n") + 1
    return fields[cursor:cursor + fields[cursor:].find("\n")]

def cli_negative_literal(text: str, digits: str) -> bool:
    if not text.startswith("-"):
        return False
    dot = False
    last_digit = False
    for index in range(1, len(text)):
        char = text[index]
        last_digit = digits.find(char) >= 0
        if not last_digit:
            if char != "." or dot:
                return False
            dot = True
    return last_digit

def cli_match(token: str, flags: str, aliases: int, abbreviate: bool, digits: str) -> list[int]:
    # [classification, alias index, character offset, attached-with-equals]
    length = len(token)
    if length < 2 or not token.startswith("-"):
        return [0, -1, -1, 0]
    equals = token.find("=")
    name = token if equals < 0 else token[:equals]
    prefix = -1
    matches = 0
    for index in range(aliases):
        option = cli_schema_field(flags, index)
        if name == option:
            return [1, index, -1 if equals < 0 else equals + 1, 0 if equals < 0 else 1]
        if name.startswith("--"):
            if abbreviate and option.startswith(name):
                prefix = index
                matches = matches + 1
        elif token[:2] == option:
            prefix = index
            matches = matches + 1
    if matches > 1:
        return [3, -1, -1, 0]
    if matches == 1:
        if name.startswith("--"):
            return [1, prefix, -1 if equals < 0 else equals + 1, 0 if equals < 0 else 1]
        return [1, prefix, 2, 0]
    if cli_negative_literal(token, digits) or token.find(" ") >= 0:
        return [0, -1, -1, 0]
    return [2, -1, -1, 0]

def cli_is_printable(code: int, intervals: list[int]) -> bool:
    start = 0
    end = len(intervals)
    while start < end:
        mid = (start + end) // 2
        if intervals[mid] <= code:
            start = mid + 1
        else:
            end = mid
    return start % 2 == 0

def cli_repr(text: str, intervals: list[int]) -> str:
    quote = '"' if text.find("'") >= 0 and text.find('"') < 0 else "'"
    result = quote
    for index in range(len(text)):
        char = text[index]
        code = ord(char)
        if char == quote or char == "\\":
            result = result + "\\" + char
        elif char == "\n":
            result = result + "\\n"
        elif char == "\r":
            result = result + "\\r"
        elif char == "\t":
            result = result + "\\t"
        elif cli_is_printable(code, intervals):
            result = result + char
        elif code < 256:
            encoded = hex4(code)
            result = result + "\\x" + encoded[2:]
        elif code < 65536:
            result = result + "\\u" + hex4(code)
        else:
            result = result + "\\U" + hex4(code // 65536) + hex4(code % 65536)
    return result + quote

def cli_schema_error(usage: str, program: str, message: str) -> None:
    _portable_cli_finish(2, "", usage + program + ": error: " + message + "\n")

def cli_ambiguous(token: str, flags: str, aliases: int, usage: str, program: str) -> None:
    prefix = token if token.find("=") < 0 else token[:token.find("=")]
    names = ""
    for alias in range(aliases):
        flag = cli_schema_field(flags, alias)
        if flag.startswith(prefix):
            names = flag if names == "" else names + ", " + flag
    cli_schema_error(usage, program, "ambiguous option: " + token + " could match " + names)

def cli_parse_schema(start: int, flags: str, positions: list[int], labels: str,
                     required: list[int], switches: list[int], count: int, program: str, usage: str,
                     help_text: str, abbreviate: bool, legacy_short_options: bool, eager_ambiguity: bool,
                     positional: list[int], digits: str, intervals: list[int]) -> list[int]:
    parsed = _portable_zeros(count * 2)
    limit = _portable_cli_count()
    if eager_ambiguity:
        for index in range(start, limit):
            token = _portable_cli_arg(index)
            if token == "--":
                break
            match = cli_match(token, flags, len(positions), abbreviate, digits)
            if match[0] == 3:
                cli_ambiguous(token, flags, len(positions), usage, program)
    unknown = ""
    has_unknown = False
    after_end = False
    next_positional = 0
    cursor = start
    while cursor < limit:
        token = _portable_cli_arg(cursor)
        match = cli_match(token, flags, len(positions), abbreviate, digits)
        if not after_end and token != "--" and match[0] == 3:
            cli_ambiguous(token, flags, len(positions), usage, program)
        if not after_end and token == "--" and next_positional < len(positional):
            after_end = True
        elif (after_end or match[0] == 0) and next_positional < len(positional):
            parsed[2 * positional[next_positional]] = cursor
            next_positional = next_positional + 1
        elif after_end or token == "--" or match[0] != 1:
            unknown = unknown + " " + token if has_unknown else token
            has_unknown = True
            after_end = after_end or token == "--"
        else:
            index = positions[match[1]]
            offset = match[2]
            explicit_equals = match[3] == 1
            wants_help = False
            while index < 0 or index in switches:
                if offset >= 0 and (explicit_equals or token.startswith("--") or token[offset] == "-"):
                    cli_schema_error(usage, program, "argument " + cli_schema_field(labels, index + 1) + ": ignored explicit argument " + cli_repr(token[offset:], intervals))
                if index < 0:
                    wants_help = True
                else:
                    parsed[2 * index] = cursor
                if offset < 0:
                    break
                short = cli_match("-" + token[offset], flags, len(positions), False, digits)
                if short[0] != 1:
                    tail = token[offset:]
                    if legacy_short_options:
                        cli_schema_error(usage, program, "argument " + cli_schema_field(labels, index + 1) + ": ignored explicit argument " + cli_repr(tail, intervals))
                    unknown = unknown + " -" + tail if has_unknown else "-" + tail
                    has_unknown = True
                    break
                index = positions[short[1]]
                offset = offset + 1
                explicit_equals = offset < len(token) and token[offset] == "="
                if explicit_equals:
                    offset = offset + 1
                elif offset == len(token):
                    offset = -1
            if index >= 0 and index not in switches:
                if offset < 0:
                    lookahead = cursor + 1
                    if lookahead >= limit:
                        cli_schema_error(usage, program, "argument " + cli_schema_field(labels, index + 1) + ": expected one argument")
                    candidate = _portable_cli_arg(lookahead)
                    candidate_match = cli_match(candidate, flags, len(positions), abbreviate, digits)
                    if candidate == "--" or candidate_match[0] != 0:
                        cli_schema_error(usage, program, "argument " + cli_schema_field(labels, index + 1) + ": expected one argument")
                    cursor = lookahead
                    offset = 0
                parsed[2 * index] = cursor
                parsed[2 * index + 1] = offset
            if wants_help:
                _portable_cli_finish(0, help_text, "")
        cursor = cursor + 1
    missing = ""
    for index in range(len(required)):
        field = required[index]
        if parsed[2 * field] == 0:
            label = cli_schema_field(labels, field + 1)
            missing = label if missing == "" else missing + ", " + label
    if missing != "":
        cli_schema_error(usage, program, "the following arguments are required: " + missing)
    if has_unknown:
        cli_schema_error(usage, program, "unrecognized arguments: " + unknown)
    return parsed

def cli_option_text(parsed: list[int], field: int, default: str) -> str:
    index = parsed[2 * field]
    if index == 0:
        return default
    return _portable_cli_arg(index)[parsed[2 * field + 1]:]

def cli_int_space(char: str) -> bool:
    code = ord(char)
    return code == 32 or (code >= 9 and code <= 13) or code == 133 or code == 160 or code == 5760 or (code >= 8192 and code <= 8202) or code == 8232 or code == 8233 or code == 8239 or code == 8287 or code == 12288

def cli_option_integer(parsed: list[int], field: int, has_default: bool, default: str,
                       digits: str, intervals: list[int], limit_text: str) -> int:
    traceback = "Traceback (most recent call last):\n"
    if parsed[2 * field] == 0 and not has_default:
        _portable_cli_finish(1, "", traceback + "TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'\n")
    text = cli_option_text(parsed, field, default)
    start = 0
    end = len(text)
    while start < end and cli_int_space(text[start]):
        start = start + 1
    while start < end and cli_int_space(text[end - 1]):
        end = end - 1
    negative = start < end and text[start] == "-"
    if start < end and (negative or text[start] == "+"):
        start = start + 1
    valid = start < end
    previous_digit = False
    number = 0
    overflow = False
    total_digits = 0
    for index in range(start, end):
        char = text[index]
        digit = digits.find(char)
        if digit < 0:
            if char != "_" or not previous_digit:
                valid = False
            previous_digit = False
        else:
            previous_digit = True
            total_digits = total_digits + 1
            digit = digit % 10
            if number < (-9223372036854775808 + digit + 9) // 10:
                overflow = True
            elif not overflow:
                number = number * 10 - digit
    if not valid or not previous_digit:
        _portable_cli_finish(1, "", traceback + "ValueError: invalid literal for int() with base 10: " + cli_repr(text, intervals) + "\n")
    if total_digits > 4300:
        _portable_cli_finish(1, "", traceback + f"ValueError: Exceeds the limit ({limit_text}) for integer string conversion: value has {total_digits} digits; use sys.set_int_max_str_digits() to increase the limit\n")
    if overflow or (not negative and number == -9223372036854775808):
        _portable_cli_finish(1, "", traceback + "OverflowError: integer outside signed 64-bit portable domain\n")
    return number if negative else -number
'''
