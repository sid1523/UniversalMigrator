// Written by ci/make_math.py from js_math.py: Math of JavaScript, bit for bit as V8 computes it.
// The algorithms are those of fdlibm 5.3: Copyright (C) 1993, 2004 by Sun Microsystems, Inc. All rights reserved. Permission to
// use, copy, modify, and distribute this software is freely granted, provided that this notice is preserved.

fn hi(x: f64) -> i64 { (x.to_bits() >> 32) as i64 }
fn lo(x: f64) -> i64 { (x.to_bits() & 0xFFFF_FFFF) as i64 }
fn words(h: i64, l: i64) -> f64 { f64::from_bits((h as u64) << 32 | l as u64) }
const LN2_HI: f64 = 0.6931471803691238;
const LN2_LO: f64 = 1.9082149292705877e-10;
const LN2: f64 = 0.6931471805599453;
const TWO54: f64 = 1.8014398509481984e+16;
const TWO_OVER_PI: [i64; 66] = [0xa2f983, 0x6e4e44, 0x1529fc, 0x2757d1, 0xf534dd, 0xc0db62, 0x95993c, 0x439041,
    0xfe5163, 0xabdebb, 0xc561b7, 0x246e3a, 0x424dd2, 0xe00649, 0x2eea09, 0xd1921c,
    0xfe1deb, 0x1cb129, 0xa73ee8, 0x8235f5, 0x2ebb44, 0x84e99c, 0x7026b4, 0x5f7e41,
    0x3991d6, 0x398353, 0x39f49c, 0x845f8b, 0xbdf928, 0x3b1ff8, 0x97ffde, 0x5980f,
    0xef2f11, 0x8b5a0a, 0x6d1f6d, 0x367ecf, 0x27cb09, 0xb74f46, 0x3f669e, 0x5fea2d,
    0x7527ba, 0xc7ebe5, 0xf17b3d, 0x739f7, 0x8a5292, 0xea6bfb, 0x5fb11f, 0x8d5d08,
    0x560330, 0x46fc7b, 0x6babf0, 0xcfbc20, 0x9af436, 0x1da9e3, 0x91615e, 0xe61b08,
    0x659985, 0x5f14a0, 0x68408d, 0xffd880, 0x4d7327, 0x310606, 0x1556ca, 0x73a8c9,
    0x60e27b, 0xc08c6b];
const PI_OVER_2: [f64; 8] = [1.570796251296997, 7.549789415861596e-08, 5.390302529957765e-15, 3.282003415807913e-22, 1.270655753080676e-29, 1.2293330898111133e-36, 2.7337005381646456e-44, 2.1674168387780482e-51];
const PI_MULTIPLES: [i64; 32] = [0x3ff921fb, 0x400921fb, 0x4012d97c, 0x401921fb, 0x401f6a7a, 0x4022d97c, 0x4025fdbb, 0x402921fb,
    0x402c463a, 0x402f6a7a, 0x4031475c, 0x4032d97c, 0x40346b9c, 0x4035fdbb, 0x40378fdb, 0x403921fb,
    0x403ab41b, 0x403c463a, 0x403dd85a, 0x403f6a7a, 0x40407e4c, 0x4041475c, 0x4042106c, 0x4042d97c,
    0x4043a28c, 0x40446b9c, 0x404534ac, 0x4045fdbb, 0x4046c6cb, 0x40478fdb, 0x404858eb, 0x404921fb];

fn k_sin(mut x: f64, mut y: f64, mut tail: i64) -> f64 {
    if (hi(x) & 0x7fffffff) < 0x3e400000 {
        return x;
    }
    let mut z: f64 = x * x;
    let mut v: f64 = z * x;
    let mut r: f64 = 0.00833333333332249 + z * (-0.0001984126982985795 + z * (2.7557313707070068e-06 + z * (-2.5050760253406863e-08 + z * 1.58969099521155e-10)));
    if tail == 0 {
        return x + v * (-0.16666666666666632 + z * r);
    }
    return x - (z * (0.5 * y - v * r) - y - v * (-0.16666666666666632));
}

fn k_cos(mut x: f64, mut y: f64) -> f64 {
    let mut ix: i64 = hi(x) & 0x7fffffff;
    if ix < 0x3e400000 {
        return 1.0;
    }
    let mut z: f64 = x * x;
    let mut r: f64 = z * (0.0416666666666666 + z * (-0.001388888888887411 + z * (2.480158728947673e-05 + z * (-2.7557314351390663e-07 + z * (2.087572321298175e-09 + z * (-1.1359647557788195e-11))))));
    if ix < 0x3fd33333 {
        return 1.0 - (0.5 * z - (z * r - x * y));
    }
    let mut q: f64 = 0.28125;
    if ix <= 0x3fe90000 {
        q = words(ix - 0x200000, 0);
    }
    let mut iz: f64 = 0.5 * z - q;
    let mut a: f64 = 1.0 - q;
    return a - (iz - (z * r - x * y));
}

fn k_tan(mut x: f64, mut y: f64, mut iy: i64) -> f64 {
    let mut hx: i64 = hi(x);
    let mut ix: i64 = hx & 0x7fffffff;
    if ix < 0x3e300000 {
        if (ix | lo(x)) == 0 && iy == -1 {
            return f64::INFINITY;
        }
        if iy == 1 {
            return x;
        }
        let mut w0: f64 = x + y;
        let mut z0: f64 = words(hi(w0), 0);
        let mut v0: f64 = y - (z0 - x);
        let mut a0: f64 = -1.0 / w0;
        let mut t0: f64 = words(hi(a0), 0);
        let mut s0: f64 = 1.0 + t0 * z0;
        return t0 + a0 * (s0 + t0 * v0);
    }
    let mut big: i64 = 0;
    if ix >= 0x3fe59428 {
        big = 1;
        if hx >= 0x80000000 {
            x = -x;
            y = -y;
        }
        x = 0.7853981633974483 - x + (3.061616997868383e-17 - y);
        y = 0.0;
    }
    let mut z: f64 = x * x;
    let mut w: f64 = z * z;
    let mut r: f64 = 0.13333333333320124 + w * (0.021869488294859542 + w * (0.0035920791075913124 + w * (0.0005880412408202641 + w * (7.817944429395571e-05 + w * (-1.8558637485527546e-05)))));
    let mut v: f64 = z * (0.05396825397622605 + w * (0.0088632398235993 + w * (0.0014562094543252903 + w * (0.0002464631348184699 + w * (7.140724913826082e-05 + w * 2.590730518636337e-05)))));
    let mut s: f64 = z * x;
    r = y + z * (s * (r + v) + y);
    r = r + 0.3333333333333341 * s;
    w = x + r;
    if big == 1 {
        v = ((iy) as f64);
        s = 1.0;
        if hx >= 0x80000000 {
            s = -1.0;
        }
        return s * (v - 2.0 * (x - (w * w / (w + v) - r)));
    }
    if iy == 1 {
        return w;
    }
    z = words(hi(w), 0);
    v = r - (z - x);
    let mut a: f64 = -1.0 / w;
    let mut t: f64 = words(hi(a), 0);
    s = 1.0 + t * z;
    return t + a * (s + t * v);
}

fn scale(mut x: f64, mut n: i64) -> f64 {
    while n > 1000 {
        x = x * words(0x7e700000, 0);
        n = n - 1000;
    }
    while n < -1000 {
        x = x * words(0x1700000, 0);
        n = n + 1000;
    }
    return x * words((n + 1023) * (1i64 << 20), 0);
}

fn rem_huge(x: &mut [f64], y: &mut [f64], mut e0: i64, mut nx: i64) -> i64 {
    let mut f = [0.0f64; 20];
    let mut fq = [0.0f64; 20];
    let mut q = [0.0f64; 20];
    let mut iq = [0.0f64; 20];
    let mut jx: i64 = nx - 1;
    let mut jv: i64 = 0;
    if e0 >= 3 {
        jv = (e0 - 3) / 24;
    }
    let mut q0: i64 = e0 - 24 * (jv + 1);
    let mut j: i64 = jv - jx;
    let mut i: i64 = 0;
    let mut k: i64 = 0;
    let mut n: i64 = 0;
    let mut ih: i64 = 0;
    let mut carry: i64 = 0;
    let mut again: i64 = 1;
    let mut fw: f64 = 0.0;
    let mut z: f64 = 0.0;
    while i <= jx + 4 {
        if j >= 0 {
            f[(i) as usize] = ((TWO_OVER_PI[(j) as usize]) as f64);
        }
        i = i + 1;
        j = j + 1;
    }
    i = 0;
    while i <= 4 {
        fw = 0.0;
        j = 0;
        while j <= jx {
            fw = fw + x[(j) as usize] * f[(jx + i - j) as usize];
            j = j + 1;
        }
        q[(i) as usize] = fw;
        i = i + 1;
    }
    let mut jz: i64 = 4;
    while again == 1 {
        again = 0;
        i = 0;
        j = jz;
        z = q[(jz) as usize];
        while j > 0 {
            fw = ((((5.960464477539063e-08 * z) as i64)) as f64);
            iq[(i) as usize] = ((((z - 16777216.0 * fw) as i64)) as f64);
            z = q[(j - 1) as usize] + fw;
            i = i + 1;
            j = j - 1;
        }
        z = scale(z, q0);
        z = z - 8.0 * f64::floor(z * 0.125);
        n = ((z) as i64);
        z = z - ((n) as f64);
        ih = 0;
        if q0 > 0 {
            i = ((iq[(jz - 1) as usize]) as i64) >> (24 - q0);
            n = n + i;
            iq[(jz - 1) as usize] = iq[(jz - 1) as usize] - ((i * (1i64 << (24 - q0))) as f64);
            ih = ((iq[(jz - 1) as usize]) as i64) >> (23 - q0);
        } else if q0 == 0 {
            ih = ((iq[(jz - 1) as usize]) as i64) >> 23;
        } else if z >= 0.5 {
            ih = 2;
        }
        if ih > 0 {
            n = n + 1;
            carry = 0;
            i = 0;
            while i < jz {
                j = ((iq[(i) as usize]) as i64);
                if carry == 0 {
                    if j != 0 {
                        carry = 1;
                        iq[(i) as usize] = ((0x1000000 - j) as f64);
                    }
                } else {
                    iq[(i) as usize] = ((0xffffff - j) as f64);
                }
                i = i + 1;
            }
            if q0 == 1 {
                iq[(jz - 1) as usize] = ((((iq[(jz - 1) as usize]) as i64) & 0x7fffff) as f64);
            } else if q0 == 2 {
                iq[(jz - 1) as usize] = ((((iq[(jz - 1) as usize]) as i64) & 0x3fffff) as f64);
            }
            if ih == 2 {
                z = 1.0 - z;
                if carry != 0 {
                    z = z - scale(1.0, q0);
                }
            }
        }
        if z == 0.0 {
            j = 0;
            i = jz - 1;
            while i >= 4 {
                j = j | ((iq[(i) as usize]) as i64);
                i = i - 1;
            }
            if j == 0 {
                k = 1;
                while iq[(4 - k) as usize] == 0.0 {
                    k = k + 1;
                }
                i = jz + 1;
                while i <= jz + k {
                    f[(jx + i) as usize] = ((TWO_OVER_PI[(jv + i) as usize]) as f64);
                    fw = 0.0;
                    j = 0;
                    while j <= jx {
                        fw = fw + x[(j) as usize] * f[(jx + i - j) as usize];
                        j = j + 1;
                    }
                    q[(i) as usize] = fw;
                    i = i + 1;
                }
                jz = jz + k;
                again = 1;
            }
        }
    }
    if z == 0.0 {
        jz = jz - 1;
        q0 = q0 - 24;
        while iq[(jz) as usize] == 0.0 {
            jz = jz - 1;
            q0 = q0 - 24;
        }
    } else {
        z = scale(z, -q0);
        if z >= 16777216.0 {
            fw = ((((5.960464477539063e-08 * z) as i64)) as f64);
            iq[(jz) as usize] = ((((z - 16777216.0 * fw) as i64)) as f64);
            jz = jz + 1;
            q0 = q0 + 24;
            iq[(jz) as usize] = fw;
        } else {
            iq[(jz) as usize] = ((((z) as i64)) as f64);
        }
    }
    fw = scale(1.0, q0);
    i = jz;
    while i >= 0 {
        q[(i) as usize] = fw * iq[(i) as usize];
        fw = fw * 5.960464477539063e-08;
        i = i - 1;
    }
    i = jz;
    while i >= 0 {
        fw = 0.0;
        k = 0;
        while k <= 4 && k <= jz - i {
            fw = fw + PI_OVER_2[(k) as usize] * q[(i + k) as usize];
            k = k + 1;
        }
        fq[(jz - i) as usize] = fw;
        i = i - 1;
    }
    fw = 0.0;
    i = jz;
    while i >= 0 {
        fw = fw + fq[(i) as usize];
        i = i - 1;
    }
    y[0] = fw;
    if ih != 0 {
        y[0] = -fw;
    }
    fw = fq[0] - fw;
    i = 1;
    while i <= jz {
        fw = fw + fq[(i) as usize];
        i = i + 1;
    }
    y[1] = fw;
    if ih != 0 {
        y[1] = -fw;
    }
    return n & 7;
}

fn rem_pio2(mut x: f64, y: &mut [f64]) -> i64 {
    let mut hx: i64 = hi(x);
    let mut ix: i64 = hx & 0x7fffffff;
    let mut n: i64 = 0;
    let mut i: i64 = 0;
    let mut z: f64 = 0.0;
    let mut w: f64 = 0.0;
    let mut r: f64 = 0.0;
    let mut t: f64 = 0.0;
    if ix <= 0x3fe921fb {
        y[0] = x;
        y[1] = 0.0;
        return 0;
    }
    if ix < 0x4002d97c {
        n = 1;
        t = 1.0;
        if hx >= 0x80000000 {
            n = -1;
            t = -1.0;
        }
        z = x - t * 1.5707963267341256;
        w = t * 6.077100506506192e-11;
        if ix == 0x3ff921fb {
            z = z - t * 6.077100506303966e-11;
            w = t * 2.0222662487959506e-21;
        }
        y[0] = z - w;
        y[1] = z - y[0] - w;
        return n;
    }
    if ix <= 0x413921fb {
        t = f64::abs(x);
        n = ((t * 0.6366197723675814 + 0.5) as i64);
        z = ((n) as f64);
        r = t - z * 1.5707963267341256;
        w = z * 6.077100506506192e-11;
        y[0] = r - w;
        if n >= 32 || ix == PI_MULTIPLES[(n - 1) as usize] {
            i = (ix >> 20) - ((hi(y[0]) >> 20) & 2047);
            if i > 16 {
                t = r;
                w = z * 6.077100506303966e-11;
                r = t - w;
                w = z * 2.0222662487959506e-21 - (t - r - w);
                y[0] = r - w;
                i = (ix >> 20) - ((hi(y[0]) >> 20) & 2047);
                if i > 49 {
                    t = r;
                    w = z * 2.0222662487111665e-21;
                    r = t - w;
                    w = z * 8.4784276603689e-32 - (t - r - w);
                    y[0] = r - w;
                }
            }
        }
        y[1] = r - y[0] - w;
        if hx >= 0x80000000 {
            y[0] = -y[0];
            y[1] = -y[1];
            return -n;
        }
        return n;
    }
    if ix >= 0x7ff00000 {
        y[0] = f64::NAN;
        y[1] = f64::NAN;
        return 0;
    }
    let mut part = [0.0f64; 3];
    i = (ix >> 20) - 1046;
    z = words(ix - (i * (1i64 << 20)), lo(x));
    part[0] = ((((z) as i64)) as f64);
    z = (z - part[0]) * 16777216.0;
    part[1] = ((((z) as i64)) as f64);
    part[2] = (z - part[1]) * 16777216.0;
    n = 3;
    while part[(n - 1) as usize] == 0.0 {
        n = n - 1;
    }
    n = rem_huge(&mut part, y, i, n);
    if hx >= 0x80000000 {
        y[0] = -y[0];
        y[1] = -y[1];
        return -n;
    }
    return n;
}

pub fn m_sin(mut x: f64) -> f64 {
    let mut y = [0.0f64; 2];
    let mut n: i64 = rem_pio2(x, &mut y) & 3;
    if n == 0 {
        return k_sin(y[0], y[1], if (hi(x) & 0x7fffffff) <= 0x3fe921fb { 0 } else { 1 });
    }
    if n == 1 {
        return k_cos(y[0], y[1]);
    }
    if n == 2 {
        return -k_sin(y[0], y[1], 1);
    }
    return -k_cos(y[0], y[1]);
}

pub fn m_cos(mut x: f64) -> f64 {
    let mut y = [0.0f64; 2];
    let mut n: i64 = rem_pio2(x, &mut y) & 3;
    if n == 0 {
        return k_cos(y[0], y[1]);
    }
    if n == 1 {
        return -k_sin(y[0], y[1], 1);
    }
    if n == 2 {
        return -k_cos(y[0], y[1]);
    }
    return k_sin(y[0], y[1], 1);
}

pub fn m_tan(mut x: f64) -> f64 {
    let mut y = [0.0f64; 2];
    let mut n: i64 = rem_pio2(x, &mut y);
    return k_tan(y[0], y[1], 1 - ((n & 1) * (1i64 << 1)));
}

fn ratio(mut z: f64) -> f64 {
    let mut p: f64 = z * (0.16666666666666666 + z * (-0.3255658186224009 + z * (0.20121253213486293 + z * (-0.04005553450067941 + z * (0.0007915349942898145 + z * 3.479331075960212e-05)))));
    let mut q: f64 = 1.0 + z * (-2.403394911734414 + z * (2.0209457602335057 + z * (-0.6882839716054533 + z * 0.07703815055590194)));
    return p / q;
}

pub fn m_asin(mut x: f64) -> f64 {
    let mut a: f64 = f64::abs(x);
    if !(a <= 1.0) {
        return f64::NAN;
    }
    if a == 1.0 {
        return x * 1.5707963267948966 + x * 6.123233995736766e-17;
    }
    let mut ix: i64 = hi(a);
    if ix < 0x3fe00000 {
        if ix < 0x3e400000 {
            return x;
        }
        return x + x * ratio(x * x);
    }
    let mut t: f64 = (1.0 - a) * 0.5;
    let mut r: f64 = ratio(t);
    let mut s: f64 = f64::sqrt(t);
    let mut w: f64 = 0.0;
    if ix >= 0x3fef3333 {
        t = 1.5707963267948966 - (2.0 * (s + s * r) - 6.123233995736766e-17);
    } else {
        w = words(hi(s), 0);
        t = 0.7853981633974483 - (2.0 * s * r - (6.123233995736766e-17 - 2.0 * ((t - w * w) / (s + w))) - (0.7853981633974483 - 2.0 * w));
    }
    if x > 0.0 {
        return t;
    }
    return -t;
}

pub fn m_acos(mut x: f64) -> f64 {
    if !(f64::abs(x) <= 1.0) {
        return f64::NAN;
    }
    if x == 1.0 {
        return 0.0;
    }
    if x == -1.0 {
        return 3.141592653589793 + 2.0 * 6.123233995736766e-17;
    }
    let mut ix: i64 = hi(x) & 0x7fffffff;
    let mut z: f64 = 0.0;
    let mut s: f64 = 0.0;
    if ix < 0x3fe00000 {
        if ix <= 0x3c600000 {
            return 1.5707963267948966 + 6.123233995736766e-17;
        }
        return 1.5707963267948966 - (x - (6.123233995736766e-17 - x * ratio(x * x)));
    }
    if x < 0.0 {
        z = (1.0 + x) * 0.5;
        s = f64::sqrt(z);
        return 3.141592653589793 - 2.0 * (s + (ratio(z) * s - 6.123233995736766e-17));
    }
    z = (1.0 - x) * 0.5;
    s = f64::sqrt(z);
    let mut d: f64 = words(hi(s), 0);
    return 2.0 * (d + (ratio(z) * s + (z - d * d) / (s + d)));
}

pub fn m_atan(mut x: f64) -> f64 {
    if x != x {
        return x;
    }
    let mut ix: i64 = hi(x) & 0x7fffffff;
    let mut a: f64 = f64::abs(x);
    let mut h: f64 = 0.0;
    let mut l: f64 = 0.0;
    if ix >= 0x44100000 {
        a = 1.5707963267948966 + 6.123233995736766e-17;
        return if x > 0.0 { a } else { -a };
    }
    if ix < 0x3fdc0000 {
        if ix < 0x3e200000 {
            return x;
        }
        a = x;
    } else if ix < 0x3fe60000 {
        a = (2.0 * a - 1.0) / (2.0 + a);
        h = 0.4636476090008061;
        l = 2.2698777452961687e-17;
    } else if ix < 0x3ff30000 {
        a = (a - 1.0) / (a + 1.0);
        h = 0.7853981633974483;
        l = 3.061616997868383e-17;
    } else if ix < 0x40038000 {
        a = (a - 1.5) / (1.0 + 1.5 * a);
        h = 0.982793723247329;
        l = 1.3903311031230998e-17;
    } else {
        a = -1.0 / a;
        h = 1.5707963267948966;
        l = 6.123233995736766e-17;
    }
    let mut z: f64 = a * a;
    let mut w: f64 = z * z;
    let mut s1: f64 = z * (0.3333333333333293 + w * (0.14285714272503466 + w * (0.09090887133436507 + w * (0.06661073137387531 + w * (0.049768779946159324 + w * 0.016285820115365782)))));
    let mut s2: f64 = w * (-0.19999999999876483 + w * (-0.11111110405462356 + w * (-0.0769187620504483 + w * (-0.058335701337905735 + w * (-0.036531572744216916)))));
    if h == 0.0 {
        return a - a * (s1 + s2);
    }
    z = h - (a * (s1 + s2) - l - a);
    if x < 0.0 {
        return -z;
    }
    return z;
}

pub fn m_atan2(mut y: f64, mut x: f64) -> f64 {
    if x != x || y != y {
        return f64::NAN;
    }
    let mut left: i64 = hi(x) >> 31;
    let mut down: i64 = hi(y) >> 31;
    let mut a: f64 = f64::abs(x);
    let mut b: f64 = f64::abs(y);
    let mut z: f64 = 0.0;
    let mut k: i64 = (hi(b) >> 20) - (hi(a) >> 20);
    if a == f64::INFINITY && b == f64::INFINITY {
        z = if left == 0 { 0.7853981633974483 } else { 2.356194490192345 };
        return if down == 0 { z } else { -z };
    }
    if b == 0.0 || a == f64::INFINITY {
        z = if left == 0 { 0.0 } else { 3.141592653589793 };
        return if down == 0 { z } else { -z };
    }
    if a == 0.0 || b == f64::INFINITY {
        return if down == 0 { 1.5707963267948966 } else { -1.5707963267948966 };
    }
    if hi(b) - hi(a) >= 0x3d00000 {
        return if down == 0 { 1.5707963267948966 } else { -1.5707963267948966 };
    }
    if left == 0 || k >= -61 {
        z = m_atan(b / a);
    }
    if left == 1 {
        z = 3.141592653589793 - (z - 1.2246467991473532e-16);
    }
    return if down == 0 { z } else { -z };
}

pub fn m_exp(mut x: f64) -> f64 {
    if x != x {
        return x;
    }
    if x > 709.782712893384 {
        return f64::INFINITY;
    }
    if x < -745.1332191019411 {
        return 0.0;
    }
    let mut hx: i64 = hi(x) & 0x7fffffff;
    let mut k: i64 = 0;
    let mut h: f64 = 0.0;
    let mut l: f64 = 0.0;
    let mut a: f64 = x;
    if hx > 0x3fd62e42 {
        if hx < 0x3ff0a2b2 {
            if x == 1.0 {
                return 2.718281828459045;
            }
            k = if x > 0.0 { 1 } else { -1 };
        } else {
            k = ((1.4426950408889634 * x + (if x > 0.0 { 0.5 } else { -0.5 })) as i64);
        }
        h = x - ((k) as f64) * LN2_HI;
        l = ((k) as f64) * LN2_LO;
        a = h - l;
    } else if hx < 0x3e300000 {
        return 1.0 + x;
    }
    let mut t: f64 = a * a;
    let mut c: f64 = a - t * (0.16666666666666602 + t * (-0.0027777777777015593 + t * (6.613756321437934e-05 + t * (-1.6533902205465252e-06 + t * 4.1381367970572385e-08))));
    if k == 0 {
        return 1.0 - (a * c / (c - 2.0) - a);
    }
    c = 1.0 - (l - a * c / (2.0 - c) - h);
    if k == 1024 {
        return c * 2.0 * words(0x7fe00000, 0);
    }
    if k >= -1021 {
        return c * words(0x3ff00000 + (k * (1i64 << 20)), 0);
    }
    return c * words(0x3ff00000 + ((k + 1000) * (1i64 << 20)), 0) * 9.332636185032189e-302;
}

pub fn m_expm1(mut x: f64) -> f64 {
    if x != x {
        return x;
    }
    if x > 709.782712893384 {
        return f64::INFINITY;
    }
    let mut hx: i64 = hi(x) & 0x7fffffff;
    if x < 0.0 && hx >= 0x4043687a {
        return -1.0;
    }
    let mut k: i64 = 0;
    let mut h: f64 = 0.0;
    let mut l: f64 = 0.0;
    let mut c: f64 = 0.0;
    let mut a: f64 = x;
    if hx > 0x3fd62e42 {
        if hx < 0x3ff0a2b2 {
            k = if x > 0.0 { 1 } else { -1 };
        } else {
            k = ((1.4426950408889634 * x + (if x > 0.0 { 0.5 } else { -0.5 })) as i64);
        }
        h = x - ((k) as f64) * LN2_HI;
        l = ((k) as f64) * LN2_LO;
        a = h - l;
        c = h - a - l;
    } else if hx < 0x3c900000 {
        return x;
    }
    let mut f: f64 = 0.5 * a;
    let mut s: f64 = a * f;
    let mut r: f64 = 1.0 + s * (-0.03333333333333313 + s * (0.0015873015872548146 + s * (-7.93650757867488e-05 + s * (4.008217827329362e-06 + s * (-2.0109921818362437e-07)))));
    let mut t: f64 = 3.0 - r * f;
    let mut e: f64 = s * ((r - t) / (6.0 - a * t));
    if k == 0 {
        return a - (a * e - s);
    }
    e = a * (e - c) - c;
    e = e - s;
    if k == -1 {
        return 0.5 * (a - e) - 0.5;
    }
    if k == 1 {
        if a < -0.25 {
            return -2.0 * (e - (a + 0.5));
        }
        return 1.0 + 2.0 * (a - e);
    }
    if k <= -2 || k > 56 {
        t = 1.0 - (e - a);
        if k == 1024 {
            return t * 2.0 * words(0x7fe00000, 0) - 1.0;
        }
        return t * words(0x3ff00000 + (k * (1i64 << 20)), 0) - 1.0;
    }
    if k < 20 {
        t = words(0x3ff00000 - (0x200000 >> (k)), 0) - (e - a);
    } else {
        t = a - (e + words((1023 - k) * (1i64 << 20), 0)) + 1.0;
    }
    return t * words(0x3ff00000 + (k * (1i64 << 20)), 0);
}

pub fn m_log(mut x: f64) -> f64 {
    if x != x || x == f64::INFINITY {
        return x;
    }
    if x == 0.0 {
        return -f64::INFINITY;
    }
    if x < 0.0 {
        return f64::NAN;
    }
    let mut k: i64 = 0;
    if hi(x) < 0x100000 {
        k = -54;
        x = x * TWO54;
    }
    let mut hx: i64 = hi(x);
    k = k + (hx >> 20) - 1023;
    hx = hx & 0xfffff;
    let mut i: i64 = (hx + 0x95f64) & 0x100000;
    x = words(hx | (i ^ 0x3ff00000), lo(x));
    k = k + (i >> 20);
    let mut f: f64 = x - 1.0;
    let mut d: f64 = ((k) as f64);
    let mut r: f64 = 0.0;
    if (0xfffff & (2 + hx)) < 3 {
        if f == 0.0 {
            return d * LN2_HI + d * LN2_LO;
        }
        r = f * f * (0.5 - 0.3333333333333333 * f);
        if k == 0 {
            return f - r;
        }
        return d * LN2_HI - (r - d * LN2_LO - f);
    }
    let mut s: f64 = f / (2.0 + f);
    let mut z: f64 = s * s;
    let mut w: f64 = z * z;
    let mut t1: f64 = w * (0.3999999999940942 + w * (0.22222198432149784 + w * 0.15313837699209373));
    let mut t2: f64 = z * (0.6666666666666735 + w * (0.2857142874366239 + w * (0.1818357216161805 + w * 0.14798198605116586)));
    r = t2 + t1;
    if ((hx - 0x6147a) | (0x6b851 - hx)) > 0 {
        w = 0.5 * f * f;
        if k == 0 {
            return f - (w - s * (w + r));
        }
        return d * LN2_HI - (w - (s * (w + r) + d * LN2_LO) - f);
    }
    if k == 0 {
        return f - s * (f - r);
    }
    return d * LN2_HI - (s * (f - r) - d * LN2_LO - f);
}

pub fn m_log1p(mut x: f64) -> f64 {
    if x != x || x == f64::INFINITY {
        return x;
    }
    if x == -1.0 {
        return -f64::INFINITY;
    }
    if x < -1.0 {
        return f64::NAN;
    }
    let mut ax: i64 = hi(x) & 0x7fffffff;
    let mut k: i64 = 1;
    let mut hu: i64 = 1;
    let mut f: f64 = 0.0;
    let mut c: f64 = 0.0;
    let mut u: f64 = 0.0;
    if x < 0.41422 {
        if ax < 0x3e200000 {
            if ax < 0x3c900000 {
                return x;
            }
            return x - x * x * 0.5;
        }
        if x > 0.0 || hi(x) <= 0xbfd2bec3 {
            k = 0;
            f = x;
        }
    }
    if k != 0 {
        if ax < 0x43400000 {
            u = 1.0 + x;
            k = (hi(u) >> 20) - 1023;
            c = if k > 0 { 1.0 - (u - x) } else { x - (u - 1.0) };
            c = c / u;
        } else {
            u = x;
            k = (hi(u) >> 20) - 1023;
            c = 0.0;
        }
        hu = hi(u) & 0xfffff;
        if hu < 0x6a09e {
            u = words(hu | 0x3ff00000, lo(u));
        } else {
            k = k + 1;
            u = words(hu | 0x3fe00000, lo(u));
            hu = (0x100000 - hu) >> 2;
        }
        f = u - 1.0;
    }
    let mut d: f64 = ((k) as f64);
    let mut h: f64 = 0.5 * f * f;
    let mut r: f64 = 0.0;
    if hu == 0 {
        if f == 0.0 {
            if k == 0 {
                return 0.0;
            }
            c = c + d * LN2_LO;
            return d * LN2_HI + c;
        }
        r = h * (1.0 - 0.6666666666666666 * f);
        if k == 0 {
            return f - r;
        }
        return d * LN2_HI - (r - (d * LN2_LO + c) - f);
    }
    let mut s: f64 = f / (2.0 + f);
    let mut z: f64 = s * s;
    r = z * (0.6666666666666735 + z * (0.3999999999940942 + z * (0.2857142874366239 + z * (0.22222198432149784 + z * (0.1818357216161805 + z * (0.15313837699209373 + z * 0.14798198605116586))))));
    if k == 0 {
        return f - (h - s * (h + r));
    }
    return d * LN2_HI - (h - (s * (h + r) + (d * LN2_LO + c)) - f);
}

pub fn m_log2(mut x: f64) -> f64 {
    if x != x || x == f64::INFINITY {
        return x;
    }
    if x == 0.0 {
        return -f64::INFINITY;
    }
    if x < 0.0 {
        return f64::NAN;
    }
    let mut k: i64 = 0;
    if hi(x) < 0x100000 {
        k = -54;
        x = x * TWO54;
    }
    if x == 1.0 {
        return 0.0;
    }
    let mut hx: i64 = hi(x);
    k = k + (hx >> 20) - 1023;
    hx = hx & 0xfffff;
    let mut i: i64 = (hx + 0x95f64) & 0x100000;
    x = words(hx | (i ^ 0x3ff00000), lo(x));
    k = k + (i >> 20);
    let mut y: f64 = ((k) as f64);
    let mut f: f64 = x - 1.0;
    let mut h: f64 = 0.5 * f * f;
    let mut s: f64 = f / (2.0 + f);
    let mut z: f64 = s * s;
    let mut w: f64 = z * z;
    let mut t1: f64 = w * (0.3999999999940942 + w * (0.22222198432149784 + w * 0.15313837699209373));
    let mut t2: f64 = z * (0.6666666666666735 + w * (0.2857142874366239 + w * (0.1818357216161805 + w * 0.14798198605116586)));
    let mut r: f64 = s * (h + (t2 + t1));
    let mut a: f64 = words(hi(f - h), 0);
    let mut b: f64 = f - a - h + r;
    let mut vh: f64 = a * 1.4426950407214463;
    let mut vl: f64 = (b + a) * 1.6751713164886512e-10 + b * 1.4426950407214463;
    w = y + vh;
    vl = vl + (y - w + vh);
    return vl + w;
}

pub fn m_log10(mut x: f64) -> f64 {
    if x != x || x == f64::INFINITY {
        return x;
    }
    if x == 0.0 {
        return -f64::INFINITY;
    }
    if x < 0.0 {
        return f64::NAN;
    }
    let mut k: i64 = 0;
    if hi(x) < 0x100000 {
        k = -54;
        x = x * TWO54;
    }
    let mut hx: i64 = hi(x);
    k = k + (hx >> 20) - 1023;
    let mut i: i64 = if k < 0 { 1 } else { 0 };
    let mut y: f64 = ((k + i) as f64);
    x = words((hx & 0xfffff) | ((1023 - i) * (1i64 << 20)), lo(x));
    return y * 3.694239077158931e-13 + 0.4342944819032518 * m_log(x) + y * 0.30102999566361177;
}

pub fn m_sinh(mut x: f64) -> f64 {
    if x != x || f64::abs(x) == f64::INFINITY {
        return x;
    }
    let mut h: f64 = if x < 0.0 { -0.5 } else { 0.5 };
    let mut a: f64 = f64::abs(x);
    let mut t: f64 = 0.0;
    if a < 22.0 {
        if a < 3.725290298461914e-09 {
            return x;
        }
        t = m_expm1(a);
        if a < 1.0 {
            return h * (2.0 * t - t * t / (t + 1.0));
        }
        return h * (t + t / (t + 1.0));
    }
    if a < 709.7822265625 {
        return h * m_exp(a);
    }
    if a <= 710.4758600739439 {
        t = m_exp(0.5 * a);
        return h * t * t;
    }
    return x * f64::INFINITY;
}

pub fn m_cosh(mut x: f64) -> f64 {
    let mut a: f64 = f64::abs(x);
    if a != a || a == f64::INFINITY {
        return a;
    }
    let mut ix: i64 = hi(a);
    let mut t: f64 = 0.0;
    if ix < 0x3fd62e43 {
        t = m_expm1(a);
        if ix < 0x3c800000 {
            return 1.0 + t;
        }
        return 1.0 + t * t / (1.0 + t + (1.0 + t));
    }
    if ix < 0x40360000 {
        t = m_exp(a);
        return 0.5 * t + 0.5 / t;
    }
    if ix < 0x40862e42 {
        return 0.5 * m_exp(a);
    }
    if a <= 710.4758600739439 {
        t = m_exp(0.5 * a);
        return 0.5 * t * t;
    }
    return f64::INFINITY;
}

pub fn m_tanh(mut x: f64) -> f64 {
    if x != x {
        return x;
    }
    let mut a: f64 = f64::abs(x);
    let mut z: f64 = 1.0;
    let mut t: f64 = 0.0;
    if a < 22.0 {
        if a < 3.725290298461914e-09 {
            return x;
        }
        if a >= 1.0 {
            t = m_expm1(2.0 * a);
            z = 1.0 - 2.0 / (t + 2.0);
        } else {
            t = m_expm1(-2.0 * a);
            z = -t / (t + 2.0);
        }
    }
    return if x < 0.0 { -z } else { z };
}

pub fn m_asinh(mut x: f64) -> f64 {
    if x != x || f64::abs(x) == f64::INFINITY {
        return x;
    }
    let mut ix: i64 = hi(x) & 0x7fffffff;
    let mut a: f64 = f64::abs(x);
    let mut t: f64 = 0.0;
    if ix < 0x3e300000 {
        return x;
    }
    if ix > 0x41b00000 {
        a = m_log(a) + LN2;
    } else if ix > 0x40000000 {
        a = m_log(2.0 * a + 1.0 / (f64::sqrt(x * x + 1.0) + a));
    } else {
        t = x * x;
        a = m_log1p(a + t / (1.0 + f64::sqrt(1.0 + t)));
    }
    return if x < 0.0 { -a } else { a };
}

pub fn m_acosh(mut x: f64) -> f64 {
    if !(x >= 1.0) {
        return f64::NAN;
    }
    if x == f64::INFINITY {
        return x;
    }
    if x == 1.0 {
        return 0.0;
    }
    let mut hx: i64 = hi(x);
    let mut t: f64 = 0.0;
    if hx >= 0x41b00000 {
        return m_log(x) + LN2;
    }
    if hx > 0x40000000 {
        t = x * x;
        return m_log(2.0 * x - 1.0 / (x + f64::sqrt(t - 1.0)));
    }
    t = x - 1.0;
    return m_log1p(t + f64::sqrt(2.0 * t + t * t));
}

pub fn m_atanh(mut x: f64) -> f64 {
    let mut a: f64 = f64::abs(x);
    if !(a <= 1.0) {
        return f64::NAN;
    }
    if a == 1.0 {
        return x * f64::INFINITY;
    }
    if a < 3.725290298461914e-09 {
        return x;
    }
    let mut t: f64 = 0.0;
    if a < 0.5 {
        t = a + a;
        t = 0.5 * m_log1p(t + t * a / (1.0 - a));
    } else {
        t = 0.5 * m_log1p((a + a) / (1.0 - a));
    }
    return if x < 0.0 { -t } else { t };
}

pub fn m_cbrt(mut x: f64) -> f64 {
    if x == 0.0 || x != x || f64::abs(x) == f64::INFINITY {
        return x;
    }
    let mut a: f64 = f64::abs(x);
    let mut t: f64 = 0.0;
    if hi(a) < 0x100000 {
        t = words(hi(a * TWO54) / 3 + 0x297f7893, 0);
    } else {
        t = words(hi(a) / 3 + 0x2a9f7893, 0);
    }
    let mut r: f64 = t * t * (t / a);
    t = t * (1.87595182427177 + r * (-1.8849797954337717 + r * 1.6214297201053545) + r * r * r * (-0.758397934778766 + r * 0.14599619288661245));
    let mut h: i64 = hi(t);
    let mut l: i64 = lo(t);
    if l >= 0x80000000 {
        h = h + 1;
    }
    t = words(h, (l + 0x80000000) & 0xc0000000);
    r = a / (t * t);
    r = (r - t) / (t + t + r);
    t = t + t * r;
    return if x < 0.0 { -t } else { t };
}

pub fn m_pow(mut x: f64, mut y: f64) -> f64 {
    if y == 0.0 {
        return 1.0;
    }
    if x != x || y != y {
        return f64::NAN;
    }
    let mut a: f64 = f64::abs(x);
    let mut b: f64 = f64::abs(y);
    if b == f64::INFINITY {
        if a == 1.0 {
            return f64::NAN;
        }
        if a > 1.0 {
            return if y > 0.0 { f64::INFINITY } else { 0.0 };
        }
        return if y < 0.0 { f64::INFINITY } else { 0.0 };
    }
    let mut odd: i64 = 0;
    if b < 9007199254740992.0 && b == f64::floor(b) && (((b) as i64) & 1) == 1 {
        odd = 1;
    }
    let mut neg: i64 = hi(x) >> 31;
    if y == 1.0 {
        return x;
    }
    if y == 2.0 {
        return x * x;
    }
    if y == 0.5 && neg == 0 {
        return f64::sqrt(x);
    }
    let mut sign: f64 = if neg == 1 && odd == 1 { -1.0 } else { 1.0 };
    if a == 0.0 {
        return sign * (if y > 0.0 { 0.0 } else { f64::INFINITY });
    }
    if a == f64::INFINITY {
        return sign * (if y > 0.0 { f64::INFINITY } else { 0.0 });
    }
    if neg == 1 && b != f64::floor(b) {
        return f64::NAN;
    }
    if y == -1.0 {
        return if a > 5.562684646268003e-309 { 1.0 / x } else { sign * f64::INFINITY };
    }
    if a == 1.0 {
        return sign;
    }
    let mut ix: i64 = hi(a);
    let mut iy: i64 = hi(b);
    let mut t: f64 = 0.0;
    let mut t1: f64 = 0.0;
    let mut t2: f64 = 0.0;
    let mut u: f64 = 0.0;
    let mut v: f64 = 0.0;
    let mut w: f64 = 0.0;
    let mut n: i64 = 0;
    let mut j: i64 = 0;
    let mut k: i64 = 0;
    if iy > 0x41e00000 && (iy > 0x43f00000 || ix < 0x3fefffff || ix > 0x3ff00000) {
        return sign * (if (a > 1.0) == (y > 0.0) { f64::INFINITY } else { 0.0 });
    }
    if iy > 0x41e00000 {
        t = a - 1.0;
        w = t * t * (0.5 - t * (0.3333333333333333 - t * 0.25));
        u = 1.4426950216293335 * t;
        v = t * 1.9259629911266175e-08 - w * 1.4426950408889634;
        t1 = words(hi(u + v), 0);
        t2 = v - (t1 - u);
    } else {
        if ix < 0x100000 {
            a = a * 9007199254740992.0;
            n = -53;
            ix = hi(a);
        }
        n = n + (ix >> 20) - 1023;
        j = ix & 0xfffff;
        ix = j | 0x3ff00000;
        if j > 0x3988e {
            if j < 0xbb67a {
                k = 1;
            } else {
                n = n + 1;
                ix = ix - 0x100000;
            }
        }
        a = words(ix, lo(a));
        let mut bp: f64 = if k == 1 { 1.5 } else { 1.0 };
        let mut dh: f64 = if k == 1 { 0.5849624872207642 } else { 0.0 };
        let mut dl: f64 = if k == 1 { 1.350039202129749e-08 } else { 0.0 };
        u = a - bp;
        v = 1.0 / (a + bp);
        let mut ss: f64 = u * v;
        let mut sh: f64 = words(hi(ss), 0);
        let mut th: f64 = words(((ix >> 1) | 0x20000000) + 0x80000 + (k * (1i64 << 18)), 0);
        let mut tl: f64 = a - (th - bp);
        let mut sl: f64 = v * (u - sh * th - sh * tl);
        let mut s2: f64 = ss * ss;
        let mut r: f64 = s2 * s2 * (0.5999999999999946 + s2 * (0.4285714285785502 + s2 * (0.33333332981837743 + s2 * (0.272728123808534 + s2 * (0.23066074577556175 + s2 * 0.20697501780033842)))));
        r = r + sl * (sh + ss);
        s2 = sh * sh;
        th = words(hi(3.0 + s2 + r), 0);
        tl = r - (th - 3.0 - s2);
        u = sh * th;
        v = sl * th + tl * ss;
        w = words(hi(u + v), 0);
        tl = v - (w - u);
        u = 0.9617967009544373 * w;
        v = -7.028461650952758e-09 * w + tl * 0.9617966939259756 + dl;
        t = ((n) as f64);
        t1 = words(hi(u + v + dh + t), 0);
        t2 = v - (t1 - t - dh - u);
    }
    w = words(hi(y), 0);
    v = (y - w) * t1 + y * t2;
    u = w * t1;
    t = v + u;
    if t >= 1024.0 && (t > 1024.0 || v + 8.008566259537294e-17 > t - u) {
        return sign * f64::INFINITY;
    }
    if t <= -1075.0 && (t < -1075.0 || v <= t - u) {
        return sign * 0.0;
    }
    j = hi(t);
    ix = j & 0x7fffffff;
    n = 0;
    if ix > 0x3fe00000 {
        n = j + (0x100000 >> ((ix >> 20) - 1022));
        k = ((n & 0x7fffffff) >> 20) - 1023;
        t = words(n & (0xffffffff ^ (0xfffff >> (k))), 0);
        n = ((n & 0xfffff) | 0x100000) >> (20 - k);
        if j >= 0x80000000 {
            n = -n;
        }
        u = u - t;
    }
    t = words(hi(v + u), 0);
    a = t * 0.6931471824645996;
    b = (v - (t - u)) * LN2 + t * (-1.904654299957768e-09);
    w = a + b;
    v = b - (w - a);
    t = w * w;
    t1 = w - t * (0.16666666666666602 + t * (-0.0027777777777015593 + t * (6.613756321437934e-05 + t * (-1.6533902205465252e-06 + t * 4.1381367970572385e-08))));
    t = 1.0 - (w * t1 / (t1 - 2.0 - (v + w * v)) - w);
    j = hi(t) + (n * (1i64 << 20));
    if j < 0x100000 {
        t = scale(t, n);
    } else {
        t = words(j, lo(t));
    }
    return sign * t;
}
