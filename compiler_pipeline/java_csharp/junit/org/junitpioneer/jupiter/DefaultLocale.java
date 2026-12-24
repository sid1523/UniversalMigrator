package org.junitpioneer.jupiter;
import java.lang.annotation.*;
@Retention(RetentionPolicy.RUNTIME) @Target({ElementType.METHOD, ElementType.TYPE}) public @interface DefaultLocale { String value() default ""; String language() default ""; String country() default ""; String variant() default ""; }
