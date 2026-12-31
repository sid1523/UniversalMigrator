"""Bounded UTF-8 file-context operations. Text is Unicode scalar, excludes NUL.

The frontend accepts a single read/write inside a context-managed open, with
explicit UTF-8 encoding. Reads may use universal newlines; writes require an
explicit no-translation newline policy. Native paths use UTF-8.
"""
C = r'''
#ifdef _WIN32
#include <windows.h>
#endif
static void file_utf8_check(const char *s,size_t n) {
    const unsigned char *p=(const unsigned char*)s;
    for(size_t i=0;i<n;) {
        unsigned c=p[i++],v=c,k=0,min=0;
        if(!c)trap();
        if(c<128)continue;
        if(c>=194&&c<=223){v=c&31;k=1;min=128;}
        else if(c>=224&&c<=239){v=c&15;k=2;min=2048;}
        else if(c>=240&&c<=244){v=c&7;k=3;min=65536;}
        else trap();
        if(k>n-i)trap();
        while(k--){c=p[i++];if((c&192)!=128)trap();v=(v<<6)|(c&63);}
        if(v<min||v>1114111||(v>=55296&&v<=57343))trap();
    }
}
static FILE *file_open_utf8(const char *path,const char *mode) {
    file_utf8_check(path,strlen(path));
#ifdef _WIN32
    int length=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,NULL,0);
    if(length<=0||(size_t)length>SIZE_MAX/sizeof(wchar_t))trap();
    wchar_t *wide=(wchar_t*)malloc((size_t)length*sizeof(wchar_t));
    if(!wide)trap();
    if(!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path,-1,wide,length)){free(wide);trap();}
    wchar_t wide_mode[]={(wchar_t)mode[0],L'b',L'\0'};
    FILE *f=_wfopen(wide,wide_mode);
    free(wide);
#else
    FILE *f=fopen(path,mode);
#endif
    if(!f)trap();return f;
}
static const char *file_read_utf8(const char *path,int universal) {
    FILE *f=file_open_utf8(path,"rb");size_t n=0,cap=4096;
    char *buffer=(char*)malloc(cap);if(!buffer){fclose(f);trap();}
    for(;;){
        if(n==cap){if(cap>SIZE_MAX/2){free(buffer);fclose(f);trap();}cap*=2;char *next=(char*)realloc(buffer,cap);if(!next){free(buffer);fclose(f);trap();}buffer=next;}
        size_t got=fread(buffer+n,1,cap-n,f);n+=got;
        if(ferror(f)){free(buffer);fclose(f);trap();}
        if(feof(f))break;
    }
    if(fclose(f)){free(buffer);trap();}
    if(n==SIZE_MAX){free(buffer);trap();}char *out=(char*)alloc(n+1);memcpy(out,buffer,n);free(buffer);file_utf8_check(out,n);size_t j=0;
    for(size_t i=0;i<n;++i){if(universal&&out[i]=='\r'){out[j++]='\n';if(i+1<n&&out[i+1]=='\n')++i;}else out[j++]=out[i];}
    out[j]=0;return out;
}
static int64_t file_write_utf8(const char *path,const char *text,int append) {
    size_t n=strlen(text);file_utf8_check(text,n);FILE *f=file_open_utf8(path,append?"ab":"wb");
    size_t wrote=fwrite(text,1,n,f);int closed=fclose(f);if(wrote!=n||closed)trap();return slen(text);
}
'''
PYTHON = '''
def file_read_utf8(path, universal):
    with open(path, 'r', encoding='utf-8', newline=None if universal else '') as stream:
        value = stream.read()
    if '\\x00' in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value):
        raise ValueError('file contains text outside the portable Unicode domain')
    return value

def file_write_utf8(path, text, append):
    if '\\x00' in text or any(0xD800 <= ord(c) <= 0xDFFF for c in text):
        raise ValueError('file contains text outside the portable Unicode domain')
    with open(path, 'a' if append else 'w', encoding='utf-8', newline='') as stream:
        return stream.write(text)
'''
JAVA = r'''
    static String file_check_text(String s) {
        if(s.indexOf(0)>=0 || s.codePoints().anyMatch(c->c>=0xd800&&c<=0xdfff))throw new IllegalArgumentException("invalid scalar text");return s;
    }
    static String file_read_utf8(String path,boolean universal) {
        try {String s=file_check_text(java.nio.file.Files.readString(java.nio.file.Paths.get(path),java.nio.charset.StandardCharsets.UTF_8));return universal?s.replace("\r\n","\n").replace("\r","\n"):s;}
        catch(java.io.IOException e){throw new java.io.UncheckedIOException(e);}
    }
    static long file_write_utf8(String path,String text,boolean append) {
        file_check_text(text);
        try {java.nio.file.Files.writeString(java.nio.file.Paths.get(path),text,java.nio.charset.StandardCharsets.UTF_8,java.nio.file.StandardOpenOption.CREATE,java.nio.file.StandardOpenOption.WRITE,append?java.nio.file.StandardOpenOption.APPEND:java.nio.file.StandardOpenOption.TRUNCATE_EXISTING);return slen(text);}
        catch(java.io.IOException e){throw new java.io.UncheckedIOException(e);}
    }
'''
CSHARP = r'''
    private static readonly System.Text.UTF8Encoding file_encoding = new System.Text.UTF8Encoding(false,true);
    private static string file_check_text(string s) {if(s.IndexOf('\0')>=0)throw new ArgumentException("invalid scalar text");return s;}
    private static string file_read_utf8(string path,bool universal) {
        string s=file_check_text(file_encoding.GetString(System.IO.File.ReadAllBytes(path)));return universal?s.Replace("\r\n","\n").Replace("\r","\n"):s;
    }
    private static long file_write_utf8(string path,string text,bool append) {
        byte[] data=file_encoding.GetBytes(file_check_text(text));
        using(var f=new System.IO.FileStream(path,append?System.IO.FileMode.Append:System.IO.FileMode.Create,System.IO.FileAccess.Write,System.IO.FileShare.Read)){f.Write(data,0,data.Length);}return slen(text);
    }
'''
RUST = r'''
fn file_read_utf8(path:String,universal:bool)->String {
    let s=std::fs::read_to_string(path).expect("UTF-8 file read failed");assert!(!s.contains('\0'),"invalid scalar text");if universal{s.replace("\r\n","\n").replace('\r',"\n")}else{s}
}
fn file_write_utf8(path:String,text:String,append:bool)->i64 {
    use std::io::Write;
    assert!(!text.contains('\0'),"invalid scalar text");
    let mut f=std::fs::OpenOptions::new().create(true).write(true).append(append).truncate(!append).open(path).expect("file open failed");f.write_all(text.as_bytes()).expect("file write failed");f.flush().expect("file flush failed");text.chars().count() as i64
}
'''
RUNTIMES={'c':C,'cpp':C,'python':PYTHON,'java':JAVA,'csharp':CSHARP,'rust':RUST}
