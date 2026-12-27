package com.morad.mobox;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;

// Size limits apply only to structured control responses, never APKs, channels or media streams.
final class SafePayload {
    static final int METADATA_BYTES = 1024 * 1024;
    static final int TV_CONFIG_BYTES = 8 * 1024 * 1024;
    static String utf8(InputStream input, int limit) throws IOException {
        try (InputStream owned = input) {
            byte[] buf = new byte[8192];
            ByteArrayOutputStream result = new ByteArrayOutputStream(buf.length);
            int n;
            while ((n = owned.read(buf, 0, Math.min(buf.length, limit - result.size() + 1))) != -1) {
                if (n > limit - result.size()) throw new IOException("Control response too large.");
                result.write(buf, 0, n);
            }
            return result.toString("UTF-8");
        }
    }
    private SafePayload() {}
}
