"""Compile a bounded regular (not backtracking) subset to a portable DFA.

ASCII pattern literals/ranges and Unicode scalar input. The OTHER symbol
represents all non-ASCII input and is distinguishable from ASCII by predicates.
Unsupported syntax is rejected, not approximated. No host regex execution in
migrated code and no exponential backtracking at runtime.
"""
from collections import deque
from functools import lru_cache
import re
from typing import NoReturn
from universal_migrator.errors import Unsupported

ALPHABET = ''.join(chr(i) for i in range(1, 128))
UNIVERSE = frozenset(range(128))  # 0 = non-ASCII (NUL excluded by text domain)
_ESCAPED_CONTROLS = {'a': 7, 'f': 12, 'n': 10, 'r': 13, 't': 9, 'v': 11}
_HEX_ESCAPE_WIDTHS = {'x': 2, 'u': 4, 'U': 8}
_COUNTED_REP_RE = re.compile(r'\{([0-9]*)(?:,([0-9]*))?\}')


def reject(detail) -> NoReturn:
    raise Unsupported('portable regex: ' + detail)


class Compiler:
    def __init__(self, pattern):
        if len(pattern) > 256 or not pattern.isascii() or '\0' in pattern:
            reject('pattern must be bounded ASCII text')
        try:
            re.compile(pattern)
        except (re.error, OverflowError, RecursionError) as exc:
            reject(str(exc))
        self.pattern = pattern
        self.i = 0
        self.edges = []

    def peek(self):
        return self.pattern[self.i:self.i+1]

    def take(self):
        char = self.peek()
        if not char:
            reject('unexpected end of pattern')
        self.i += 1
        return char

    def state(self):
        if len(self.edges) >= 512:
            reject('NFA state budget exceeded')
        self.edges.append([])
        return len(self.edges)-1

    def edge(self, a, b, chars=None):
        self.edges[a].append((chars, b))

    def fragment(self, chars=None):
        a, b = self.state(), self.state()
        self.edge(a, b, chars)
        return a, b

    def escaped(self, inside):
        c = self.take()
        code = _ESCAPED_CONTROLS.get(c)
        if code is not None:
            return code
        if c == 'b' and inside:
            return 8
        n = _HEX_ESCAPE_WIDTHS.get(c)
        if n is not None:
            digits = ''.join(self.take() for _ in range(n))
            try:
                v = int(digits, 16)
            except ValueError:
                reject('invalid hexadecimal escape')
            if not 1 <= v < 128:
                reject('non-ASCII or NUL escape')
            return v
        if c.isalnum():
            reject('shorthands, assertions, octal escapes and backreferences are not modeled')
        return ord(c)

    def class_char(self):
        c = self.take()
        return self.escaped(True) if c == '\\' else ord(c)

    def character_class(self):
        negate = self.peek() == '^'
        if negate:
            self.take()
        chars = set()
        first = True
        while self.peek() and (first or self.peek() != ']'):
            first = False
            low = self.class_char()
            if self.peek() == '-' and self.pattern[self.i+1:self.i+2] not in ('', ']'):
                self.take()
                high = self.class_char()
                if high < low:
                    reject('reversed character range')
                chars.update(range(low, high+1))
            else:
                chars.add(low)
        if self.take() != ']':
            reject('unterminated character class')
        if 0 in chars:
            reject('NUL literal')
        return UNIVERSE - chars if negate else frozenset(chars)

    def atom(self):
        c = self.take()
        if c == '(':
            if self.peek() == '?':
                if self.pattern[self.i:self.i+2] != '?:':
                    reject('group extensions are unsupported')
                self.i += 2
            a, b = self.alternation()
            if self.take() != ')':
                reject('unclosed group')
            return a, b
        if c == '[':
            return self.fragment(self.character_class())
        if c == '.':
            return self.fragment(UNIVERSE - {10})
        if c == '\\':
            c = chr(self.escaped(False))
        elif c in '^$*+?{}|)':
            reject('anchors or unexpected metacharacter')
        return self.fragment(frozenset((ord(c),)))

    def repetition(self):
        first = len(self.edges)
        a, b = self.atom()
        last = len(self.edges)
        op = self.peek()
        if op == '{':
            match = _COUNTED_REP_RE.match(self.pattern, self.i)
            if match is None or (not match[1] and match[2] is None):
                reject('invalid counted repetition')
            lo = int(match[1] or '0')
            hi = lo if match[2] is None else int(match[2]) if match[2] else None
            if lo > 64 or (hi is not None and (hi < lo or hi > 64)):
                reject('counted repetition budget exceeded')
            self.i = match.end()
            # Snapshot the atom before adding any repetition wiring. Each copy
            # has private state identities and preserves nested alternatives.
            template = [tuple(row) for row in self.edges[first:last]]
            def clone():
                base = len(self.edges)
                for _ in template: self.state()
                for i, row in enumerate(template):
                    for chars, dest in row: self.edge(base+i, base+dest-first, chars)
                return base+a-first, base+b-first
            start, end = self.state(), self.state()
            cursor = start
            for i in range(lo):
                c,d = (a,b) if i==0 else clone()
                self.edge(cursor,c);cursor=d
            if hi is None:
                c,d = clone()
                self.edge(cursor,end);self.edge(cursor,c);self.edge(d,c);self.edge(d,end)
            else:
                for _ in range(hi-lo):
                    self.edge(cursor,end)
                    c,d=clone();self.edge(cursor,c);cursor=d
                self.edge(cursor,end)
            if self.peek() == '?': self.take()
            elif self.peek() == '+': reject('possessive quantifier')
            return start,end
        if op and op in '*+?':
            self.take()
            start, end = self.state(), self.state()
            self.edge(start, a)
            self.edge(b, end)
            if op in '*?':
                self.edge(start, end)
            if op in '*+':
                self.edge(b, a)
            if self.peek() == '?':
                self.take()  # lazy selection does not affect Boolean fullmatch
            elif self.peek() == '+':
                reject('possessive quantifier')
            return start, end
        return a, b

    def sequence(self):
        a, b = self.fragment()
        while self.peek() and self.peek() not in '|)':
            c, d = self.repetition()
            self.edge(b, c)
            b = d
        return a, b

    def alternation(self):
        start, end = self.state(), self.state()
        while True:
            a, b = self.sequence()
            self.edge(start, a)
            self.edge(b, end)
            if self.peek() != '|':
                return start, end
            self.take()

    def closure(self, states):
        seen = set(states)
        todo = list(seen)
        while todo:
            for chars, dest in self.edges[todo.pop()]:
                if chars is None and dest not in seen:
                    seen.add(dest)
                    todo.append(dest)
        return frozenset(seen)

    def compile(self):
        start, end = self.alternation()
        if self.peek():
            reject('trailing syntax')
        predicates = [chars for edges in self.edges for chars, _ in edges if chars is not None]
        classes, representatives, indices = {}, [], []
        for symbol in range(128):
            signature = tuple(symbol in chars for chars in predicates)
            if signature not in classes:
                classes[signature] = len(representatives)
                representatives.append(symbol)
            indices.append(classes[signature])
        initial = self.closure((start,))
        ids, todo = {initial: 0}, deque((initial,))
        rows, accepting = [], []
        while todo:
            state = todo.popleft()
            accepting.append(int(end in state))
            for symbol in representatives:
                nxt = self.closure({dest for n in state for chars, dest in self.edges[n]
                                    if chars is not None and symbol in chars})
                if not nxt:
                    rows.append(-1)
                    continue
                if nxt not in ids:
                    if len(ids) >= 64:
                        reject('DFA state budget exceeded')
                    ids[nxt] = len(ids)
                    todo.append(nxt)
                rows.append(ids[nxt])
        return ALPHABET, indices, rows, accepting, len(representatives)


@lru_cache(maxsize=256)
def _compile_fullmatch_cached(pattern):
    alpha, indices, rows, accepting, width = Compiler(pattern).compile()
    return alpha, tuple(indices), tuple(rows), tuple(accepting), width


def compile_fullmatch(pattern):
    alpha, indices, rows, accepting, width = _compile_fullmatch_cached(pattern)
    return alpha, list(indices), list(rows), list(accepting), width
