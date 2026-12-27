package com.morad.mobox;

import java.io.IOException;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

// Construct only from one stable release response. Do not mix assets from different releases.
final class UpdateRelease {
    private static final Pattern TAG = Pattern.compile("[vV]?[0-9]{1,8}(?:\\.[0-9]{1,8}){1,3}");
    private static final Pattern CHECKSUM = Pattern.compile("^([a-fA-F0-9]{64})[ \\t]+\\*?MoBox\\.apk$");
    final String tag, version;
    private final String base;
    private String apk, sums;
    private boolean invalid;
    UpdateRelease(String tag) {
        this.tag = tag;
        version = tag.replaceFirst("^[vV]", "");
        invalid = !TAG.matcher(tag).matches();
        base = "https://github.com/aghamorad/mobox/releases/download/" + tag + "/";
    }
    void add(String name, String url) {
        if ("MoBox.apk".equals(name)) {invalid |= apk != null || !(base + name).equals(url); apk = url;}
        if ("SHA256SUMS.txt".equals(name)) {invalid |= sums != null || !(base + name).equals(url); sums = url;}
    }
    boolean ready() {return !invalid && apk != null && sums != null;}
    String apkUrl() {return apk;}
    String checksumUrl() {return sums;}
    static String expectedHash(String manifest) throws IOException {
        String digest = null;
        for (String line : manifest.split("\\r?\\n")) {
            String trimmed = line.trim();
            if (!(trimmed.endsWith(" MoBox.apk") || trimmed.endsWith("\tMoBox.apk") ||
                  trimmed.endsWith(" *MoBox.apk") || trimmed.endsWith("\t*MoBox.apk"))) continue;
            Matcher match = CHECKSUM.matcher(trimmed);
            if (!match.matches() || digest != null) throw new IOException("Invalid or ambiguous MoBox.apk checksum.");
            digest = match.group(1).toLowerCase(Locale.ROOT);
        }
        if (digest == null) throw new IOException("Missing MoBox.apk checksum.");
        return digest;
    }
}
