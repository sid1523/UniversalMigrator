package org.junit.jupiter.params.provider;
public @interface ValueSource { int[] ints() default {}; long[] longs() default {}; double[] doubles() default {}; String[] strings() default {}; boolean[] booleans() default {}; Class<?>[] classes() default {}; }
