"""Offline behavior checks: compile exact Java methods against synthetic Android lifecycle doubles.
No Android service, network connection or installer is launched."""
import subprocess, tempfile
from pathlib import Path
APP=Path(__file__).resolve().parents[1]
SRC=APP/'src/com/morad/mobox'
def method(file, sig):
    s=(SRC/file).read_text(); start=s.index(sig); i=s.index('{',start); level=1
    while level:
        i+=1
        level+=(s[i]=='{')-(s[i]=='}')
    return s[start:i+1]
def run():
    service='KeepAwakeService.java'; main='MainActivity.java'
    with tempfile.TemporaryDirectory() as t:
        t=Path(t)
        common="""
import java.io.*; import java.nio.charset.StandardCharsets;
class Build {static class VERSION {static int SDK_INT=28;} static class VERSION_CODES {static final int O=26;}}
class Context {static final String UI_MODE_SERVICE="u"; int starts; boolean television,leanback;
Object getSystemService(String key){return new UiModeManager(this);}
PackageManager getPackageManager(){return new PackageManager(this);}
void startService(Intent i){starts++;} void startForegroundService(Intent i){starts++;}}
class UiModeManager { final Context c; UiModeManager(Context c){this.c=c;} int getCurrentModeType(){return c.television?4:1;}}
class PackageManager {static final String FEATURE_LEANBACK="l"; final Context c; PackageManager(Context c){this.c=c;}
boolean hasSystemFeature(String s){return c.leanback;}}
class Configuration {static final int UI_MODE_TYPE_TELEVISION=4;}
class Intent {Intent(Context c, Class<?> cls){}}
"""
        optional=method(service,'static boolean isTelevision(') if 'static boolean isTelevision(' in (SRC/service).read_text() else ''
        checks="""
static int failures, checks;
static void check(boolean ok,String name){checks++; if(!ok) failures++; System.out.println((ok?"PASS ":"FAIL ")+name);}
public static void main(String[] args) throws Exception {
 for(int sdk:new int[]{24,28,34})for(int kind=0;kind<3;kind++){
 Context c=new Context(); c.television=kind==1;c.leanback=kind==2;Build.VERSION.SDK_INT=sdk;
 for(int i=0;i<100;i++)ensureStarted(c);
 check(c.starts==(kind==0?0:100),"SDK "+sdk+" "+new String[]{"phone","UI-mode TV","leanback TV"}[kind]+" starts="+c.starts);}
 class S extends ByteArrayInputStream {boolean closed; S(byte[] b){super(b);} public void close(){closed=true;}}
 S tiny=new S("سلام".getBytes(StandardCharsets.UTF_8));check("سلام".equals(readStream(tiny)),"UTF-8 response");
 check(tiny.closed,"close on success");
 S big=new S(new byte[4*1024*1024]);boolean refused=false;try {readStream(big);}catch(IOException ok){refused=true;}
 check(refused,"oversized control response rejected");check(big.closed,"close on refusal");
 check(big.available()>=2*1024*1024,"oversized response not fully consumed");
 if(failures!=0) throw new AssertionError(failures+" failures / "+checks); }}
"""
        src=common+'class KeepAwakeService {'+optional+method(service,'public static void ensureStarted(')+method(main,'private static String readStream(')+checks
        extra = [str(SRC/'SafePayload.java')] if (SRC/'SafePayload.java').is_file() else []
        if extra:
            src = 'package com.morad.mobox;\n' + src
        (t/'KeepAwakeService.java').write_text(src)
        subprocess.run(['javac','--release','11','-d',str(t),str(t/'KeepAwakeService.java'),*extra],check=True)
        subprocess.run(['java','-cp',str(t),('com.morad.mobox.' if extra else '')+'KeepAwakeService'],check=True)
if __name__=='__main__':run()
