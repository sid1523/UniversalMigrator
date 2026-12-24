package org.junit.jupiter.api;
/** Names for people; the runner prints Java names. */
public interface DisplayNameGenerator { class Standard implements DisplayNameGenerator { } class Simple extends Standard { } class ReplaceUnderscores extends Simple { } }
