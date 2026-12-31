"""Live differential tests for compiler-backed `umig java-python` (JVM vs Python 3)."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from compiler_pipeline.java_python import migrate
from compiler_pipeline.routes.contract import TRAP_EXIT_CODE, RouteError
from compiler_pipeline.routes.javac_toolchain import find_jdk17
from universal_migrator.schemas import validate_against_schema


def _has_jdk17() -> bool:
    try:
        find_jdk17()
        return True
    except RouteError:
        return False


@unittest.skipUnless(_has_jdk17(), "JDK 17+ required")
class JavaPythonRouteTests(unittest.TestCase):
    def _diff(self, files: dict[str, str], main: str, args=()):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            src_dir.mkdir()
            paths = []
            for rel, code in files.items():
                p = src_dir / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(code, encoding="utf-8")
                paths.append(p)
            out = root / "out"
            rep = migrate(
                paths,
                out,
                main=main,
                compare_runs=[{"args": list(args)}],
                trusted=True,
            )
            self.assertEqual(validate_against_schema(rep, "java-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertFalse(rep["proof"])
            return rep

    def test_oop_overloads_inheritance_enums_records(self):
        self._diff(
            {
                "App.java": """
                enum Color {
                    RED(1), GREEN(2), BLUE(3);
                    final int code;
                    Color(int code) { this.code = code; }
                    int doubled() { return code * 2; }
                }
                record Point(int x, int y) {
                    int manhattan() { return Math.abs(x) + Math.abs(y); }
                }
                class Animal {
                    String name;
                    Animal(String name) { this.name = name; }
                    String speak() { return name + ":..."; }
                }
                class Dog extends Animal {
                    Dog(String name) { super(name); }
                    @Override String speak() { return name + ":woof"; }
                    String speak(int n) { return name + ":" + n; }
                }
                public class App {
                    static int add(int a, int b) { return a + b; }
                    static String add(String a, String b) { return a + "+" + b; }
                    public static void main(String[] args) {
                        Animal a = new Dog("Rex");
                        Dog d = new Dog("Max");
                        System.out.println(a.speak());
                        System.out.println(d.speak(3));
                        System.out.println(add(10, 32));
                        System.out.println(add("hi", "there"));
                        for (Color c : Color.values()) {
                            System.out.println(c.name() + "=" + c.ordinal() + ":" + c.doubled());
                        }
                        Point p = new Point(-3, 4);
                        System.out.println(p.x() + "," + p.y() + ":" + p.manhattan());
                        System.out.println(p.equals(new Point(-3, 4)));
                    }
                }
                """,
            },
            main="App",
        )

    def test_semantic_edge_cases_and_probes(self):
        self._diff(
            {
                "Edges.java": """
                public class Edges {
                    public static void main(String[] args) {
                        // Float-to-int saturation (java_float.java)
                        double big = 1e20;
                        System.out.println((int) big);
                        System.out.println((int) -big);
                        // Shift masking (java_shift.java)
                        int one = 1;
                        int s = 32;
                        System.out.println(one << s);
                        System.out.println(-1 >>> 28);
                        // Math.round half toward +infinity (java_round.java)
                        System.out.println(Math.round(-1.5));
                        System.out.println(Math.round(2.5));
                        System.out.println(Math.round(-2.5));
                        // Integer division truncation & modulo
                        System.out.println(-7 / 3);
                        System.out.println(-7 % 3);
                        // Arithmetic exception
                        try {
                            int z = 0;
                            System.out.println(1 / z);
                        } catch (ArithmeticException e) {
                            System.out.println("div0");
                        }
                        // Switch fall-through
                        int v = 2;
                        int acc = 0;
                        switch (v) {
                            case 1: acc += 1;
                            case 2: acc += 10;
                            case 3: acc += 100; break;
                            default: acc += 1000;
                        }
                        System.out.println(acc);
                        // Switch expression
                        String label = switch (v) {
                            case 1 -> "one";
                            case 2, 3 -> "two-or-three";
                            default -> "other";
                        };
                        System.out.println(label);
                    }
                }
                """,
            },
            main="Edges",
        )

    def test_collections_strings_regex_biginteger(self):
        self._diff(
            {
                "Libs.java": """
                import java.util.*;
                import java.util.regex.*;
                import java.math.BigInteger;
                public class Libs {
                    public static void main(String[] args) {
                        ArrayList<String> list = new ArrayList<>();
                        list.add("c");
                        list.add("a");
                        list.add("b");
                        Collections.sort(list);
                        System.out.println(list.toString());
                        System.out.println(String.join("-", list));
                        Map<String, Integer> map = new TreeMap<>();
                        map.put("z", 9);
                        map.put("a", 1);
                        map.put("m", 5);
                        System.out.println(map.toString());
                        StringBuilder sb = new StringBuilder();
                        sb.append("hello").append(' ').append("world");
                        System.out.println(sb.reverse().toString());
                        System.out.println(String.format("%05d %.2f %s", 42, 3.145, "ok"));
                        Matcher m = Pattern.compile("[0-9]+").matcher("a12b345c");
                        while (m.find()) {
                            System.out.println(m.group());
                        }
                        BigInteger bi = BigInteger.valueOf(2).pow(80);
                        System.out.println(bi.toString());
                        int[] arr = {5, 1, 4, 2, 3};
                        Arrays.sort(arr);
                        System.out.println(Arrays.toString(arr));
                    }
                }
                """,
            },
            main="Libs",
        )

    def test_multi_file_package_and_exceptions(self):
        self._diff(
            {
                "demo/MathUtil.java": """
                package demo;
                public class MathUtil {
                    public static int fib(int n) {
                        if (n < 0) throw new IllegalArgumentException("neg");
                        if (n <= 1) return n;
                        return fib(n - 1) + fib(n - 2);
                    }
                }
                """,
                "demo/Main.java": """
                package demo;
                public class Main {
                    public static void main(String[] args) {
                        System.out.println(MathUtil.fib(10));
                        try {
                            System.out.println(MathUtil.fib(-1));
                        } catch (IllegalArgumentException e) {
                            System.out.println("caught:" + e.getMessage());
                        } finally {
                            System.out.println("done");
                        }
                    }
                }
                """,
            },
            main="demo.Main",
        )

    def test_unmapped_jdk_call_traps_with_exit_70(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "TrapApp.java"
            src.write_text(
                """
                public class TrapApp {
                    public static void main(String[] args) {
                        System.out.println(Runtime.getRuntime().availableProcessors());
                    }
                }
                """,
                encoding="utf-8",
            )
            out = root / "out"
            rep = migrate([src], out, main="TrapApp")
            self.assertTrue(rep["traps"])
            proc = subprocess.run([sys.executable, str(out / "migrated.py")], capture_output=True, text=True)
            self.assertEqual(proc.returncode, TRAP_EXIT_CODE)
            self.assertIn("TRAP:", proc.stderr)

    def test_streams_and_collectors(self):
        self._diff(
            {
                "StreamApp.java": """
                import java.util.*;
                import java.util.stream.*;
                public class StreamApp {
                    public static void main(String[] args) {
                        List<Integer> nums = List.of(5, 1, 4, 2, 3, 2);
                        String evens = nums.stream().filter(x -> x % 2 == 0).distinct().sorted().map(x -> String.valueOf(x * 10)).collect(Collectors.joining(","));
                        System.out.println(evens);
                        System.out.println(IntStream.rangeClosed(1, 10).sum());
                        System.out.println(nums.stream().anyMatch(x -> x == 4));
                        System.out.println(nums.stream().allMatch(x -> x > 0));
                        System.out.println(nums.stream().reduce(0, (a, b) -> a + b));
                    }
                }
                """,
            },
            main="StreamApp",
        )

    def test_bytebuffer_data_streams_crypto_base64_zip(self):
        self._diff(
            {
                "IoCryptoApp.java": """
                import java.io.*;
                import java.nio.*;
                import java.nio.charset.StandardCharsets;
                import java.security.MessageDigest;
                import java.util.Base64;
                import java.util.zip.CRC32;
                import java.util.zip.Adler32;
                public class IoCryptoApp {
                    public static void main(String[] args) throws Exception {
                        ByteBuffer bb = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN);
                        bb.putInt(0x12345678).putShort((short) 42).putLong(9876543210L);
                        bb.flip();
                        System.out.println(bb.getInt() + ":" + bb.getShort() + ":" + bb.getLong());

                        ByteArrayOutputStream baos = new ByteArrayOutputStream();
                        DataOutputStream dos = new DataOutputStream(baos);
                        dos.writeInt(777);
                        dos.writeUTF("hello");
                        DataInputStream dis = new DataInputStream(new ByteArrayInputStream(baos.toByteArray()));
                        System.out.println(dis.readInt() + ":" + dis.readUTF());

                        byte[] raw = "universal-migrator".getBytes(StandardCharsets.UTF_8);
                        MessageDigest md = MessageDigest.getInstance("SHA-256");
                        byte[] digest = md.digest(raw);
                        System.out.println(Base64.getEncoder().encodeToString(digest));
                        System.out.println(Base64.getUrlEncoder().withoutPadding().encodeToString(raw));

                        CRC32 crc = new CRC32();
                        crc.update(raw);
                        Adler32 ad = new Adler32();
                        ad.update(raw);
                        System.out.println(crc.getValue() + ":" + ad.getValue());
                    }
                }
                """,
            },
            main="IoCryptoApp",
        )

    def test_java_time_and_bigdecimal(self):
        self._diff(
            {
                "TimeDecApp.java": """
                import java.time.*;
                import java.math.*;
                public class TimeDecApp {
                    public static void main(String[] args) {
                        LocalDate d = LocalDate.of(2026, 12, 26).plusDays(10);
                        System.out.println(d.toString() + ":" + d.getYear());
                        Instant a = Instant.ofEpochSecond(1700000000L);
                        Instant b = a.plusSeconds(90).plusMillis(500);
                        System.out.println(b.toString());
                        System.out.println(Duration.between(a, b).toMillis());
                        BigDecimal x = new BigDecimal("2.55");
                        System.out.println(x.setScale(1, RoundingMode.HALF_UP).toPlainString());
                        System.out.println(x.setScale(1, RoundingMode.HALF_EVEN).toPlainString());
                        System.out.println(new BigDecimal("1.1").add(new BigDecimal("2.2")).toPlainString());
                    }
                }
                """,
            },
            main="TimeDecApp",
        )

    def test_source_error_refused(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "Bad.java"
            src.write_text("public class Bad { public static void main(String[] a) { int x = ; } }\n", encoding="utf-8")
            with self.assertRaises(RouteError) as ctx:
                migrate([src], root / "out", main="Bad")
            self.assertIn("source_error", str(ctx.exception))

    def test_validation_probe_cases_match_jvm(self):
        from compiler_pipeline.routes.conformance import load_probe_cases

        probes = {p.name: p for p in load_probe_cases("java")}
        for name in ("java_float.java", "java_shift.java", "java_round.java"):
            with self.subTest(probe=name):
                self.assertIn(name, probes)
                self._diff({"Main.java": probes[name].read_text(encoding="utf-8")}, main="Main")

    def test_multi_file_oop_codec_library_matches_jvm(self):
        fixture_dir = Path(__file__).resolve().parents[1] / "compiler_pipeline" / "java_python" / "fixtures" / "codec_oop"
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            rep = migrate(
                [fixture_dir],
                out,
                main="codec.CodecSuiteDriver",
                compare_runs=[{"args": []}],
                trusted=True,
            )
            self.assertEqual(validate_against_schema(rep, "java-python-v1"), [])
            self.assertEqual(rep["status"], "tested-only")
            self.assertEqual(rep["traps"], {})
            self.assertGreaterEqual(rep["counts"].get("classes", 0), 7)
            self.assertFalse(rep["proof"])

    def test_warm_java_worker_reuse_and_shutdown(self):
        from compiler_pipeline.routes.javac_toolchain import (
            active_java_worker_pids,
            shutdown_java_workers,
        )

        shutdown_java_workers()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "Hi.java"
            src.write_text('public class Hi { public static void main(String[] a) { System.out.println("ok"); } }\n', encoding="utf-8")
            migrate([src], root / "out1", main="Hi", use_daemon=True)
            pids1 = active_java_worker_pids()
            self.assertEqual(len(pids1), 1)
            migrate([src], root / "out2", main="Hi", use_daemon=True)
            pids2 = active_java_worker_pids()
            self.assertEqual(pids1, pids2)
        shutdown_java_workers()
        self.assertEqual(active_java_worker_pids(), [])

    def test_java_worker_timeout_eviction_and_crash_recovery(self):
        from compiler_pipeline.routes.javac_toolchain import (
            JavaWorkerError,
            JavaWorkerTimeoutError,
            active_java_worker_pids,
            java_worker_request,
            shutdown_java_workers,
        )

        shutdown_java_workers()
        script = (
            "import json, os, sys, time\n"
            "for line in sys.stdin:\n"
            "    req = json.loads(line)\n"
            "    op = req.get('op')\n"
            "    if op == 'sleep':\n"
            "        time.sleep(req.get('sec', 5))\n"
            "    elif op == 'crash':\n"
            "        os._exit(3)\n"
            "    print(json.dumps({'ok': True, 'pid': os.getpid()}), flush=True)\n"
        )
        cmd = [sys.executable, "-u", "-c", script]
        try:
            first = java_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(first["ok"])
            pid1 = first["pid"]
            with self.assertRaises(JavaWorkerTimeoutError):
                java_worker_request(cmd, {"op": "sleep", "sec": 5}, timeout=0.2)
            # Hung worker must be evicted before the next call recovers cleanly.
            self.assertNotIn(pid1, active_java_worker_pids())
            recovered = java_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(recovered["ok"])
            pid2 = recovered["pid"]
            self.assertNotEqual(pid1, pid2)
            with self.assertRaises(JavaWorkerError):
                java_worker_request(cmd, {"op": "crash"}, timeout=5.0)
            self.assertNotIn(pid2, active_java_worker_pids())
            recovered2 = java_worker_request(cmd, {"op": "ping"}, timeout=5.0)
            self.assertTrue(recovered2["ok"])
            self.assertNotEqual(pid2, recovered2["pid"])
        finally:
            shutdown_java_workers()
        self.assertEqual(active_java_worker_pids(), [])

    def test_strip_nbsp_float_sci_unsigned_rint_codepoints_and_map_entry(self):
        self._diff(
            {
                "EdgeFixes.java": """
                import java.util.*;
                public class EdgeFixes {
                    public static void main(String[] args) {
                        String nbsp = "\\u00a0hi\\u00a0";
                        System.out.println(nbsp.trim().length() + " " + nbsp.strip().length() + " " + "\\u00a0".isBlank());
                        float f = 16777216.0f;
                        System.out.println((f + 1.0f) + " " + Math.rint(2.5) + " " + Math.rint(-1.5));
                        System.out.println(Double.compare(-0.0, 0.0) < 0);
                        System.out.println(Integer.toUnsignedString(-1) + " " + Integer.toUnsignedString(-1, 16));
                        String u = "ßé²\\u00a0😀";
                        System.out.println(u.length() + " " + u.codePointCount(0, u.length()));
                        Map<String, Integer> map = new LinkedHashMap<>();
                        map.put("k", 7);
                        for (Map.Entry<String, Integer> e : map.entrySet()) {
                            System.out.println(e.getKey() + "=" + e.getValue());
                        }
                        Map<Character, Integer> cmap = new LinkedHashMap<>();
                        cmap.put('a', 1);
                        cmap.put('b', 2);
                        StringBuilder sb = new StringBuilder();
                        for (Map.Entry<Character, Integer> e : cmap.entrySet()) {
                            sb.append(e.getKey());
                        }
                        System.out.println(sb.toString());
                    }
                }
                """,
            },
            main="EdgeFixes",
        )

    def test_bool_byte_overload_enum_clinit_and_jdk_helpers(self):
        self._diff(
            {
                "Policy.java": """
                public enum Policy { STRICT, LENIENT }
                """,
                "OverloadAndJdk.java": """
                import java.math.BigInteger;
                import java.nio.ByteBuffer;
                import java.nio.charset.Charset;
                import java.util.Arrays;
                public class OverloadAndJdk {
                    static final Policy DEFAULT_POLICY = Policy.LENIENT;
                    final String tag;
                    final int[] buf = new int[2];
                    int pos = 0;
                    OverloadAndJdk(boolean flag) { this.tag = "bool:" + flag; }
                    OverloadAndJdk(byte b) { this.tag = "byte:" + b; }
                    int push(int v) { return (buf[pos++] = v); }
                    public static void main(String[] args) {
                        OverloadAndJdk a = new OverloadAndJdk(true);
                        OverloadAndJdk b = new OverloadAndJdk((byte) 61);
                        System.out.println(DEFAULT_POLICY.name() + " " + a.tag + " " + b.tag + " " + a.push(9) + " " + a.buf[0]);
                        System.out.println(Integer.BYTES + ":" + Long.BYTES + ":" + Short.BYTES + ":" + Integer.compareUnsigned(-1, 1));
                        System.out.println(Integer.reverseBytes(0x12345678) + ":" + Long.reverseBytes(0x0102030405060708L) + ":" + Long.rotateLeft(1L, 62));
                        System.out.println("HelloWorld".regionMatches(true, 5, "world", 0, 5) + ":" + "HelloWorld".regionMatches(5, "world", 0, 5));
                        BigInteger bi = BigInteger.valueOf(128);
                        BigInteger neg = BigInteger.valueOf(-129);
                        System.out.println(bi.bitLength() + ":" + Arrays.toString(bi.toByteArray()) + ":" + neg.bitLength() + ":" + Arrays.toString(neg.toByteArray()));
                        ByteBuffer bb = ByteBuffer.allocate(4);
                        System.out.println(bb.hasArray() + ":" + bb.remaining() + ":" + Charset.forName("UTF-8").name());
                        CharSequence cs = "abc";
                        System.out.println(cs.length() + ":" + cs.charAt(1));
                    }
                }
                """,
            },
            main="OverloadAndJdk",
        )

    def test_overflow_and_loop_index_survive_try_finally_and_break(self):
        self._diff(
            {
                "RangesAndLoops.java": r"""
                import java.util.*;
                public class RangesAndLoops {
                  static void may(int k){ if(k>0) throw new RuntimeException("x"); }
                  static int f1(){ int x=0; try { x=2147483647; may(1); x=5; } catch(RuntimeException e){ } return 0; }
                  static void f2(){ int x=0; try { x=2147483647; may(1); x=5; } finally { System.out.println("f2 "+(x+1)); } }
                  static int f3(boolean c){ int x=1; try { if(c){ x=2147483647; return 1; } x=2; } finally { int y=x+1; System.out.println("f3 "+y); } return 0; }
                  static void f4(){ int i=0; try { i=0; while(i<3){ i++; } throw new RuntimeException("q"); } catch(RuntimeException e){ System.out.println("f4 "+i); } }
                  static void f4b(){ int i=0; try { for(i=0;i<3;i++){ System.out.print("."); } throw new RuntimeException("q"); } catch(RuntimeException e){ System.out.println("f4b "+i); } }
                  static void f5(){ int i; for(i=0;i<10;i++){ try { if(i==3) break; } catch(RuntimeException e){ } } System.out.println("f5 "+i); }
                  static void f6(){ int i; for(i=0;i<10;i++){ if(i==3) break; } System.out.println("f6 "+i); }
                  static void f7(){ int t=0; for(int i=0;i<5;i++){ if(i==1) continue; if(i==4) break; t+=i; } System.out.println("f7 "+t); }
                  static void f8(){ int n=0; outer: for(int i=0;i<4;i++){ for(int j=0;j<4;j++){ if(j==2) continue outer; if(i==3) break outer; n+=10*i+j; } } System.out.println("f8 "+n); }
                  static void f9(){ int range=3,len=4,s=0; for(int i=0;i<range;i++) s+=i; for(int i=0;i<len;i++) s+=i; System.out.println("f9 "+s); }
                  static void f10(int n){ int c=0; for(int i=0;i<n;i++){ c++; if(c>3) return; } System.out.println("f10 "+c); }
                  static void f11(){ int x=2147483640; int k=0; while(k<20){ x=x+1; k++; } System.out.println("f11 "+x); }
                  static void f12(){ int i=0; int g=0; for(i=0;i<5;i++){ if(g==0){ g=1; i=2147483647; continue; } if(i==4) break; g++; if(g>3) break; } System.out.println("f12 "+i+" "+g); }
                  static void f13(){ int i=0; try { for(i=0;i<5;i++){ may(i-1); } } catch(RuntimeException e){ System.out.println("f13 "+i); } }
                  static void f14(){ int x=0; do { x=x+1000000000; } while(x>0 && x<2000000000); System.out.println("f14 "+(x+1000000000)); }
                  static void f15(){ int x=0; { x=2147483647; } System.out.println("f15 "+(x+1)); }
                  static void f16(int k){ int x=0; switch(k){ case 1: x=2147483647; break; default: x=1; } System.out.println("f16 "+(x+1)); }
                  static void f17(){ int[] a={1,2,3}; int s=0; for(int v: a){ s=s+v*1000000000; } System.out.println("f17 "+s); }
                  static void f18(){ char c='z'; int m=c+1; c+=65530; System.out.println("f18 "+m+" "+(int)c); byte b=127; b++; short q=(short)40000; System.out.println(b+" "+q); }
                  static void f19(){ List<Integer> l=new ArrayList<>(); for(int i=0;i<3;i++){ final int j=i; l.add(j); } int i=7; System.out.println("f19 "+l+i); }
                  static void f20(){ int x=0; try { try { x=2147483647; may(1); x=3; } finally { x=x+0; } } catch(RuntimeException e){} System.out.println("f20 "+(x+1)); }
                  static void f21(){ int x=1; for(int k=0;k<2;k++){ try { if(k==0){ x=2147483647; continue; } x=3; } finally { System.out.println("f21 "+(x+1)); } } }
                  static String nul(String s){ return s; }
                  static void f22(){ String s=nul(null); String t=s+"a"; Object o="b"+1+'c'+1.0f+null; System.out.println("f22 "+t+o); }
                  static void f23(){ long h=0; for(int i=0;i<40;i++) h=h*31+i; int ih=0; for(int i=0;i<40;i++) ih=ih*31+i; System.out.println("f23 "+h+" "+ih); }
                  public static void main(String[] a){
                    f1();try{f2();}catch(RuntimeException e){} f3(true);f3(false);f4();f4b();f5();f6();f7();f8();f9();f10(3);f10(9);f11();f12();f13();f14();f15();f16(1);f16(2);f17();f18();f19();f20();f21();f22();f23();
                  }
                }
                """,
            },
            main="RangesAndLoops",
        )

    def test_jumps_out_of_nested_loops_switches_and_blocks(self):
        self._diff(
            {
                "Jumps.java": r"""
                public class Jumps {
                  static void g1(){ int n=0; for(int i=0;i<3;i++){ int k=0; while(true){ k++; if(k>2) break; } n+=k; if(n>50){ System.out.println("LOOPING"); return; } } System.out.println("g1 "+n); }
                  static void g2(){ int n=0; for(int i=0;i<4;i++){ switch(i){ case 1: n+=10; break; case 2: n+=100; break; default: n+=1; } if(n>5000) return; } System.out.println("g2 "+n); }
                  static void g3(){ int n=0; for(int i=0;i<4;i++){ switch(i){ case 1: continue; default: n+=1; } n+=5; } System.out.println("g3 "+n); }
                  static void g4(){ int i=0,n=0; for(;;){ i++; if(i>4) break; if(i==2) continue; n+=i; } System.out.println("g4 "+n); }
                  static void g5(){ int n=0; for(int i=0,j=9;i<j;i++,j--){ if(i==2) continue; n+=i*j; } System.out.println("g5 "+n); }
                  static void g6(){ int n=0; for(int i=0;i<3;i++) n+=i; for(int i=5;i>0;i--) n+=i; for(int i=0;i<2;i++) for(int j=0;j<2;j++) n+=j; for(int v: new int[]{1,2}) { if(v==2) break; n+=v; } System.out.println("g6 "+n); }
                  static int g7(){ int i=0; try { for(i=0;i<5;i++){ if(i==2) throw new IllegalStateException("z"); if(i==1) continue; } } catch(IllegalStateException e){ return i; } return -1; }
                  static void g8(){ int n=0; for(int i=0;i<3;i++){ for(int v: new int[]{1,2,3}){ if(v==2) break; n+=v; } if(n>100) return; } int c=0; for(int i=0;i<3;i++){ do { c++; if(c%2==0) break; } while(c<50); if(c>100) return; } System.out.println("g8 "+n+" "+c); }
                  static void g9(){ int n=0; outer: for(int i=0;i<3;i++){ int w=0; while(w<5){ w++; if(w==3) continue outer; if(i==2) break outer; n+=w; } } System.out.println("g9 "+n); }
                  public static void main(String[] a){ g1();g2();g3();g4();g5();g6();System.out.println("g7 "+g7());g8();g9();Jumps2.main(a); }
                }
                class Jumps2 {
                  static void h1(){ int i=0,n=0; do { i++; if(i%2==0) continue; n+=i; if(n>999) return; } while(i<6); System.out.println("h1 "+i+" "+n); }
                  static void h2(){ int n=0; for(int i=0;i<4;i++){ switch(i){ case 1: case 2: if(n>=0) continue; break; default: n+=1; } n+=5; } System.out.println("h2 "+n); }
                  static void h3(){ int n=0; for(int i=0;i<3;i++){ try { if(i==1) continue; n+=1; } finally { n+=10; } } System.out.println("h3 "+n); }
                  static void h4(){ int n=0; a: for(int i=0;i<3;i++){ for(int j=0;j<3;j++){ if(j==1) continue a; n+=i+j; } } b: { if(n>0) break b; n=99; } System.out.println("h4 "+n); }
                  static void h5(){ int i; for(i=0;i<3;i++); System.out.println("h5 "+i); int n=0; for(int k=0;k<3;k++){ int m=k*2; n+=m; } for(int k=0;k<3;k++){ int m=k*3; n+=m; } System.out.println(n); }
                  public static void main(String[] a){ h1();h2();h3();h4();h5(); }
                }
                """,
            },
            main="Jumps",
        )

    def test_lambdas_functional_interfaces_and_anonymous_classes(self):
        self._diff(
            {
                "M.java": r"""
                import java.util.*;
                import java.util.function.*;
                public class M {
                    interface Op { int run(int a); default int twice(int a) { return run(run(a)); } }
                    interface Src<T> extends Supplier<T> { }
                    static class Add implements Function<Integer, Integer> { public Integer apply(Integer x) { return x + 100; } }
                    static int dbl(int x) { return x * 2; }
                    static int use(Op o, int v) { return o.twice(v); }
                    interface Shape { int area(); }
                    int base = 7; int bump(int d) { base += d; return base; }
                    Shape make(int w) { int h = w + 1; Shape s = new Shape() { public int area() { Shape in = new Shape() { public int area() { return w * h + base; } }; return in.area() + bump(1); } }; int z = h * 2; System.out.println(z); return s; }
                    public static void main(String[] args) {
                        List<Supplier<Integer>> s = new ArrayList<>();
                        List<Op> ops = new ArrayList<>();
                        for (int i = 0; i < 3; i++) { final int j = i; s.add(() -> j * 10); ops.add(x -> x + j); }
                        for (int v : new int[]{7, 8}) s.add(() -> v);
                        for (int i = 0; i < s.size(); i++) System.out.println(s.get(i).get());
                        for (Op o : ops) System.out.println(o.run(5) + " " + o.twice(5));
                        System.out.println(use(M::dbl, 3) + " " + use(x -> x - 1, 3));
                        Function<Integer, Integer> f = new Add(); System.out.println(f.apply(1));
                        BiFunction<Integer, Integer, Integer> g = (a, b) -> a * b; System.out.println(g.apply(6, 7));
                        Predicate<String> p = t -> t.length() > 2; System.out.println(p.test("abc") + " " + p.test("a"));
                        Src<String> src = () -> "héllo 😀"; System.out.println(src.get());
                        Comparator<Integer> c = (a, b) -> b - a; System.out.println(c.compare(1, 5));
                        Runnable r = () -> System.out.println("ran"); r.run();
                        IntBinaryOperator ib = (a, b) -> a + b; System.out.println(ib.applyAsInt(2, 3));
                        List<Op> an = new ArrayList<>();
                        for (int i = 0; i < 2; i++) { final int k = i; an.add(new Op() { public int run(int a) { return a + k; } }); }
                        for (Op o : an) System.out.println(o.run(1));
                        M m = new M(); System.out.println(m.make(3).area() + " " + m.base);
                    }
                }
                """,
            },
            main="M",
        )

    def test_stream_subclasses_and_class_names(self):
        self._diff(
            {
                "O.java": r"""
                import java.io.*;
                public class O {
                    static class My_Thing { static class Inner { } }
                    static class Up extends FilterOutputStream { Up(OutputStream o) { super(o); } @Override public void write(int b) throws IOException { out.write(Character.toUpperCase(b)); } }
                    static class Cnt extends FilterInputStream { int n; Cnt(InputStream i) { super(i); } @Override public int read() throws IOException { int c = in.read(); if (c >= 0) n++; return c; } }
                    static class Rot extends InputStream { int k; @Override public int read() { return k < 5 ? 'a' + k++ : -1; } }
                    public static void main(String[] a) throws IOException {
                        ByteArrayOutputStream bo = new ByteArrayOutputStream(); Up u = new Up(bo); u.write('x'); u.write("hello".getBytes()); u.write("world".getBytes(), 1, 3); u.flush();
                        System.out.println(bo.toString());
                        Cnt c = new Cnt(new ByteArrayInputStream("abcdef".getBytes())); System.out.println(c.read()); byte[] buf = new byte[4]; System.out.println(c.read(buf) + " " + c.n + " " + buf[0]);
                        Rot r = new Rot(); byte[] q = new byte[3]; System.out.println(r.read(q) + " " + q[2]); System.out.println(r.readAllBytes().length);
                        System.out.println(My_Thing.class.getSimpleName() + " " + My_Thing.Inner.class.getSimpleName() + " " + My_Thing.Inner.class.getName() + " " + String.class.getName());
                        System.out.println(new My_Thing().getClass().getSimpleName() + " " + java.util.Map.Entry.class.getSimpleName() + " " + (O.class == O.class));
                    }
                }
                """,
            },
            main="O",
        )


if __name__ == "__main__":
    unittest.main()
