# The projects' own tests, before and after translation

`java_csharp.py` runs the JUnit tests of a Java project in Java, translates project and tests together with
`java-csharp`, and runs the same tests in C#. Measured on 30 December 2026 (JDK 17, .NET 8, Windows):

| Project | Commit | Java files translated | Tests | Java | C# |
|---|---|---|---|---|---|
| [java-algorithms-implementation](https://github.com/phishman3579/java-algorithms-implementation) | `f2d1157` | 187 | 197 | 197 pass | 197 pass |
| [99-problems](https://github.com/shekhargulati/99-problems) (`java8`) | `7e120de` | 138 | 135 | 135 pass | 135 pass |

JUnit and Hamcrest are replaced by small stand-ins. Benchmarks (`timing`) and the JUnit suite class are left out, and
`assertEquals` calls that `javac` 17 finds ambiguous get a `(long)` cast. Changing one comparison in the translated
`QuickSort` made exactly its test fail, so the tests do reach the translated code.

Lines printed by the programs differ where they print random numbers; the result of every test is the same.

```
python validation/project_tests/java_csharp.py CHECKOUT/java-algorithms-implementation --src src --src test --skip timing --long-cast expected --long-cast expectedResultList --work DIR
python validation/project_tests/java_csharp.py CHECKOUT/99-problems --src java8/src/main/java --src java8/src/test/java --cwd java8 --work DIR
```

Two projects are two projects: both are algorithm collections without outside libraries, which suits this route.
