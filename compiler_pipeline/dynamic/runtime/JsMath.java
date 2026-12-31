// Written by ci/make_math.py from js_math.py: Math of JavaScript, bit for bit as V8 computes it.
// The algorithms are those of fdlibm 5.3: Copyright (C) 1993, 2004 by Sun Microsystems, Inc. All rights reserved. Permission to
// use, copy, modify, and distribute this software is freely granted, provided that this notice is preserved.
final class JsMath {
    static long hi(double x) { return Double.doubleToRawLongBits(x) >>> 32; }
    static long lo(double x) { return Double.doubleToRawLongBits(x) & 0xFFFFFFFFL; }
    static double words(long h, long l) { return Double.longBitsToDouble(h << 32 | l); }
    static final double LN2_HI = 0.6931471803691238;
    static final double LN2_LO = 1.9082149292705877e-10;
    static final double LN2 = 0.6931471805599453;
    static final double TWO54 = 1.8014398509481984e+16;
    static final long[] TWO_OVER_PI = {0xa2f983, 0x6e4e44, 0x1529fc, 0x2757d1, 0xf534dd, 0xc0db62, 0x95993c, 0x439041,
        0xfe5163, 0xabdebb, 0xc561b7, 0x246e3a, 0x424dd2, 0xe00649, 0x2eea09, 0xd1921c,
        0xfe1deb, 0x1cb129, 0xa73ee8, 0x8235f5, 0x2ebb44, 0x84e99c, 0x7026b4, 0x5f7e41,
        0x3991d6, 0x398353, 0x39f49c, 0x845f8b, 0xbdf928, 0x3b1ff8, 0x97ffde, 0x5980f,
        0xef2f11, 0x8b5a0a, 0x6d1f6d, 0x367ecf, 0x27cb09, 0xb74f46, 0x3f669e, 0x5fea2d,
        0x7527ba, 0xc7ebe5, 0xf17b3d, 0x739f7, 0x8a5292, 0xea6bfb, 0x5fb11f, 0x8d5d08,
        0x560330, 0x46fc7b, 0x6babf0, 0xcfbc20, 0x9af436, 0x1da9e3, 0x91615e, 0xe61b08,
        0x659985, 0x5f14a0, 0x68408d, 0xffd880, 0x4d7327, 0x310606, 0x1556ca, 0x73a8c9,
        0x60e27b, 0xc08c6b};
    static final double[] PI_OVER_2 = {1.570796251296997, 7.549789415861596e-08, 5.390302529957765e-15, 3.282003415807913e-22, 1.270655753080676e-29, 1.2293330898111133e-36, 2.7337005381646456e-44, 2.1674168387780482e-51};
    static final long[] PI_MULTIPLES = {0x3ff921fb, 0x400921fb, 0x4012d97c, 0x401921fb, 0x401f6a7a, 0x4022d97c, 0x4025fdbb, 0x402921fb,
        0x402c463a, 0x402f6a7a, 0x4031475c, 0x4032d97c, 0x40346b9c, 0x4035fdbb, 0x40378fdb, 0x403921fb,
        0x403ab41b, 0x403c463a, 0x403dd85a, 0x403f6a7a, 0x40407e4c, 0x4041475c, 0x4042106c, 0x4042d97c,
        0x4043a28c, 0x40446b9c, 0x404534ac, 0x4045fdbb, 0x4046c6cb, 0x40478fdb, 0x404858eb, 0x404921fb};

    static double k_sin(double x, double y, long tail) {
        if ((hi(x) & 0x7fffffff) < 0x3e400000) {
            return x;
        }
        double z = x * x;
        double v = z * x;
        double r = 0.00833333333332249 + z * (-0.0001984126982985795 + z * (2.7557313707070068e-06 + z * (-2.5050760253406863e-08 + z * 1.58969099521155e-10)));
        if (tail == 0) {
            return x + v * (-0.16666666666666632 + z * r);
        }
        return x - (z * (0.5 * y - v * r) - y - v * (-0.16666666666666632));
    }

    static double k_cos(double x, double y) {
        long ix = hi(x) & 0x7fffffff;
        if (ix < 0x3e400000) {
            return 1.0;
        }
        double z = x * x;
        double r = z * (0.0416666666666666 + z * (-0.001388888888887411 + z * (2.480158728947673e-05 + z * (-2.7557314351390663e-07 + z * (2.087572321298175e-09 + z * (-1.1359647557788195e-11))))));
        if (ix < 0x3fd33333) {
            return 1.0 - (0.5 * z - (z * r - x * y));
        }
        double q = 0.28125;
        if (ix <= 0x3fe90000) {
            q = words(ix - 0x200000, 0);
        }
        double iz = 0.5 * z - q;
        double a = 1.0 - q;
        return a - (iz - (z * r - x * y));
    }

    static double k_tan(double x, double y, long iy) {
        long hx = hi(x);
        long ix = hx & 0x7fffffff;
        if (ix < 0x3e300000) {
            if ((ix | lo(x)) == 0 && iy == -1) {
                return Double.POSITIVE_INFINITY;
            }
            if (iy == 1) {
                return x;
            }
            double w0 = x + y;
            double z0 = words(hi(w0), 0);
            double v0 = y - (z0 - x);
            double a0 = -1.0 / w0;
            double t0 = words(hi(a0), 0);
            double s0 = 1.0 + t0 * z0;
            return t0 + a0 * (s0 + t0 * v0);
        }
        long big = 0;
        if (ix >= 0x3fe59428) {
            big = 1;
            if (hx >= 0x80000000L) {
                x = -x;
                y = -y;
            }
            x = 0.7853981633974483 - x + (3.061616997868383e-17 - y);
            y = 0.0;
        }
        double z = x * x;
        double w = z * z;
        double r = 0.13333333333320124 + w * (0.021869488294859542 + w * (0.0035920791075913124 + w * (0.0005880412408202641 + w * (7.817944429395571e-05 + w * (-1.8558637485527546e-05)))));
        double v = z * (0.05396825397622605 + w * (0.0088632398235993 + w * (0.0014562094543252903 + w * (0.0002464631348184699 + w * (7.140724913826082e-05 + w * 2.590730518636337e-05)))));
        double s = z * x;
        r = y + z * (s * (r + v) + y);
        r = r + 0.3333333333333341 * s;
        w = x + r;
        if (big == 1) {
            v = (double)(iy);
            s = 1.0;
            if (hx >= 0x80000000L) {
                s = -1.0;
            }
            return s * (v - 2.0 * (x - (w * w / (w + v) - r)));
        }
        if (iy == 1) {
            return w;
        }
        z = words(hi(w), 0);
        v = r - (z - x);
        double a = -1.0 / w;
        double t = words(hi(a), 0);
        s = 1.0 + t * z;
        return t + a * (s + t * v);
    }

    static double scale(double x, long n) {
        while (n > 1000) {
            x = x * words(0x7e700000, 0);
            n = n - 1000;
        }
        while (n < -1000) {
            x = x * words(0x1700000, 0);
            n = n + 1000;
        }
        return x * words((n + 1023) * (1L << 20), 0);
    }

    static long rem_huge(double[] x, double[] y, long e0, long nx) {
        double[] f = new double[20];
        double[] fq = new double[20];
        double[] q = new double[20];
        double[] iq = new double[20];
        long jx = nx - 1;
        long jv = 0;
        if (e0 >= 3) {
            jv = (e0 - 3) / 24;
        }
        long q0 = e0 - 24 * (jv + 1);
        long j = jv - jx;
        long i = 0;
        long k = 0;
        long n = 0;
        long ih = 0;
        long carry = 0;
        long again = 1;
        double fw = 0.0;
        double z = 0.0;
        while (i <= jx + 4) {
            if (j >= 0) {
                f[(int)(i)] = (double)(TWO_OVER_PI[(int)(j)]);
            }
            i = i + 1;
            j = j + 1;
        }
        i = 0;
        while (i <= 4) {
            fw = 0.0;
            j = 0;
            while (j <= jx) {
                fw = fw + x[(int)(j)] * f[(int)(jx + i - j)];
                j = j + 1;
            }
            q[(int)(i)] = fw;
            i = i + 1;
        }
        long jz = 4;
        while (again == 1) {
            again = 0;
            i = 0;
            j = jz;
            z = q[(int)(jz)];
            while (j > 0) {
                fw = (double)((long)(5.960464477539063e-08 * z));
                iq[(int)(i)] = (double)((long)(z - 16777216.0 * fw));
                z = q[(int)(j - 1)] + fw;
                i = i + 1;
                j = j - 1;
            }
            z = scale(z, q0);
            z = z - 8.0 * Math.floor(z * 0.125);
            n = (long)(z);
            z = z - (double)(n);
            ih = 0;
            if (q0 > 0) {
                i = (long)(iq[(int)(jz - 1)]) >> (24 - q0);
                n = n + i;
                iq[(int)(jz - 1)] = iq[(int)(jz - 1)] - (double)(i * (1L << (24 - q0)));
                ih = (long)(iq[(int)(jz - 1)]) >> (23 - q0);
            } else if (q0 == 0) {
                ih = (long)(iq[(int)(jz - 1)]) >> 23;
            } else if (z >= 0.5) {
                ih = 2;
            }
            if (ih > 0) {
                n = n + 1;
                carry = 0;
                i = 0;
                while (i < jz) {
                    j = (long)(iq[(int)(i)]);
                    if (carry == 0) {
                        if (j != 0) {
                            carry = 1;
                            iq[(int)(i)] = (double)(0x1000000 - j);
                        }
                    } else {
                        iq[(int)(i)] = (double)(0xffffff - j);
                    }
                    i = i + 1;
                }
                if (q0 == 1) {
                    iq[(int)(jz - 1)] = (double)((long)(iq[(int)(jz - 1)]) & 0x7fffff);
                } else if (q0 == 2) {
                    iq[(int)(jz - 1)] = (double)((long)(iq[(int)(jz - 1)]) & 0x3fffff);
                }
                if (ih == 2) {
                    z = 1.0 - z;
                    if (carry != 0) {
                        z = z - scale(1.0, q0);
                    }
                }
            }
            if (z == 0.0) {
                j = 0;
                i = jz - 1;
                while (i >= 4) {
                    j = j | (long)(iq[(int)(i)]);
                    i = i - 1;
                }
                if (j == 0) {
                    k = 1;
                    while (iq[(int)(4 - k)] == 0.0) {
                        k = k + 1;
                    }
                    i = jz + 1;
                    while (i <= jz + k) {
                        f[(int)(jx + i)] = (double)(TWO_OVER_PI[(int)(jv + i)]);
                        fw = 0.0;
                        j = 0;
                        while (j <= jx) {
                            fw = fw + x[(int)(j)] * f[(int)(jx + i - j)];
                            j = j + 1;
                        }
                        q[(int)(i)] = fw;
                        i = i + 1;
                    }
                    jz = jz + k;
                    again = 1;
                }
            }
        }
        if (z == 0.0) {
            jz = jz - 1;
            q0 = q0 - 24;
            while (iq[(int)(jz)] == 0.0) {
                jz = jz - 1;
                q0 = q0 - 24;
            }
        } else {
            z = scale(z, -q0);
            if (z >= 16777216.0) {
                fw = (double)((long)(5.960464477539063e-08 * z));
                iq[(int)(jz)] = (double)((long)(z - 16777216.0 * fw));
                jz = jz + 1;
                q0 = q0 + 24;
                iq[(int)(jz)] = fw;
            } else {
                iq[(int)(jz)] = (double)((long)(z));
            }
        }
        fw = scale(1.0, q0);
        i = jz;
        while (i >= 0) {
            q[(int)(i)] = fw * iq[(int)(i)];
            fw = fw * 5.960464477539063e-08;
            i = i - 1;
        }
        i = jz;
        while (i >= 0) {
            fw = 0.0;
            k = 0;
            while (k <= 4 && k <= jz - i) {
                fw = fw + PI_OVER_2[(int)(k)] * q[(int)(i + k)];
                k = k + 1;
            }
            fq[(int)(jz - i)] = fw;
            i = i - 1;
        }
        fw = 0.0;
        i = jz;
        while (i >= 0) {
            fw = fw + fq[(int)(i)];
            i = i - 1;
        }
        y[0] = fw;
        if (ih != 0) {
            y[0] = -fw;
        }
        fw = fq[0] - fw;
        i = 1;
        while (i <= jz) {
            fw = fw + fq[(int)(i)];
            i = i + 1;
        }
        y[1] = fw;
        if (ih != 0) {
            y[1] = -fw;
        }
        return n & 7;
    }

    static long rem_pio2(double x, double[] y) {
        long hx = hi(x);
        long ix = hx & 0x7fffffff;
        long n = 0;
        long i = 0;
        double z = 0.0;
        double w = 0.0;
        double r = 0.0;
        double t = 0.0;
        if (ix <= 0x3fe921fb) {
            y[0] = x;
            y[1] = 0.0;
            return 0;
        }
        if (ix < 0x4002d97c) {
            n = 1;
            t = 1.0;
            if (hx >= 0x80000000L) {
                n = -1;
                t = -1.0;
            }
            z = x - t * 1.5707963267341256;
            w = t * 6.077100506506192e-11;
            if (ix == 0x3ff921fb) {
                z = z - t * 6.077100506303966e-11;
                w = t * 2.0222662487959506e-21;
            }
            y[0] = z - w;
            y[1] = z - y[0] - w;
            return n;
        }
        if (ix <= 0x413921fb) {
            t = Math.abs(x);
            n = (long)(t * 0.6366197723675814 + 0.5);
            z = (double)(n);
            r = t - z * 1.5707963267341256;
            w = z * 6.077100506506192e-11;
            y[0] = r - w;
            if (n >= 32 || ix == PI_MULTIPLES[(int)(n - 1)]) {
                i = (ix >> 20) - ((hi(y[0]) >> 20) & 2047);
                if (i > 16) {
                    t = r;
                    w = z * 6.077100506303966e-11;
                    r = t - w;
                    w = z * 2.0222662487959506e-21 - (t - r - w);
                    y[0] = r - w;
                    i = (ix >> 20) - ((hi(y[0]) >> 20) & 2047);
                    if (i > 49) {
                        t = r;
                        w = z * 2.0222662487111665e-21;
                        r = t - w;
                        w = z * 8.4784276603689e-32 - (t - r - w);
                        y[0] = r - w;
                    }
                }
            }
            y[1] = r - y[0] - w;
            if (hx >= 0x80000000L) {
                y[0] = -y[0];
                y[1] = -y[1];
                return -n;
            }
            return n;
        }
        if (ix >= 0x7ff00000) {
            y[0] = Double.NaN;
            y[1] = Double.NaN;
            return 0;
        }
        double[] part = new double[3];
        i = (ix >> 20) - 1046;
        z = words(ix - (i * (1L << 20)), lo(x));
        part[0] = (double)((long)(z));
        z = (z - part[0]) * 16777216.0;
        part[1] = (double)((long)(z));
        part[2] = (z - part[1]) * 16777216.0;
        n = 3;
        while (part[(int)(n - 1)] == 0.0) {
            n = n - 1;
        }
        n = rem_huge(part, y, i, n);
        if (hx >= 0x80000000L) {
            y[0] = -y[0];
            y[1] = -y[1];
            return -n;
        }
        return n;
    }

    static double m_sin(double x) {
        double[] y = new double[2];
        long n = rem_pio2(x, y) & 3;
        if (n == 0) {
            return k_sin(y[0], y[1], (hi(x) & 0x7fffffff) <= 0x3fe921fb ? 0 : 1);
        }
        if (n == 1) {
            return k_cos(y[0], y[1]);
        }
        if (n == 2) {
            return -k_sin(y[0], y[1], 1);
        }
        return -k_cos(y[0], y[1]);
    }

    static double m_cos(double x) {
        double[] y = new double[2];
        long n = rem_pio2(x, y) & 3;
        if (n == 0) {
            return k_cos(y[0], y[1]);
        }
        if (n == 1) {
            return -k_sin(y[0], y[1], 1);
        }
        if (n == 2) {
            return -k_cos(y[0], y[1]);
        }
        return k_sin(y[0], y[1], 1);
    }

    static double m_tan(double x) {
        double[] y = new double[2];
        long n = rem_pio2(x, y);
        return k_tan(y[0], y[1], 1 - ((n & 1) * (1L << 1)));
    }

    static double ratio(double z) {
        double p = z * (0.16666666666666666 + z * (-0.3255658186224009 + z * (0.20121253213486293 + z * (-0.04005553450067941 + z * (0.0007915349942898145 + z * 3.479331075960212e-05)))));
        double q = 1.0 + z * (-2.403394911734414 + z * (2.0209457602335057 + z * (-0.6882839716054533 + z * 0.07703815055590194)));
        return p / q;
    }

    static double m_asin(double x) {
        double a = Math.abs(x);
        if (!(a <= 1.0)) {
            return Double.NaN;
        }
        if (a == 1.0) {
            return x * 1.5707963267948966 + x * 6.123233995736766e-17;
        }
        long ix = hi(a);
        if (ix < 0x3fe00000) {
            if (ix < 0x3e400000) {
                return x;
            }
            return x + x * ratio(x * x);
        }
        double t = (1.0 - a) * 0.5;
        double r = ratio(t);
        double s = Math.sqrt(t);
        double w = 0.0;
        if (ix >= 0x3fef3333) {
            t = 1.5707963267948966 - (2.0 * (s + s * r) - 6.123233995736766e-17);
        } else {
            w = words(hi(s), 0);
            t = 0.7853981633974483 - (2.0 * s * r - (6.123233995736766e-17 - 2.0 * ((t - w * w) / (s + w))) - (0.7853981633974483 - 2.0 * w));
        }
        if (x > 0.0) {
            return t;
        }
        return -t;
    }

    static double m_acos(double x) {
        if (!(Math.abs(x) <= 1.0)) {
            return Double.NaN;
        }
        if (x == 1.0) {
            return 0.0;
        }
        if (x == -1.0) {
            return 3.141592653589793 + 2.0 * 6.123233995736766e-17;
        }
        long ix = hi(x) & 0x7fffffff;
        double z = 0.0;
        double s = 0.0;
        if (ix < 0x3fe00000) {
            if (ix <= 0x3c600000) {
                return 1.5707963267948966 + 6.123233995736766e-17;
            }
            return 1.5707963267948966 - (x - (6.123233995736766e-17 - x * ratio(x * x)));
        }
        if (x < 0.0) {
            z = (1.0 + x) * 0.5;
            s = Math.sqrt(z);
            return 3.141592653589793 - 2.0 * (s + (ratio(z) * s - 6.123233995736766e-17));
        }
        z = (1.0 - x) * 0.5;
        s = Math.sqrt(z);
        double d = words(hi(s), 0);
        return 2.0 * (d + (ratio(z) * s + (z - d * d) / (s + d)));
    }

    static double m_atan(double x) {
        if (x != x) {
            return x;
        }
        long ix = hi(x) & 0x7fffffff;
        double a = Math.abs(x);
        double h = 0.0;
        double l = 0.0;
        if (ix >= 0x44100000) {
            a = 1.5707963267948966 + 6.123233995736766e-17;
            return x > 0.0 ? a : -a;
        }
        if (ix < 0x3fdc0000) {
            if (ix < 0x3e200000) {
                return x;
            }
            a = x;
        } else if (ix < 0x3fe60000) {
            a = (2.0 * a - 1.0) / (2.0 + a);
            h = 0.4636476090008061;
            l = 2.2698777452961687e-17;
        } else if (ix < 0x3ff30000) {
            a = (a - 1.0) / (a + 1.0);
            h = 0.7853981633974483;
            l = 3.061616997868383e-17;
        } else if (ix < 0x40038000) {
            a = (a - 1.5) / (1.0 + 1.5 * a);
            h = 0.982793723247329;
            l = 1.3903311031230998e-17;
        } else {
            a = -1.0 / a;
            h = 1.5707963267948966;
            l = 6.123233995736766e-17;
        }
        double z = a * a;
        double w = z * z;
        double s1 = z * (0.3333333333333293 + w * (0.14285714272503466 + w * (0.09090887133436507 + w * (0.06661073137387531 + w * (0.049768779946159324 + w * 0.016285820115365782)))));
        double s2 = w * (-0.19999999999876483 + w * (-0.11111110405462356 + w * (-0.0769187620504483 + w * (-0.058335701337905735 + w * (-0.036531572744216916)))));
        if (h == 0.0) {
            return a - a * (s1 + s2);
        }
        z = h - (a * (s1 + s2) - l - a);
        if (x < 0.0) {
            return -z;
        }
        return z;
    }

    static double m_atan2(double y, double x) {
        if (x != x || y != y) {
            return Double.NaN;
        }
        long left = hi(x) >> 31;
        long down = hi(y) >> 31;
        double a = Math.abs(x);
        double b = Math.abs(y);
        double z = 0.0;
        long k = (hi(b) >> 20) - (hi(a) >> 20);
        if (a == Double.POSITIVE_INFINITY && b == Double.POSITIVE_INFINITY) {
            z = left == 0 ? 0.7853981633974483 : 2.356194490192345;
            return down == 0 ? z : -z;
        }
        if (b == 0.0 || a == Double.POSITIVE_INFINITY) {
            z = left == 0 ? 0.0 : 3.141592653589793;
            return down == 0 ? z : -z;
        }
        if (a == 0.0 || b == Double.POSITIVE_INFINITY) {
            return down == 0 ? 1.5707963267948966 : -1.5707963267948966;
        }
        if (hi(b) - hi(a) >= 0x3d00000) {
            return down == 0 ? 1.5707963267948966 : -1.5707963267948966;
        }
        if (left == 0 || k >= -61) {
            z = m_atan(b / a);
        }
        if (left == 1) {
            z = 3.141592653589793 - (z - 1.2246467991473532e-16);
        }
        return down == 0 ? z : -z;
    }

    static double m_exp(double x) {
        if (x != x) {
            return x;
        }
        if (x > 709.782712893384) {
            return Double.POSITIVE_INFINITY;
        }
        if (x < -745.1332191019411) {
            return 0.0;
        }
        long hx = hi(x) & 0x7fffffff;
        long k = 0;
        double h = 0.0;
        double l = 0.0;
        double a = x;
        if (hx > 0x3fd62e42) {
            if (hx < 0x3ff0a2b2) {
                if (x == 1.0) {
                    return 2.718281828459045;
                }
                k = x > 0.0 ? 1 : -1;
            } else {
                k = (long)(1.4426950408889634 * x + (x > 0.0 ? 0.5 : -0.5));
            }
            h = x - (double)(k) * LN2_HI;
            l = (double)(k) * LN2_LO;
            a = h - l;
        } else if (hx < 0x3e300000) {
            return 1.0 + x;
        }
        double t = a * a;
        double c = a - t * (0.16666666666666602 + t * (-0.0027777777777015593 + t * (6.613756321437934e-05 + t * (-1.6533902205465252e-06 + t * 4.1381367970572385e-08))));
        if (k == 0) {
            return 1.0 - (a * c / (c - 2.0) - a);
        }
        c = 1.0 - (l - a * c / (2.0 - c) - h);
        if (k == 1024) {
            return c * 2.0 * words(0x7fe00000, 0);
        }
        if (k >= -1021) {
            return c * words(0x3ff00000 + (k * (1L << 20)), 0);
        }
        return c * words(0x3ff00000 + ((k + 1000) * (1L << 20)), 0) * 9.332636185032189e-302;
    }

    static double m_expm1(double x) {
        if (x != x) {
            return x;
        }
        if (x > 709.782712893384) {
            return Double.POSITIVE_INFINITY;
        }
        long hx = hi(x) & 0x7fffffff;
        if (x < 0.0 && hx >= 0x4043687a) {
            return -1.0;
        }
        long k = 0;
        double h = 0.0;
        double l = 0.0;
        double c = 0.0;
        double a = x;
        if (hx > 0x3fd62e42) {
            if (hx < 0x3ff0a2b2) {
                k = x > 0.0 ? 1 : -1;
            } else {
                k = (long)(1.4426950408889634 * x + (x > 0.0 ? 0.5 : -0.5));
            }
            h = x - (double)(k) * LN2_HI;
            l = (double)(k) * LN2_LO;
            a = h - l;
            c = h - a - l;
        } else if (hx < 0x3c900000) {
            return x;
        }
        double f = 0.5 * a;
        double s = a * f;
        double r = 1.0 + s * (-0.03333333333333313 + s * (0.0015873015872548146 + s * (-7.93650757867488e-05 + s * (4.008217827329362e-06 + s * (-2.0109921818362437e-07)))));
        double t = 3.0 - r * f;
        double e = s * ((r - t) / (6.0 - a * t));
        if (k == 0) {
            return a - (a * e - s);
        }
        e = a * (e - c) - c;
        e = e - s;
        if (k == -1) {
            return 0.5 * (a - e) - 0.5;
        }
        if (k == 1) {
            if (a < -0.25) {
                return -2.0 * (e - (a + 0.5));
            }
            return 1.0 + 2.0 * (a - e);
        }
        if (k <= -2 || k > 56) {
            t = 1.0 - (e - a);
            if (k == 1024) {
                return t * 2.0 * words(0x7fe00000, 0) - 1.0;
            }
            return t * words(0x3ff00000 + (k * (1L << 20)), 0) - 1.0;
        }
        if (k < 20) {
            t = words(0x3ff00000 - (0x200000 >> (k)), 0) - (e - a);
        } else {
            t = a - (e + words((1023 - k) * (1L << 20), 0)) + 1.0;
        }
        return t * words(0x3ff00000 + (k * (1L << 20)), 0);
    }

    static double m_log(double x) {
        if (x != x || x == Double.POSITIVE_INFINITY) {
            return x;
        }
        if (x == 0.0) {
            return -Double.POSITIVE_INFINITY;
        }
        if (x < 0.0) {
            return Double.NaN;
        }
        long k = 0;
        if (hi(x) < 0x100000) {
            k = -54;
            x = x * TWO54;
        }
        long hx = hi(x);
        k = k + (hx >> 20) - 1023;
        hx = hx & 0xfffff;
        long i = (hx + 0x95f64) & 0x100000;
        x = words(hx | (i ^ 0x3ff00000), lo(x));
        k = k + (i >> 20);
        double f = x - 1.0;
        double d = (double)(k);
        double r = 0.0;
        if ((0xfffff & (2 + hx)) < 3) {
            if (f == 0.0) {
                return d * LN2_HI + d * LN2_LO;
            }
            r = f * f * (0.5 - 0.3333333333333333 * f);
            if (k == 0) {
                return f - r;
            }
            return d * LN2_HI - (r - d * LN2_LO - f);
        }
        double s = f / (2.0 + f);
        double z = s * s;
        double w = z * z;
        double t1 = w * (0.3999999999940942 + w * (0.22222198432149784 + w * 0.15313837699209373));
        double t2 = z * (0.6666666666666735 + w * (0.2857142874366239 + w * (0.1818357216161805 + w * 0.14798198605116586)));
        r = t2 + t1;
        if (((hx - 0x6147a) | (0x6b851 - hx)) > 0) {
            w = 0.5 * f * f;
            if (k == 0) {
                return f - (w - s * (w + r));
            }
            return d * LN2_HI - (w - (s * (w + r) + d * LN2_LO) - f);
        }
        if (k == 0) {
            return f - s * (f - r);
        }
        return d * LN2_HI - (s * (f - r) - d * LN2_LO - f);
    }

    static double m_log1p(double x) {
        if (x != x || x == Double.POSITIVE_INFINITY) {
            return x;
        }
        if (x == -1.0) {
            return -Double.POSITIVE_INFINITY;
        }
        if (x < -1.0) {
            return Double.NaN;
        }
        long ax = hi(x) & 0x7fffffff;
        long k = 1;
        long hu = 1;
        double f = 0.0;
        double c = 0.0;
        double u = 0.0;
        if (x < 0.41422) {
            if (ax < 0x3e200000) {
                if (ax < 0x3c900000) {
                    return x;
                }
                return x - x * x * 0.5;
            }
            if (x > 0.0 || hi(x) <= 0xbfd2bec3L) {
                k = 0;
                f = x;
            }
        }
        if (k != 0) {
            if (ax < 0x43400000) {
                u = 1.0 + x;
                k = (hi(u) >> 20) - 1023;
                c = k > 0 ? 1.0 - (u - x) : x - (u - 1.0);
                c = c / u;
            } else {
                u = x;
                k = (hi(u) >> 20) - 1023;
                c = 0.0;
            }
            hu = hi(u) & 0xfffff;
            if (hu < 0x6a09e) {
                u = words(hu | 0x3ff00000, lo(u));
            } else {
                k = k + 1;
                u = words(hu | 0x3fe00000, lo(u));
                hu = (0x100000 - hu) >> 2;
            }
            f = u - 1.0;
        }
        double d = (double)(k);
        double h = 0.5 * f * f;
        double r = 0.0;
        if (hu == 0) {
            if (f == 0.0) {
                if (k == 0) {
                    return 0.0;
                }
                c = c + d * LN2_LO;
                return d * LN2_HI + c;
            }
            r = h * (1.0 - 0.6666666666666666 * f);
            if (k == 0) {
                return f - r;
            }
            return d * LN2_HI - (r - (d * LN2_LO + c) - f);
        }
        double s = f / (2.0 + f);
        double z = s * s;
        r = z * (0.6666666666666735 + z * (0.3999999999940942 + z * (0.2857142874366239 + z * (0.22222198432149784 + z * (0.1818357216161805 + z * (0.15313837699209373 + z * 0.14798198605116586))))));
        if (k == 0) {
            return f - (h - s * (h + r));
        }
        return d * LN2_HI - (h - (s * (h + r) + (d * LN2_LO + c)) - f);
    }

    static double m_log2(double x) {
        if (x != x || x == Double.POSITIVE_INFINITY) {
            return x;
        }
        if (x == 0.0) {
            return -Double.POSITIVE_INFINITY;
        }
        if (x < 0.0) {
            return Double.NaN;
        }
        long k = 0;
        if (hi(x) < 0x100000) {
            k = -54;
            x = x * TWO54;
        }
        if (x == 1.0) {
            return 0.0;
        }
        long hx = hi(x);
        k = k + (hx >> 20) - 1023;
        hx = hx & 0xfffff;
        long i = (hx + 0x95f64) & 0x100000;
        x = words(hx | (i ^ 0x3ff00000), lo(x));
        k = k + (i >> 20);
        double y = (double)(k);
        double f = x - 1.0;
        double h = 0.5 * f * f;
        double s = f / (2.0 + f);
        double z = s * s;
        double w = z * z;
        double t1 = w * (0.3999999999940942 + w * (0.22222198432149784 + w * 0.15313837699209373));
        double t2 = z * (0.6666666666666735 + w * (0.2857142874366239 + w * (0.1818357216161805 + w * 0.14798198605116586)));
        double r = s * (h + (t2 + t1));
        double a = words(hi(f - h), 0);
        double b = f - a - h + r;
        double vh = a * 1.4426950407214463;
        double vl = (b + a) * 1.6751713164886512e-10 + b * 1.4426950407214463;
        w = y + vh;
        vl = vl + (y - w + vh);
        return vl + w;
    }

    static double m_log10(double x) {
        if (x != x || x == Double.POSITIVE_INFINITY) {
            return x;
        }
        if (x == 0.0) {
            return -Double.POSITIVE_INFINITY;
        }
        if (x < 0.0) {
            return Double.NaN;
        }
        long k = 0;
        if (hi(x) < 0x100000) {
            k = -54;
            x = x * TWO54;
        }
        long hx = hi(x);
        k = k + (hx >> 20) - 1023;
        long i = k < 0 ? 1 : 0;
        double y = (double)(k + i);
        x = words((hx & 0xfffff) | ((1023 - i) * (1L << 20)), lo(x));
        return y * 3.694239077158931e-13 + 0.4342944819032518 * m_log(x) + y * 0.30102999566361177;
    }

    static double m_sinh(double x) {
        if (x != x || Math.abs(x) == Double.POSITIVE_INFINITY) {
            return x;
        }
        double h = x < 0.0 ? -0.5 : 0.5;
        double a = Math.abs(x);
        double t = 0.0;
        if (a < 22.0) {
            if (a < 3.725290298461914e-09) {
                return x;
            }
            t = m_expm1(a);
            if (a < 1.0) {
                return h * (2.0 * t - t * t / (t + 1.0));
            }
            return h * (t + t / (t + 1.0));
        }
        if (a < 709.7822265625) {
            return h * m_exp(a);
        }
        if (a <= 710.4758600739439) {
            t = m_exp(0.5 * a);
            return h * t * t;
        }
        return x * Double.POSITIVE_INFINITY;
    }

    static double m_cosh(double x) {
        double a = Math.abs(x);
        if (a != a || a == Double.POSITIVE_INFINITY) {
            return a;
        }
        long ix = hi(a);
        double t = 0.0;
        if (ix < 0x3fd62e43) {
            t = m_expm1(a);
            if (ix < 0x3c800000) {
                return 1.0 + t;
            }
            return 1.0 + t * t / (1.0 + t + (1.0 + t));
        }
        if (ix < 0x40360000) {
            t = m_exp(a);
            return 0.5 * t + 0.5 / t;
        }
        if (ix < 0x40862e42) {
            return 0.5 * m_exp(a);
        }
        if (a <= 710.4758600739439) {
            t = m_exp(0.5 * a);
            return 0.5 * t * t;
        }
        return Double.POSITIVE_INFINITY;
    }

    static double m_tanh(double x) {
        if (x != x) {
            return x;
        }
        double a = Math.abs(x);
        double z = 1.0;
        double t = 0.0;
        if (a < 22.0) {
            if (a < 3.725290298461914e-09) {
                return x;
            }
            if (a >= 1.0) {
                t = m_expm1(2.0 * a);
                z = 1.0 - 2.0 / (t + 2.0);
            } else {
                t = m_expm1(-2.0 * a);
                z = -t / (t + 2.0);
            }
        }
        return x < 0.0 ? -z : z;
    }

    static double m_asinh(double x) {
        if (x != x || Math.abs(x) == Double.POSITIVE_INFINITY) {
            return x;
        }
        long ix = hi(x) & 0x7fffffff;
        double a = Math.abs(x);
        double t = 0.0;
        if (ix < 0x3e300000) {
            return x;
        }
        if (ix > 0x41b00000) {
            a = m_log(a) + LN2;
        } else if (ix > 0x40000000) {
            a = m_log(2.0 * a + 1.0 / (Math.sqrt(x * x + 1.0) + a));
        } else {
            t = x * x;
            a = m_log1p(a + t / (1.0 + Math.sqrt(1.0 + t)));
        }
        return x < 0.0 ? -a : a;
    }

    static double m_acosh(double x) {
        if (!(x >= 1.0)) {
            return Double.NaN;
        }
        if (x == Double.POSITIVE_INFINITY) {
            return x;
        }
        if (x == 1.0) {
            return 0.0;
        }
        long hx = hi(x);
        double t = 0.0;
        if (hx >= 0x41b00000) {
            return m_log(x) + LN2;
        }
        if (hx > 0x40000000) {
            t = x * x;
            return m_log(2.0 * x - 1.0 / (x + Math.sqrt(t - 1.0)));
        }
        t = x - 1.0;
        return m_log1p(t + Math.sqrt(2.0 * t + t * t));
    }

    static double m_atanh(double x) {
        double a = Math.abs(x);
        if (!(a <= 1.0)) {
            return Double.NaN;
        }
        if (a == 1.0) {
            return x * Double.POSITIVE_INFINITY;
        }
        if (a < 3.725290298461914e-09) {
            return x;
        }
        double t = 0.0;
        if (a < 0.5) {
            t = a + a;
            t = 0.5 * m_log1p(t + t * a / (1.0 - a));
        } else {
            t = 0.5 * m_log1p((a + a) / (1.0 - a));
        }
        return x < 0.0 ? -t : t;
    }

    static double m_cbrt(double x) {
        if (x == 0.0 || x != x || Math.abs(x) == Double.POSITIVE_INFINITY) {
            return x;
        }
        double a = Math.abs(x);
        double t = 0.0;
        if (hi(a) < 0x100000) {
            t = words(hi(a * TWO54) / 3 + 0x297f7893, 0);
        } else {
            t = words(hi(a) / 3 + 0x2a9f7893, 0);
        }
        double r = t * t * (t / a);
        t = t * (1.87595182427177 + r * (-1.8849797954337717 + r * 1.6214297201053545) + r * r * r * (-0.758397934778766 + r * 0.14599619288661245));
        long h = hi(t);
        long l = lo(t);
        if (l >= 0x80000000L) {
            h = h + 1;
        }
        t = words(h, (l + 0x80000000L) & 0xc0000000L);
        r = a / (t * t);
        r = (r - t) / (t + t + r);
        t = t + t * r;
        return x < 0.0 ? -t : t;
    }

    static double m_pow(double x, double y) {
        if (y == 0.0) {
            return 1.0;
        }
        if (x != x || y != y) {
            return Double.NaN;
        }
        double a = Math.abs(x);
        double b = Math.abs(y);
        if (b == Double.POSITIVE_INFINITY) {
            if (a == 1.0) {
                return Double.NaN;
            }
            if (a > 1.0) {
                return y > 0.0 ? Double.POSITIVE_INFINITY : 0.0;
            }
            return y < 0.0 ? Double.POSITIVE_INFINITY : 0.0;
        }
        long odd = 0;
        if (b < 9007199254740992.0 && b == Math.floor(b) && ((long)(b) & 1) == 1) {
            odd = 1;
        }
        long neg = hi(x) >> 31;
        if (y == 1.0) {
            return x;
        }
        if (y == 2.0) {
            return x * x;
        }
        if (y == 0.5 && neg == 0) {
            return Math.sqrt(x);
        }
        double sign = neg == 1 && odd == 1 ? -1.0 : 1.0;
        if (a == 0.0) {
            return sign * (y > 0.0 ? 0.0 : Double.POSITIVE_INFINITY);
        }
        if (a == Double.POSITIVE_INFINITY) {
            return sign * (y > 0.0 ? Double.POSITIVE_INFINITY : 0.0);
        }
        if (neg == 1 && b != Math.floor(b)) {
            return Double.NaN;
        }
        if (y == -1.0) {
            return a > 5.562684646268003e-309 ? 1.0 / x : sign * Double.POSITIVE_INFINITY;
        }
        if (a == 1.0) {
            return sign;
        }
        long ix = hi(a);
        long iy = hi(b);
        double t = 0.0;
        double t1 = 0.0;
        double t2 = 0.0;
        double u = 0.0;
        double v = 0.0;
        double w = 0.0;
        long n = 0;
        long j = 0;
        long k = 0;
        if (iy > 0x41e00000 && (iy > 0x43f00000 || ix < 0x3fefffff || ix > 0x3ff00000)) {
            return sign * ((a > 1.0) == (y > 0.0) ? Double.POSITIVE_INFINITY : 0.0);
        }
        if (iy > 0x41e00000) {
            t = a - 1.0;
            w = t * t * (0.5 - t * (0.3333333333333333 - t * 0.25));
            u = 1.4426950216293335 * t;
            v = t * 1.9259629911266175e-08 - w * 1.4426950408889634;
            t1 = words(hi(u + v), 0);
            t2 = v - (t1 - u);
        } else {
            if (ix < 0x100000) {
                a = a * 9007199254740992.0;
                n = -53;
                ix = hi(a);
            }
            n = n + (ix >> 20) - 1023;
            j = ix & 0xfffff;
            ix = j | 0x3ff00000;
            if (j > 0x3988e) {
                if (j < 0xbb67a) {
                    k = 1;
                } else {
                    n = n + 1;
                    ix = ix - 0x100000;
                }
            }
            a = words(ix, lo(a));
            double bp = k == 1 ? 1.5 : 1.0;
            double dh = k == 1 ? 0.5849624872207642 : 0.0;
            double dl = k == 1 ? 1.350039202129749e-08 : 0.0;
            u = a - bp;
            v = 1.0 / (a + bp);
            double ss = u * v;
            double sh = words(hi(ss), 0);
            double th = words(((ix >> 1) | 0x20000000) + 0x80000 + (k * (1L << 18)), 0);
            double tl = a - (th - bp);
            double sl = v * (u - sh * th - sh * tl);
            double s2 = ss * ss;
            double r = s2 * s2 * (0.5999999999999946 + s2 * (0.4285714285785502 + s2 * (0.33333332981837743 + s2 * (0.272728123808534 + s2 * (0.23066074577556175 + s2 * 0.20697501780033842)))));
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
            t = (double)(n);
            t1 = words(hi(u + v + dh + t), 0);
            t2 = v - (t1 - t - dh - u);
        }
        w = words(hi(y), 0);
        v = (y - w) * t1 + y * t2;
        u = w * t1;
        t = v + u;
        if (t >= 1024.0 && (t > 1024.0 || v + 8.008566259537294e-17 > t - u)) {
            return sign * Double.POSITIVE_INFINITY;
        }
        if (t <= -1075.0 && (t < -1075.0 || v <= t - u)) {
            return sign * 0.0;
        }
        j = hi(t);
        ix = j & 0x7fffffff;
        n = 0;
        if (ix > 0x3fe00000) {
            n = j + (0x100000 >> ((ix >> 20) - 1022));
            k = ((n & 0x7fffffff) >> 20) - 1023;
            t = words(n & (0xffffffffL ^ (0xfffff >> (k))), 0);
            n = ((n & 0xfffff) | 0x100000) >> (20 - k);
            if (j >= 0x80000000L) {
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
        j = hi(t) + (n * (1L << 20));
        if (j < 0x100000) {
            t = scale(t, n);
        } else {
            t = words(j, lo(t));
        }
        return sign * t;
    }
}
