package org.junit.jupiter.api;
import org.junit.jupiter.api.function.Executable;
public class DynamicTest {
    private final String name; private final Executable body;
    private DynamicTest(String name, Executable body) { this.name = name; this.body = body; }
    public static DynamicTest dynamicTest(String name, Executable body) { return new DynamicTest(name, body); }
    public String getDisplayName() { return name; }
    public Executable getExecutable() { return body; }
}
