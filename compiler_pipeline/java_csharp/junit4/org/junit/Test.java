package org.junit;
public @interface Test {
    class None extends Throwable { }
    Class<? extends Throwable> expected() default None.class;
    long timeout() default 0L;
}
