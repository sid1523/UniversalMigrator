package org.junit.jupiter.params.provider;
public interface Arguments { Object[] get(); static Arguments of(Object... a) { return () -> a; } static Arguments arguments(Object... a) { return () -> a; } }
