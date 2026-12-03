"""Integer-only java.lang operations used by the closed strict Java frontend.

The pure helper definitions are embedded in generated Python. Type/overload
resolution belongs to the frontend, not the target runtime.
"""
from inspect import getsource


def _java_bits(op, a, b, width):
    mask = (1 << width) - 1
    distance = b & (width - 1)
    if op == '&': result = a & b
    elif op == '|': result = a | b
    elif op == '^': result = a ^ b
    elif op == '<<': result = a << distance
    elif op == '>>': result = a >> distance
    elif op == '>>>': result = (a & mask) >> distance
    else: raise ValueError('unknown bit operation')
    return (result + (1 << (width - 1))) % (1 << width) - (1 << (width - 1))


def _java_integer_api(name, width, *args):
    half = 1 << (width - 1)
    mask = 2 * half - 1
    a = args[0]
    u = a & mask
    b = args[1] if len(args) == 2 else 0
    v = b & mask
    if name == 'min': return min(a, b)
    if name == 'max': return max(a, b)
    if name == 'compare': return (a > b) - (a < b)
    if name == 'compareUnsigned': return (u > v) - (u < v)
    if name == 'signum': return (a > 0) - (a < 0)
    if name == 'bitCount': return u.bit_count()
    if name == 'numberOfLeadingZeros': return width - u.bit_length()
    if name == 'numberOfTrailingZeros': return (u & -u).bit_length() - 1 if u else width
    if name == 'highestOneBit': result = 1 << (u.bit_length() - 1) if u else 0
    elif name == 'lowestOneBit': result = u & -u
    elif name == 'reverse': result = int(format(u, '0%db' % width)[::-1], 2)
    elif name == 'reverseBytes': result = int.from_bytes(u.to_bytes(width // 8, 'little'), 'big')
    elif name in ('rotateLeft', 'rotateRight'):
        distance = (b if name == 'rotateLeft' else -b) & (width - 1)
        result = (u << distance) | (u >> (width - distance))
    elif name == 'divideUnsigned': result = u // v
    elif name == 'remainderUnsigned': result = u % v
    elif name == 'sum': result = a + b
    elif name == 'abs': result = abs(a)
    elif name == 'floorDiv': result = a // b
    elif name == 'floorMod': result = a % b
    elif name in ('addExact', 'subtractExact', 'multiplyExact', 'incrementExact',
                  'decrementExact', 'negateExact', 'absExact', 'toIntExact'):
        if name == 'addExact': result = a + b
        elif name == 'subtractExact': result = a - b
        elif name == 'multiplyExact': result = a * b
        elif name == 'incrementExact': result = a + 1
        elif name == 'decrementExact': result = a - 1
        elif name == 'negateExact': result = -a
        elif name == 'absExact': result = abs(a)
        else: result = a
        if not -half <= result < half: raise OverflowError('Java exact arithmetic overflow')
        return result
    else: raise ValueError('unknown Java integer API')
    return (result + half) % (2 * half) - half


# These helpers have no external globals; generated programs need no migrator.
def runtime_source():
    return '\n\n' + '\n\n'.join(getsource(fn) for fn in (_java_bits, _java_integer_api)) + '\n\n'


MATH_ARITIES = dict.fromkeys(('min', 'max', 'floorDiv', 'floorMod', 'addExact',
                             'subtractExact', 'multiplyExact'), 2)
MATH_ARITIES.update(dict.fromkeys(('abs', 'absExact', 'negateExact', 'incrementExact',
                                  'decrementExact', 'toIntExact'), 1))
BOX_ARITIES = dict.fromkeys(('min', 'max', 'sum', 'compare', 'compareUnsigned', 'rotateLeft',
                            'rotateRight', 'divideUnsigned', 'remainderUnsigned'), 2)
BOX_ARITIES.update(dict.fromkeys(('signum', 'bitCount', 'numberOfLeadingZeros', 'numberOfTrailingZeros',
                                 'highestOneBit', 'lowestOneBit', 'reverse', 'reverseBytes'), 1))
BOX_INT_RESULTS = frozenset(('compare', 'compareUnsigned', 'signum', 'bitCount',
                             'numberOfLeadingZeros', 'numberOfTrailingZeros'))
