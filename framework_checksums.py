"""CRC-32/ISO-HDLC over an explicit bounded byte sequence."""
from frontend import Unsupported
from framework_extended import native
CRC_APIS={
 'zlib':'crc32(0L, values, length)',
 'boost':'boost::crc<32, 0x04C11DB7, 0xFFFFFFFF, 0xFFFFFFFF, true, true>(values, length)',
 'guava':'Hashing.crc32().hashBytes(values).padToLong()',
}

def emit_crc(framework):
    if framework=='zlib':
        return native('''#include <zlib.h>
#include <stddef.h>
#include <stdint.h>
/* 0 on success; -1 for invalid arguments. */
int migrate(const unsigned char *values, size_t length, uint32_t *out) {
    if (!out || length > 1000000 || (!values && length)) return -1;
    static const unsigned char empty = 0;
    *out = (uint32_t)crc32(0L, values ? values : &empty, (uInt)length);
    return 0;
}
''', 'C', 'find_package(ZLIB REQUIRED)', 'ZLIB::ZLIB')
    if framework=='boost':
        return native('''#include <boost/crc.hpp>
#include <cstdint>
#include <vector>
#include <stdexcept>
std::uint32_t migrate(const std::vector<unsigned char>& values) {
    if (values.size() > 1000000) throw std::invalid_argument("outside migration domain");
    static const unsigned char empty = 0;
    return static_cast<std::uint32_t>(boost::crc<32, 0x04C11DB7, 0xFFFFFFFF, 0xFFFFFFFF, true, true>(values.empty() ? &empty : values.data(), values.size()));
}
''', 'CXX', 'find_package(Boost REQUIRED)', 'Boost::boost')
    if framework=='guava':
        return {'src/main/java/Migration.java':'''import com.google.common.hash.Hashing;
public final class Migration {
 public static long migrate(byte[] values) {
  if (values == null || values.length > 1000000) throw new IllegalArgumentException("outside migration domain");
  return Hashing.crc32().hashBytes(values).padToLong();
 }
}
''','pom.xml':'<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion><groupId>migration</groupId><artifactId>migration</artifactId><version>1.0.0</version><properties><maven.compiler.source>17</maven.compiler.source><maven.compiler.target>17</maven.compiler.target></properties><dependencies><dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId><version>33.5.0-jre</version></dependency></dependencies></project>\n'}
    raise Unsupported('no CRC emitter')
