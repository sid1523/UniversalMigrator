package org.junit.jupiter.api;
import java.lang.annotation.*;
/** Accepted and not obeyed: tests run in the order they are written. */
@Retention(RetentionPolicy.RUNTIME) @Target(ElementType.TYPE) public @interface TestMethodOrder { Class<? extends MethodOrderer> value(); }
