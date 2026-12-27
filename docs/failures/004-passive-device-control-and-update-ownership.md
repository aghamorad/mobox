# Passive refresh, TV ownership and recoverable update

## Root Cause
The previous status read performed device and Git work; navigation clicks requested a full fresh status and repeatedly published identical Swift snapshots. Phone startup inherited a TV-only wake and volume service. Web control had no sufficiently scoped session or confirmed device binding. Installer/update results were not necessarily actual verified outcomes; missing checksums could be accepted. Prior public artifacts are unchanged.

## Detection
Use the offline tests `python3 -m unittest discover -s tests -v`, `bash MoBoxApp/Tests/check-native.sh`, `bash AndroidApp/tests/run.sh` (JDK17 on PATH), and `python3 script/check_harness.py`. Each uses synthetic transports or host fixtures; the native probe is offscreen. New regressions prove passive status has no hardware access, invalid peer/serial/operation is rejected, navigation does not fetch whole status, companion phones do not start the TV guard, and mismatched releases cannot be installed. An accepted launcher/installer handoff is not post-launch/device health.

## Prevention and limits
Use a private child readiness token, authenticated requests, explicit device selection and real terminal outcomes. Keep existing protected installations and fail closed on missing checksum; no verification bypass. Check matched performance by workload and distinguish CPU/footprint of the actual app from host JVM/helper/renderer metrics. Hardware, installed app, unencrypted LAN and legacy pointer security remain separate release holds.
