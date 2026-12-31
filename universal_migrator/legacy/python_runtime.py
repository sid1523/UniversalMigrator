"""Target runtime for the portable Python command-line subset."""

C_CLI = '''
#include <sys/stat.h>
#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <wchar.h>
#endif
static int64_t cli_count;
static char **cli_arguments;
static const char *cli_arg(int64_t index) {
    if (index < 0) index += cli_count;
    if (index < 0 || index >= cli_count) trap();
    return cli_arguments[index];
}
static int64_t file_size(const char *path) {
#ifdef _WIN32
    int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, NULL, 0);
    if (length <= 0 || (size_t)length > SIZE_MAX / sizeof(wchar_t)) trap();
    wchar_t *wide = (wchar_t *)malloc((size_t)length * sizeof(wchar_t));
    if (!wide) trap();
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, wide, length)) {
        free(wide);
        trap();
    }
    struct _stat64 info;
    int failed = _wstat64(wide, &info);
    free(wide);
    if (failed || (info.st_mode & _S_IFMT) != _S_IFREG) trap();
#else
    struct stat info;
    if (stat(path, &info) || !S_ISREG(info.st_mode)) trap();
#endif
    if (info.st_size < 0 || (uintmax_t)info.st_size > INT64_MAX) trap();
    return (int64_t)info.st_size;
}
static void cli_exit(int64_t status) {
    if (status < 0 || status > 255) trap();
    exit((int)status);
}
static void cli_exit_message(const char *message) {
    fprintf(stderr, "%s\\n", message);
    exit(1);
}
'''

CLI_RUNTIME = {
    'c': C_CLI,
    'cpp': C_CLI,
    'python': '''
import os as _cli_os
import stat as _cli_stat
import sys as _cli_sys
cli_count = len(_cli_sys.argv)
def cli_arg(index):
    if index < 0:
        index += cli_count
    if not 0 <= index < cli_count:
        raise IndexError("command-line argument unavailable")
    return _cli_sys.argv[index]
def file_size(path):
    info = _cli_os.stat(path)
    if not _cli_stat.S_ISREG(info.st_mode) or not 0 <= info.st_size < 2**63:
        raise ValueError("file size requires a regular file in signed 64-bit range")
    return info.st_size
def cli_exit(status):
    if not 0 <= status <= 255:
        raise ValueError("exit status outside byte range")
    raise SystemExit(status)
def cli_exit_message(message):
    raise SystemExit(message)
''',
    'java': '''
    static String[] cli_arguments;
    static String cli_arg(long index) {
        long count = (long)cli_arguments.length + 1;
        if (index < 0) index += count;
        if (index < 0 || index >= count) throw new IndexOutOfBoundsException("command-line argument unavailable");
        if (index == 0) return Main.class.getSimpleName();
        return cli_arguments[(int)(index - 1)];
    }
    static long file_size(String path) {
        try {
            var info = java.nio.file.Files.readAttributes(java.nio.file.Paths.get(path),
                java.nio.file.attribute.BasicFileAttributes.class);
            if (!info.isRegularFile() || info.size() < 0) throw new IllegalArgumentException("regular file required");
            return info.size();
        } catch (java.io.IOException error) {
            throw new java.io.UncheckedIOException(error);
        }
    }
    static void cli_exit(long status) {
        if (status < 0 || status > 255) throw new IllegalArgumentException("exit status outside byte range");
        System.exit((int)status);
    }
    static void cli_exit_message(String message) {
        System.err.println(message);
        System.exit(1);
    }
''',
    'csharp': '''
    private static string[] cli_arguments = Array.Empty<string>();
    private static string cli_arg(long index) {
        long count = cli_arguments.LongLength + 1;
        if (index < 0) index += count;
        if (index < 0 || index >= count) throw new IndexOutOfRangeException("command-line argument unavailable");
        if (index == 0) return Environment.GetCommandLineArgs()[0];
        return cli_arguments[index - 1];
    }
    private static long file_size(string path) {
        var info = new System.IO.FileInfo(path);
        if (!info.Exists || (info.Attributes & System.IO.FileAttributes.Directory) != 0)
            throw new System.IO.FileNotFoundException("regular file required", path);
        return info.Length;
    }
    private static void cli_exit(long status) {
        if (status < 0 || status > 255) throw new ArgumentOutOfRangeException(nameof(status));
        Environment.Exit((int)status);
    }
    private static void cli_exit_message(string message) {
        Console.Error.WriteLine(message);
        Environment.Exit(1);
    }
''',
    'rust': '''
fn cli_argc() -> i64 { std::env::args_os().count() as i64 }
fn cli_arg(mut index: i64) -> String {
    if index < 0 { index += cli_argc(); }
    assert!(index >= 0 && index < cli_argc(), "command-line argument unavailable");
    std::env::args_os().nth(index as usize).unwrap().into_string().expect("non-Unicode argument")
}
fn file_size(path: String) -> i64 {
    let info = std::fs::metadata(path).expect("file unavailable");
    assert!(info.is_file() && info.len() <= i64::MAX as u64, "regular file required");
    info.len() as i64
}
fn cli_exit(status: i64) {
    assert!(status >= 0 && status <= 255, "exit status outside byte range");
    std::process::exit(status as i32);
}
fn cli_exit_message(message: String) {
    eprintln!("{}", message);
    std::process::exit(1);
}
''',
}

C_CLI_FINISH = '''
#ifdef _WIN32
#include <windows.h>
static void cli_use_unicode_argv(void) {
    typedef LPWSTR *(WINAPI *SplitCommandLine)(LPCWSTR, int *);
    HMODULE shell = LoadLibraryExW(L"shell32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!shell) trap();
    SplitCommandLine split = (SplitCommandLine)GetProcAddress(shell, "CommandLineToArgvW");
    int count;
    LPWSTR *wide = split ? split(GetCommandLineW(), &count) : NULL;
    if (!wide || count < 1 || (size_t)count > SIZE_MAX / sizeof(char *)) trap();
    cli_arguments = (char **)alloc((size_t)count * sizeof(char *));
    cli_count = count;
    for (int i = 0; i < count; ++i) {
        int length = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1, NULL, 0, NULL, NULL);
        if (!length) trap();
        cli_arguments[i] = (char *)alloc((size_t)length);
        if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide[i], -1, cli_arguments[i], length, NULL, NULL)) trap();
    }
    LocalFree(wide);
    FreeLibrary(shell);
}
#else
static void cli_use_unicode_argv(void) {}
#endif
static void cli_finish(int64_t status, const char *out, const char *error) {
    fputs(out, stdout);
    fputs(error, stderr);
    exit((int)status);
}
'''

CLI_FINISH = {
    'c': C_CLI_FINISH,
    'cpp': C_CLI_FINISH,
    'python': '''
def cli_finish(status, out, error):
    _cli_sys.stdout.write(out)
    _cli_sys.stderr.write(error)
    raise SystemExit(status)
''',
    'java': '''
    static void cli_finish(long status, String out, String error) {
        System.out.print(out.replace("\\n", System.lineSeparator()));
        System.err.print(error.replace("\\n", System.lineSeparator()));
        System.exit((int)status);
    }
''',
    'csharp': '''
    private static void cli_finish(long status, string output, string error) {
        Console.Out.Write(output.Replace("\\n", Environment.NewLine));
        Console.Error.Write(error.Replace("\\n", Environment.NewLine));
        Environment.Exit((int)status);
    }
''',
    'rust': '''
fn cli_finish(status: i64, out: String, error: String) -> ! {
    use std::io::{self, Write};
    #[cfg(windows)]
    let (out, error) = (out.replace('\\n', "\\r\\n"), error.replace('\\n', "\\r\\n"));
    let mut stdout = io::stdout().lock();
    stdout.write_all(out.as_bytes()).expect("stdout unavailable");
    stdout.flush().expect("stdout unavailable");
    io::stderr().write_all(error.as_bytes()).expect("stderr unavailable");
    std::process::exit(status as i32);
}
''',
}

C_FLOAT_TO_INT = '''
static int64_t float_to_int(double value) {
    if (!(value >= -0x1p63 && value < 0x1p63)) trap();
    return (int64_t)value;
}
'''
FLOAT_TO_INT = {
    'c': C_FLOAT_TO_INT,
    'cpp': C_FLOAT_TO_INT,
    'python': '''
def float_to_int(value):
    if not -(2**63) <= value < 2**63:
        raise OverflowError("integer conversion outside signed 64-bit range")
    return int(value)
''',
    'java': '''
    static long float_to_int(double value) {
        if (!(value >= -0x1p63 && value < 0x1p63)) throw new ArithmeticException("integer conversion overflow");
        return (long)value;
    }
''',
    'csharp': '''
    private static long float_to_int(double value) => checked((long)value);
''',
    'rust': '''
fn float_to_int(value: f64) -> i64 {
    assert!(value >= -9223372036854775808.0 && value < 9223372036854775808.0, "integer conversion overflow");
    value as i64
}
''',
}
