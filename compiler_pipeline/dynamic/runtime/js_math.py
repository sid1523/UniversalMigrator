"""The functions of Math in JavaScript, bit for bit as V8 computes them.

C libraries differ from each other in the last digit; V8 uses fdlibm on every system. The algorithms and constants are those of
fdlibm 5.3: Copyright (C) 1993, 2004 by Sun Microsystems, Inc. All rights reserved. Permission to use, copy, modify, and
distribute this software is freely granted, provided that this notice is preserved.

``ci/make_math.py`` writes the C, C#, Java and Rust runtimes from this file, so it keeps to a small part of Python.
"""
# The shape of fdlibm is kept, so that it can be compared with the original.
# ruff: noqa: C901, D103, E741, INP001, PLR0124, PLR0911, PLR0912, PLR0915, PLR2004, SIM108

from __future__ import annotations

import math
import struct
from math import floor, sqrt

INF = math.inf
NAN = math.nan
LN2_HI = 6.93147180369123816490e-01
LN2_LO = 1.90821492927058770002e-10
LN2 = 6.93147180559945286227e-01
TWO54 = 1.80143985094819840000e16
TWO_OVER_PI = (
    10680707, 7228996, 1387004, 2578385, 16069853, 12639074, 9804092, 4427841, 16666979, 11263675, 12935607, 2387514, 4345298, 14681673, 3074569,
    13734428, 16653803, 1880361, 10960616, 8533493, 3062596, 8710556, 7349940, 6258241, 3772886, 3769171, 3798172, 8675211, 12450088, 3874808,
    9961438, 366607, 15675153, 9132554, 7151469, 3571407, 2607881, 12013382, 4155038, 6285869, 7677882, 13102053, 15825725, 473591, 9065106, 15363067,
    6271263, 9264392, 5636912, 4652155, 7056368, 13614112, 10155062, 1944035, 9527646, 15080200, 6658437, 6231200, 6832269, 16767104, 5075751,
    3212806, 1398474, 7579849, 6349435, 12618859,
)
PI_OVER_2 = (
    1.570796251296997, 7.549789415861596e-08, 5.390302529957765e-15, 3.282003415807913e-22, 1.270655753080676e-29, 1.2293330898111133e-36,
    2.7337005381646456e-44, 2.1674168387780482e-51,
)
PI_MULTIPLES = (
    1073291771, 1074340347, 1074977148, 1075388923, 1075800698, 1076025724, 1076231611, 1076437499, 1076643386, 1076849274, 1076971356, 1077074300,
    1077177244, 1077280187, 1077383131, 1077486075, 1077589019, 1077691962, 1077794906, 1077897850, 1077968460, 1078019932, 1078071404, 1078122876,
    1078174348, 1078225820, 1078277292, 1078328763, 1078380235, 1078431707, 1078483179, 1078534651,
)


def hi(x: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", x))[0] >> 32


def lo(x: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", x))[0] & 0xFFFFFFFF


def words(h: int, l: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", (h & 0xFFFFFFFF) << 32 | l))[0]


# --- generated from here on ---


def k_sin(x: float, y: float, tail: int) -> float:
    if hi(x) & 0x7FFFFFFF < 0x3E400000:
        return x
    z: float = x * x
    v: float = z * x
    r: float = 8.33333333332248946124e-03 + z * (-1.98412698298579493134e-04 + z * (2.75573137070700676789e-06 + z * (-2.50507602534068634195e-08 + z * 1.58969099521155010221e-10)))
    if tail == 0:
        return x + v * (-1.66666666666666324348e-01 + z * r)
    return x - ((z * (0.5 * y - v * r) - y) - v * -1.66666666666666324348e-01)


def k_cos(x: float, y: float) -> float:
    ix: int = hi(x) & 0x7FFFFFFF
    if ix < 0x3E400000:
        return 1.0
    z: float = x * x
    r: float = z * (4.16666666666666019037e-02 + z * (-1.38888888888741095749e-03 + z * (2.48015872894767294178e-05 + z * (-2.75573143513906633035e-07 + z * (2.08757232129817482790e-09 + z * -1.13596475577881948265e-11)))))
    if ix < 0x3FD33333:
        return 1.0 - (0.5 * z - (z * r - x * y))
    q: float = 0.28125
    if ix <= 0x3FE90000:
        q = words(ix - 0x00200000, 0)
    iz: float = 0.5 * z - q
    a: float = 1.0 - q
    return a - (iz - (z * r - x * y))


def k_tan(x: float, y: float, iy: int) -> float:
    hx: int = hi(x)
    ix: int = hx & 0x7FFFFFFF
    if ix < 0x3E300000:
        if ix | lo(x) == 0 and iy == -1:
            return INF
        if iy == 1:
            return x
        w0: float = x + y
        z0: float = words(hi(w0), 0)
        v0: float = y - (z0 - x)
        a0: float = -1.0 / w0
        t0: float = words(hi(a0), 0)
        s0: float = 1.0 + t0 * z0
        return t0 + a0 * (s0 + t0 * v0)
    big: int = 0
    if ix >= 0x3FE59428:
        big = 1
        if hx >= 0x80000000:
            x = -x
            y = -y
        x = (7.85398163397448278999e-01 - x) + (3.06161699786838301793e-17 - y)
        y = 0.0
    z: float = x * x
    w: float = z * z
    r: float = 1.33333333333201242699e-01 + w * (2.18694882948595424599e-02 + w * (3.59207910759131235356e-03 + w * (5.88041240820264096874e-04 + w * (7.81794442939557092300e-05 + w * -1.85586374855275456654e-05))))
    v: float = z * (5.39682539762260521377e-02 + w * (8.86323982359930005737e-03 + w * (1.45620945432529025516e-03 + w * (2.46463134818469906812e-04 + w * (7.14072491382608190305e-05 + w * 2.59073051863633712884e-05)))))
    s: float = z * x
    r = y + z * (s * (r + v) + y)
    r = r + 3.33333333333334091986e-01 * s
    w = x + r
    if big == 1:
        v = float(iy)
        s = 1.0
        if hx >= 0x80000000:
            s = -1.0
        return s * (v - 2.0 * (x - (w * w / (w + v) - r)))
    if iy == 1:
        return w
    z = words(hi(w), 0)
    v = r - (z - x)
    a: float = -1.0 / w
    t: float = words(hi(a), 0)
    s = 1.0 + t * z
    return t + a * (s + t * v)


def scale(x: float, n: int) -> float:
    while n > 1000:
        x = x * words(0x7E700000, 0)
        n = n - 1000
    while n < -1000:
        x = x * words(0x01700000, 0)
        n = n + 1000
    return x * words((n + 1023) << 20, 0)


def rem_huge(x: list, y: list, e0: int, nx: int) -> int:
    f: list = [0.0] * 20
    fq: list = [0.0] * 20
    q: list = [0.0] * 20
    iq: list = [0.0] * 20
    jx: int = nx - 1
    jv: int = 0
    if e0 >= 3:
        jv = (e0 - 3) // 24
    q0: int = e0 - 24 * (jv + 1)
    j: int = jv - jx
    i: int = 0
    k: int = 0
    n: int = 0
    ih: int = 0
    carry: int = 0
    again: int = 1
    fw: float = 0.0
    z: float = 0.0
    while i <= jx + 4:
        if j >= 0:
            f[i] = float(TWO_OVER_PI[j])
        i = i + 1
        j = j + 1
    i = 0
    while i <= 4:
        fw = 0.0
        j = 0
        while j <= jx:
            fw = fw + x[j] * f[jx + i - j]
            j = j + 1
        q[i] = fw
        i = i + 1
    jz: int = 4
    while again == 1:
        again = 0
        i = 0
        j = jz
        z = q[jz]
        while j > 0:
            fw = float(int(5.96046447753906250000e-08 * z))
            iq[i] = float(int(z - 1.67772160000000000000e07 * fw))
            z = q[j - 1] + fw
            i = i + 1
            j = j - 1
        z = scale(z, q0)
        z = z - 8.0 * floor(z * 0.125)
        n = int(z)
        z = z - float(n)
        ih = 0
        if q0 > 0:
            i = int(iq[jz - 1]) >> (24 - q0)
            n = n + i
            iq[jz - 1] = iq[jz - 1] - float(i << (24 - q0))
            ih = int(iq[jz - 1]) >> (23 - q0)
        elif q0 == 0:
            ih = int(iq[jz - 1]) >> 23
        elif z >= 0.5:
            ih = 2
        if ih > 0:
            n = n + 1
            carry = 0
            i = 0
            while i < jz:
                j = int(iq[i])
                if carry == 0:
                    if j != 0:
                        carry = 1
                        iq[i] = float(0x1000000 - j)
                else:
                    iq[i] = float(0xFFFFFF - j)
                i = i + 1
            if q0 == 1:
                iq[jz - 1] = float(int(iq[jz - 1]) & 0x7FFFFF)
            elif q0 == 2:
                iq[jz - 1] = float(int(iq[jz - 1]) & 0x3FFFFF)
            if ih == 2:
                z = 1.0 - z
                if carry != 0:
                    z = z - scale(1.0, q0)
        if z == 0.0:
            j = 0
            i = jz - 1
            while i >= 4:
                j = j | int(iq[i])
                i = i - 1
            if j == 0:
                k = 1
                while iq[4 - k] == 0.0:
                    k = k + 1
                i = jz + 1
                while i <= jz + k:
                    f[jx + i] = float(TWO_OVER_PI[jv + i])
                    fw = 0.0
                    j = 0
                    while j <= jx:
                        fw = fw + x[j] * f[jx + i - j]
                        j = j + 1
                    q[i] = fw
                    i = i + 1
                jz = jz + k
                again = 1
    if z == 0.0:
        jz = jz - 1
        q0 = q0 - 24
        while iq[jz] == 0.0:
            jz = jz - 1
            q0 = q0 - 24
    else:
        z = scale(z, -q0)
        if z >= 1.67772160000000000000e07:
            fw = float(int(5.96046447753906250000e-08 * z))
            iq[jz] = float(int(z - 1.67772160000000000000e07 * fw))
            jz = jz + 1
            q0 = q0 + 24
            iq[jz] = fw
        else:
            iq[jz] = float(int(z))
    fw = scale(1.0, q0)
    i = jz
    while i >= 0:
        q[i] = fw * iq[i]
        fw = fw * 5.96046447753906250000e-08
        i = i - 1
    i = jz
    while i >= 0:
        fw = 0.0
        k = 0
        while k <= 4 and k <= jz - i:
            fw = fw + PI_OVER_2[k] * q[i + k]
            k = k + 1
        fq[jz - i] = fw
        i = i - 1
    fw = 0.0
    i = jz
    while i >= 0:
        fw = fw + fq[i]
        i = i - 1
    y[0] = fw
    if ih != 0:
        y[0] = -fw
    fw = fq[0] - fw
    i = 1
    while i <= jz:
        fw = fw + fq[i]
        i = i + 1
    y[1] = fw
    if ih != 0:
        y[1] = -fw
    return n & 7


def rem_pio2(x: float, y: list) -> int:
    hx: int = hi(x)
    ix: int = hx & 0x7FFFFFFF
    n: int = 0
    i: int = 0
    z: float = 0.0
    w: float = 0.0
    r: float = 0.0
    t: float = 0.0
    if ix <= 0x3FE921FB:
        y[0] = x
        y[1] = 0.0
        return 0
    if ix < 0x4002D97C:
        n = 1
        t = 1.0
        if hx >= 0x80000000:
            n = -1
            t = -1.0
        z = x - t * 1.57079632673412561417e00
        w = t * 6.07710050650619224932e-11
        if ix == 0x3FF921FB:
            z = z - t * 6.07710050630396597660e-11
            w = t * 2.02226624879595063154e-21
        y[0] = z - w
        y[1] = (z - y[0]) - w
        return n
    if ix <= 0x413921FB:
        t = abs(x)
        n = int(t * 6.36619772367581382433e-01 + 0.5)
        z = float(n)
        r = t - z * 1.57079632673412561417e00
        w = z * 6.07710050650619224932e-11
        y[0] = r - w
        if n >= 32 or ix == PI_MULTIPLES[n - 1]:
            i = (ix >> 20) - (hi(y[0]) >> 20 & 0x7FF)
            if i > 16:
                t = r
                w = z * 6.07710050630396597660e-11
                r = t - w
                w = z * 2.02226624879595063154e-21 - ((t - r) - w)
                y[0] = r - w
                i = (ix >> 20) - (hi(y[0]) >> 20 & 0x7FF)
                if i > 49:
                    t = r
                    w = z * 2.02226624871116645580e-21
                    r = t - w
                    w = z * 8.47842766036889956997e-32 - ((t - r) - w)
                    y[0] = r - w
        y[1] = (r - y[0]) - w
        if hx >= 0x80000000:
            y[0] = -y[0]
            y[1] = -y[1]
            return -n
        return n
    if ix >= 0x7FF00000:
        y[0] = NAN
        y[1] = NAN
        return 0
    part: list = [0.0] * 3
    i = (ix >> 20) - 1046
    z = words(ix - (i << 20), lo(x))
    part[0] = float(int(z))
    z = (z - part[0]) * 1.67772160000000000000e07
    part[1] = float(int(z))
    part[2] = (z - part[1]) * 1.67772160000000000000e07
    n = 3
    while part[n - 1] == 0.0:
        n = n - 1
    n = rem_huge(part, y, i, n)
    if hx >= 0x80000000:
        y[0] = -y[0]
        y[1] = -y[1]
        return -n
    return n


def m_sin(x: float) -> float:
    y: list = [0.0] * 2
    n: int = rem_pio2(x, y) & 3
    if n == 0:
        return k_sin(y[0], y[1], 0 if hi(x) & 0x7FFFFFFF <= 0x3FE921FB else 1)
    if n == 1:
        return k_cos(y[0], y[1])
    if n == 2:
        return -k_sin(y[0], y[1], 1)
    return -k_cos(y[0], y[1])


def m_cos(x: float) -> float:
    y: list = [0.0] * 2
    n: int = rem_pio2(x, y) & 3
    if n == 0:
        return k_cos(y[0], y[1])
    if n == 1:
        return -k_sin(y[0], y[1], 1)
    if n == 2:
        return -k_cos(y[0], y[1])
    return k_sin(y[0], y[1], 1)


def m_tan(x: float) -> float:
    y: list = [0.0] * 2
    n: int = rem_pio2(x, y)
    return k_tan(y[0], y[1], 1 - ((n & 1) << 1))


def ratio(z: float) -> float:
    p: float = z * (1.66666666666666657415e-01 + z * (-3.25565818622400915405e-01 + z * (2.01212532134862925881e-01 + z * (-4.00555345006794114027e-02 + z * (7.91534994289814532176e-04 + z * 3.47933107596021167570e-05)))))
    q: float = 1.0 + z * (-2.40339491173441421878e00 + z * (2.02094576023350569471e00 + z * (-6.88283971605453293030e-01 + z * 7.70381505559019352791e-02)))
    return p / q


def m_asin(x: float) -> float:
    a: float = abs(x)
    if not a <= 1.0:
        return NAN
    if a == 1.0:
        return x * 1.57079632679489655800e00 + x * 6.12323399573676603587e-17
    ix: int = hi(a)
    if ix < 0x3FE00000:
        if ix < 0x3E400000:
            return x
        return x + x * ratio(x * x)
    t: float = (1.0 - a) * 0.5
    r: float = ratio(t)
    s: float = sqrt(t)
    w: float = 0.0
    if ix >= 0x3FEF3333:
        t = 1.57079632679489655800e00 - (2.0 * (s + s * r) - 6.12323399573676603587e-17)
    else:
        w = words(hi(s), 0)
        t = 7.85398163397448278999e-01 - ((2.0 * s * r - (6.12323399573676603587e-17 - 2.0 * ((t - w * w) / (s + w)))) - (7.85398163397448278999e-01 - 2.0 * w))
    if x > 0.0:
        return t
    return -t


def m_acos(x: float) -> float:
    if not abs(x) <= 1.0:
        return NAN
    if x == 1.0:
        return 0.0
    if x == -1.0:
        return 3.14159265358979311600e00 + 2.0 * 6.12323399573676603587e-17
    ix: int = hi(x) & 0x7FFFFFFF
    z: float = 0.0
    s: float = 0.0
    if ix < 0x3FE00000:
        if ix <= 0x3C600000:
            return 1.57079632679489655800e00 + 6.12323399573676603587e-17
        return 1.57079632679489655800e00 - (x - (6.12323399573676603587e-17 - x * ratio(x * x)))
    if x < 0.0:
        z = (1.0 + x) * 0.5
        s = sqrt(z)
        return 3.14159265358979311600e00 - 2.0 * (s + (ratio(z) * s - 6.12323399573676603587e-17))
    z = (1.0 - x) * 0.5
    s = sqrt(z)
    d: float = words(hi(s), 0)
    return 2.0 * (d + (ratio(z) * s + (z - d * d) / (s + d)))


def m_atan(x: float) -> float:
    if x != x:
        return x
    ix: int = hi(x) & 0x7FFFFFFF
    a: float = abs(x)
    h: float = 0.0
    l: float = 0.0
    if ix >= 0x44100000:
        a = 1.57079632679489655800e00 + 6.12323399573676603587e-17
        return a if x > 0.0 else -a
    if ix < 0x3FDC0000:
        if ix < 0x3E200000:
            return x
        a = x
    elif ix < 0x3FE60000:
        a = (2.0 * a - 1.0) / (2.0 + a)
        h = 4.63647609000806093515e-01
        l = 2.26987774529616870924e-17
    elif ix < 0x3FF30000:
        a = (a - 1.0) / (a + 1.0)
        h = 7.85398163397448278999e-01
        l = 3.06161699786838301793e-17
    elif ix < 0x40038000:
        a = (a - 1.5) / (1.0 + 1.5 * a)
        h = 9.82793723247329054082e-01
        l = 1.39033110312309984516e-17
    else:
        a = -1.0 / a
        h = 1.57079632679489655800e00
        l = 6.12323399573676603587e-17
    z: float = a * a
    w: float = z * z
    s1: float = z * (3.33333333333329318027e-01 + w * (1.42857142725034663711e-01 + w * (9.09088713343650656196e-02 + w * (6.66107313738753120669e-02 + w * (4.97687799461593236017e-02 + w * 1.62858201153657823623e-02)))))
    s2: float = w * (-1.99999999998764832476e-01 + w * (-1.11111104054623557880e-01 + w * (-7.69187620504482999495e-02 + w * (-5.83357013379057348645e-02 + w * -3.65315727442169155270e-02))))
    if h == 0.0:
        return a - a * (s1 + s2)
    z = h - ((a * (s1 + s2) - l) - a)
    if x < 0.0:
        return -z
    return z


def m_atan2(y: float, x: float) -> float:
    if x != x or y != y:
        return NAN
    left: int = hi(x) >> 31
    down: int = hi(y) >> 31
    a: float = abs(x)
    b: float = abs(y)
    z: float = 0.0
    k: int = (hi(b) >> 20) - (hi(a) >> 20)
    if a == INF and b == INF:
        z = 7.85398163397448278999e-01 if left == 0 else 2.35619449019234483700e00
        return z if down == 0 else -z
    if b == 0.0 or a == INF:
        z = 0.0 if left == 0 else 3.14159265358979311600e00
        return z if down == 0 else -z
    if a == 0.0 or b == INF:
        return 1.57079632679489655800e00 if down == 0 else -1.57079632679489655800e00
    if hi(b) - hi(a) >= 0x3D00000:
        return 1.57079632679489655800e00 if down == 0 else -1.57079632679489655800e00
    if left == 0 or k >= -61:
        z = m_atan(b / a)
    if left == 1:
        z = 3.14159265358979311600e00 - (z - 1.22464679914735317720e-16)
    return z if down == 0 else -z


def m_exp(x: float) -> float:
    if x != x:
        return x
    if x > 7.09782712893383973096e02:
        return INF
    if x < -7.45133219101941108420e02:
        return 0.0
    hx: int = hi(x) & 0x7FFFFFFF
    k: int = 0
    h: float = 0.0
    l: float = 0.0
    a: float = x
    if hx > 0x3FD62E42:
        if hx < 0x3FF0A2B2:
            if x == 1.0:
                return 2.718281828459045
            k = 1 if x > 0.0 else -1
        else:
            k = int(1.44269504088896338700e00 * x + (0.5 if x > 0.0 else -0.5))
        h = x - float(k) * LN2_HI
        l = float(k) * LN2_LO
        a = h - l
    elif hx < 0x3E300000:
        return 1.0 + x
    t: float = a * a
    c: float = a - t * (1.66666666666666019037e-01 + t * (-2.77777777770155933842e-03 + t * (6.61375632143793436117e-05 + t * (-1.65339022054652515390e-06 + t * 4.13813679705723846039e-08))))
    if k == 0:
        return 1.0 - (a * c / (c - 2.0) - a)
    c = 1.0 - ((l - a * c / (2.0 - c)) - h)
    if k == 1024:
        return c * 2.0 * words(0x7FE00000, 0)
    if k >= -1021:
        return c * words(0x3FF00000 + (k << 20), 0)
    return c * words(0x3FF00000 + ((k + 1000) << 20), 0) * 9.33263618503218878990e-302


def m_expm1(x: float) -> float:
    if x != x:
        return x
    if x > 7.09782712893383973096e02:
        return INF
    hx: int = hi(x) & 0x7FFFFFFF
    if x < 0.0 and hx >= 0x4043687A:
        return -1.0
    k: int = 0
    h: float = 0.0
    l: float = 0.0
    c: float = 0.0
    a: float = x
    if hx > 0x3FD62E42:
        if hx < 0x3FF0A2B2:
            k = 1 if x > 0.0 else -1
        else:
            k = int(1.44269504088896338700e00 * x + (0.5 if x > 0.0 else -0.5))
        h = x - float(k) * LN2_HI
        l = float(k) * LN2_LO
        a = h - l
        c = (h - a) - l
    elif hx < 0x3C900000:
        return x
    f: float = 0.5 * a
    s: float = a * f
    r: float = 1.0 + s * (-3.33333333333331316428e-02 + s * (1.58730158725481460165e-03 + s * (-7.93650757867487942473e-05 + s * (4.00821782732936239552e-06 + s * -2.01099218183624371326e-07))))
    t: float = 3.0 - r * f
    e: float = s * ((r - t) / (6.0 - a * t))
    if k == 0:
        return a - (a * e - s)
    e = a * (e - c) - c
    e = e - s
    if k == -1:
        return 0.5 * (a - e) - 0.5
    if k == 1:
        if a < -0.25:
            return -2.0 * (e - (a + 0.5))
        return 1.0 + 2.0 * (a - e)
    if k <= -2 or k > 56:
        t = 1.0 - (e - a)
        if k == 1024:
            return t * 2.0 * words(0x7FE00000, 0) - 1.0
        return t * words(0x3FF00000 + (k << 20), 0) - 1.0
    if k < 20:
        t = words(0x3FF00000 - (0x200000 >> k), 0) - (e - a)
    else:
        t = a - (e + words((0x3FF - k) << 20, 0)) + 1.0
    return t * words(0x3FF00000 + (k << 20), 0)


def m_log(x: float) -> float:
    if x != x or x == INF:
        return x
    if x == 0.0:
        return -INF
    if x < 0.0:
        return NAN
    k: int = 0
    if hi(x) < 0x00100000:
        k = -54
        x = x * TWO54
    hx: int = hi(x)
    k = k + (hx >> 20) - 1023
    hx = hx & 0xFFFFF
    i: int = (hx + 0x95F64) & 0x100000
    x = words(hx | (i ^ 0x3FF00000), lo(x))
    k = k + (i >> 20)
    f: float = x - 1.0
    d: float = float(k)
    r: float = 0.0
    if 0xFFFFF & (2 + hx) < 3:
        if f == 0.0:
            return d * LN2_HI + d * LN2_LO
        r = f * f * (0.5 - 0.33333333333333333 * f)
        if k == 0:
            return f - r
        return d * LN2_HI - ((r - d * LN2_LO) - f)
    s: float = f / (2.0 + f)
    z: float = s * s
    w: float = z * z
    t1: float = w * (3.999999999940941908e-01 + w * (2.222219843214978396e-01 + w * 1.531383769920937332e-01))
    t2: float = z * (6.666666666666735130e-01 + w * (2.857142874366239149e-01 + w * (1.818357216161805012e-01 + w * 1.479819860511658591e-01)))
    r = t2 + t1
    if hx - 0x6147A | 0x6B851 - hx > 0:
        w = 0.5 * f * f
        if k == 0:
            return f - (w - s * (w + r))
        return d * LN2_HI - ((w - (s * (w + r) + d * LN2_LO)) - f)
    if k == 0:
        return f - s * (f - r)
    return d * LN2_HI - ((s * (f - r) - d * LN2_LO) - f)


def m_log1p(x: float) -> float:
    if x != x or x == INF:
        return x
    if x == -1.0:
        return -INF
    if x < -1.0:
        return NAN
    ax: int = hi(x) & 0x7FFFFFFF
    k: int = 1
    hu: int = 1
    f: float = 0.0
    c: float = 0.0
    u: float = 0.0
    if x < 0.41422:
        if ax < 0x3E200000:
            if ax < 0x3C900000:
                return x
            return x - x * x * 0.5
        if x > 0.0 or hi(x) <= 0xBFD2BEC3:
            k = 0
            f = x
    if k != 0:
        if ax < 0x43400000:
            u = 1.0 + x
            k = (hi(u) >> 20) - 1023
            c = (1.0 - (u - x)) if k > 0 else (x - (u - 1.0))
            c = c / u
        else:
            u = x
            k = (hi(u) >> 20) - 1023
            c = 0.0
        hu = hi(u) & 0xFFFFF
        if hu < 0x6A09E:
            u = words(hu | 0x3FF00000, lo(u))
        else:
            k = k + 1
            u = words(hu | 0x3FE00000, lo(u))
            hu = (0x100000 - hu) >> 2
        f = u - 1.0
    d: float = float(k)
    h: float = 0.5 * f * f
    r: float = 0.0
    if hu == 0:
        if f == 0.0:
            if k == 0:
                return 0.0
            c = c + d * LN2_LO
            return d * LN2_HI + c
        r = h * (1.0 - 0.66666666666666666 * f)
        if k == 0:
            return f - r
        return d * LN2_HI - ((r - (d * LN2_LO + c)) - f)
    s: float = f / (2.0 + f)
    z: float = s * s
    r = z * (6.666666666666735130e-01 + z * (3.999999999940941908e-01 + z * (2.857142874366239149e-01 + z * (2.222219843214978396e-01 + z * (1.818357216161805012e-01 + z * (1.531383769920937332e-01 + z * 1.479819860511658591e-01))))))
    if k == 0:
        return f - (h - s * (h + r))
    return d * LN2_HI - ((h - (s * (h + r) + (d * LN2_LO + c))) - f)


def m_log2(x: float) -> float:
    if x != x or x == INF:
        return x
    if x == 0.0:
        return -INF
    if x < 0.0:
        return NAN
    k: int = 0
    if hi(x) < 0x00100000:
        k = -54
        x = x * TWO54
    if x == 1.0:
        return 0.0
    hx: int = hi(x)
    k = k + (hx >> 20) - 1023
    hx = hx & 0xFFFFF
    i: int = (hx + 0x95F64) & 0x100000
    x = words(hx | (i ^ 0x3FF00000), lo(x))
    k = k + (i >> 20)
    y: float = float(k)
    f: float = x - 1.0
    h: float = 0.5 * f * f
    s: float = f / (2.0 + f)
    z: float = s * s
    w: float = z * z
    t1: float = w * (3.999999999940941908e-01 + w * (2.222219843214978396e-01 + w * 1.531383769920937332e-01))
    t2: float = z * (6.666666666666735130e-01 + w * (2.857142874366239149e-01 + w * (1.818357216161805012e-01 + w * 1.479819860511658591e-01)))
    r: float = s * (h + (t2 + t1))
    a: float = words(hi(f - h), 0)
    b: float = (f - a) - h + r
    vh: float = a * 1.44269504072144627571e00
    vl: float = (b + a) * 1.67517131648865118353e-10 + b * 1.44269504072144627571e00
    w = y + vh
    vl = vl + ((y - w) + vh)
    return vl + w


def m_log10(x: float) -> float:
    if x != x or x == INF:
        return x
    if x == 0.0:
        return -INF
    if x < 0.0:
        return NAN
    k: int = 0
    if hi(x) < 0x00100000:
        k = -54
        x = x * TWO54
    hx: int = hi(x)
    k = k + (hx >> 20) - 1023
    i: int = 1 if k < 0 else 0
    y: float = float(k + i)
    x = words((hx & 0xFFFFF) | ((0x3FF - i) << 20), lo(x))
    return y * 3.69423907715893078616e-13 + 4.34294481903251816668e-01 * m_log(x) + y * 3.01029995663611771306e-01


def m_sinh(x: float) -> float:
    if x != x or abs(x) == INF:
        return x
    h: float = -0.5 if x < 0.0 else 0.5
    a: float = abs(x)
    t: float = 0.0
    if a < 22.0:
        if a < 3.725290298461914e-09:
            return x
        t = m_expm1(a)
        if a < 1.0:
            return h * (2.0 * t - t * t / (t + 1.0))
        return h * (t + t / (t + 1.0))
    if a < 709.7822265625:
        return h * m_exp(a)
    if a <= 710.4758600739439:
        t = m_exp(0.5 * a)
        return h * t * t
    return x * INF


def m_cosh(x: float) -> float:
    a: float = abs(x)
    if a != a or a == INF:
        return a
    ix: int = hi(a)
    t: float = 0.0
    if ix < 0x3FD62E43:
        t = m_expm1(a)
        if ix < 0x3C800000:
            return 1.0 + t
        return 1.0 + t * t / (1.0 + t + (1.0 + t))
    if ix < 0x40360000:
        t = m_exp(a)
        return 0.5 * t + 0.5 / t
    if ix < 0x40862E42:
        return 0.5 * m_exp(a)
    if a <= 710.4758600739439:
        t = m_exp(0.5 * a)
        return 0.5 * t * t
    return INF


def m_tanh(x: float) -> float:
    if x != x:
        return x
    a: float = abs(x)
    z: float = 1.0
    t: float = 0.0
    if a < 22.0:
        if a < 3.725290298461914e-09:
            return x
        if a >= 1.0:
            t = m_expm1(2.0 * a)
            z = 1.0 - 2.0 / (t + 2.0)
        else:
            t = m_expm1(-2.0 * a)
            z = -t / (t + 2.0)
    return -z if x < 0.0 else z


def m_asinh(x: float) -> float:
    if x != x or abs(x) == INF:
        return x
    ix: int = hi(x) & 0x7FFFFFFF
    a: float = abs(x)
    t: float = 0.0
    if ix < 0x3E300000:
        return x
    if ix > 0x41B00000:
        a = m_log(a) + LN2
    elif ix > 0x40000000:
        a = m_log(2.0 * a + 1.0 / (sqrt(x * x + 1.0) + a))
    else:
        t = x * x
        a = m_log1p(a + t / (1.0 + sqrt(1.0 + t)))
    return -a if x < 0.0 else a


def m_acosh(x: float) -> float:
    if not x >= 1.0:
        return NAN
    if x == INF:
        return x
    if x == 1.0:
        return 0.0
    hx: int = hi(x)
    t: float = 0.0
    if hx >= 0x41B00000:
        return m_log(x) + LN2
    if hx > 0x40000000:
        t = x * x
        return m_log(2.0 * x - 1.0 / (x + sqrt(t - 1.0)))
    t = x - 1.0
    return m_log1p(t + sqrt(2.0 * t + t * t))


def m_atanh(x: float) -> float:
    a: float = abs(x)
    if not a <= 1.0:
        return NAN
    if a == 1.0:
        return x * INF
    if a < 3.725290298461914e-09:
        return x
    t: float = 0.0
    if a < 0.5:
        t = a + a
        t = 0.5 * m_log1p(t + t * a / (1.0 - a))
    else:
        t = 0.5 * m_log1p((a + a) / (1.0 - a))
    return -t if x < 0.0 else t


def m_cbrt(x: float) -> float:
    if x == 0.0 or x != x or abs(x) == INF:
        return x
    a: float = abs(x)
    t: float = 0.0
    if hi(a) < 0x00100000:
        t = words(hi(a * TWO54) // 3 + 696219795, 0)
    else:
        t = words(hi(a) // 3 + 715094163, 0)
    r: float = t * t * (t / a)
    t = t * (1.87595182427177009643 + r * (-1.88497979543377169875 + r * 1.621429720105354466140) + r * r * r * (-0.758397934778766047437 + r * 0.145996192886612446982))
    h: int = hi(t)
    l: int = lo(t)
    if l >= 0x80000000:
        h = h + 1
    t = words(h, (l + 0x80000000) & 0xC0000000)
    r = a / (t * t)
    r = (r - t) / (t + t + r)
    t = t + t * r
    return -t if x < 0.0 else t


def m_pow(x: float, y: float) -> float:
    if y == 0.0:
        return 1.0
    if x != x or y != y:
        return NAN
    a: float = abs(x)
    b: float = abs(y)
    if b == INF:
        if a == 1.0:
            return NAN
        if a > 1.0:
            return INF if y > 0.0 else 0.0
        return INF if y < 0.0 else 0.0
    odd: int = 0
    if b < 9007199254740992.0 and b == floor(b) and int(b) & 1 == 1:
        odd = 1
    neg: int = hi(x) >> 31
    if y == 1.0:
        return x
    if y == 2.0:
        return x * x
    if y == 0.5 and neg == 0:
        return sqrt(x)
    sign: float = -1.0 if neg == 1 and odd == 1 else 1.0
    if a == 0.0:
        return sign * (0.0 if y > 0.0 else INF)
    if a == INF:
        return sign * (INF if y > 0.0 else 0.0)
    if neg == 1 and b != floor(b):
        return NAN
    if y == -1.0:
        return 1.0 / x if a > 5.562684646268003e-309 else sign * INF
    if a == 1.0:
        return sign
    ix: int = hi(a)
    iy: int = hi(b)
    t: float = 0.0
    t1: float = 0.0
    t2: float = 0.0
    u: float = 0.0
    v: float = 0.0
    w: float = 0.0
    n: int = 0
    j: int = 0
    k: int = 0
    if iy > 0x41E00000 and (iy > 0x43F00000 or ix < 0x3FEFFFFF or ix > 0x3FF00000):
        return sign * (INF if (a > 1.0) == (y > 0.0) else 0.0)
    if iy > 0x41E00000:
        t = a - 1.0
        w = t * t * (0.5 - t * (0.3333333333333333333333 - t * 0.25))
        u = 1.44269502162933349609e00 * t
        v = t * 1.92596299112661746887e-08 - w * 1.44269504088896338700e00
        t1 = words(hi(u + v), 0)
        t2 = v - (t1 - u)
    else:
        if ix < 0x00100000:
            a = a * 9007199254740992.0
            n = -53
            ix = hi(a)
        n = n + (ix >> 20) - 0x3FF
        j = ix & 0xFFFFF
        ix = j | 0x3FF00000
        if j > 0x3988E:
            if j < 0xBB67A:
                k = 1
            else:
                n = n + 1
                ix = ix - 0x00100000
        a = words(ix, lo(a))
        bp: float = 1.5 if k == 1 else 1.0
        dh: float = 5.84962487220764160156e-01 if k == 1 else 0.0
        dl: float = 1.35003920212974897128e-08 if k == 1 else 0.0
        u = a - bp
        v = 1.0 / (a + bp)
        ss: float = u * v
        sh: float = words(hi(ss), 0)
        th: float = words(((ix >> 1) | 0x20000000) + 0x00080000 + (k << 18), 0)
        tl: float = a - (th - bp)
        sl: float = v * ((u - sh * th) - sh * tl)
        s2: float = ss * ss
        r: float = s2 * s2 * (5.99999999999994648725e-01 + s2 * (4.28571428578550184252e-01 + s2 * (3.33333329818377432918e-01 + s2 * (2.72728123808534006489e-01 + s2 * (2.30660745775561754067e-01 + s2 * 2.06975017800338417784e-01)))))
        r = r + sl * (sh + ss)
        s2 = sh * sh
        th = words(hi(3.0 + s2 + r), 0)
        tl = r - ((th - 3.0) - s2)
        u = sh * th
        v = sl * th + tl * ss
        w = words(hi(u + v), 0)
        tl = v - (w - u)
        u = 9.61796700954437255859e-01 * w
        v = -7.02846165095275826516e-09 * w + tl * 9.61796693925975554329e-01 + dl
        t = float(n)
        t1 = words(hi(((u + v) + dh) + t), 0)
        t2 = v - (((t1 - t) - dh) - u)
    w = words(hi(y), 0)
    v = (y - w) * t1 + y * t2
    u = w * t1
    t = v + u
    if t >= 1024.0 and (t > 1024.0 or v + 8.0085662595372944372e-17 > t - u):
        return sign * INF
    if t <= -1075.0 and (t < -1075.0 or v <= t - u):
        return sign * 0.0
    j = hi(t)
    ix = j & 0x7FFFFFFF
    n = 0
    if ix > 0x3FE00000:
        n = j + (0x00100000 >> ((ix >> 20) - 0x3FE))
        k = ((n & 0x7FFFFFFF) >> 20) - 0x3FF
        t = words(n & (0xFFFFFFFF ^ (0xFFFFF >> k)), 0)
        n = ((n & 0xFFFFF) | 0x00100000) >> (20 - k)
        if j >= 0x80000000:
            n = -n
        u = u - t
    t = words(hi(v + u), 0)
    a = t * 6.93147182464599609375e-01
    b = (v - (t - u)) * LN2 + t * -1.90465429995776804525e-09
    w = a + b
    v = b - (w - a)
    t = w * w
    t1 = w - t * (1.66666666666666019037e-01 + t * (-2.77777777770155933842e-03 + t * (6.61375632143793436117e-05 + t * (-1.65339022054652515390e-06 + t * 4.13813679705723846039e-08))))
    t = 1.0 - (w * t1 / ((t1 - 2.0) - (v + w * v)) - w)  # V8 divides by the whole; fdlibm subtracts after the division
    j = hi(t) + (n << 20)
    if j < 0x00100000:
        t = scale(t, n)
    else:
        t = words(j, lo(t))
    return sign * t
