"""Compile the actual installer staging + result methods with offline JVM doubles. No Android installer."""
from android_offline import SRC,method
from pathlib import Path
import tempfile,subprocess
src="""
import java.io.*; import java.nio.file.*;
class Build {static class VERSION {static int SDK_INT=28;}}
class Context {}
class Bundle {}
class Intent {static final String EXTRA_INTENT="i"; boolean statusPresent=true; int status; Intent next;
 Intent(){} Intent(Object c,Class<?> k){if(k!=InstallResultActivity.class)throw new AssertionError();}
 boolean hasExtra(String k){return statusPresent;} int getIntExtra(String k,int d){return status;} Intent getParcelableExtra(String k){return next;}}
class Activity {Intent event; int notices,opens,finishes; String message;
 protected void onCreate(Bundle b){} Intent getIntent(){return event;} void startActivity(Intent i){opens++;}
 void finish(){finishes++;} void notice(String m){notices++;message=m;}}
class InstallResultActivity extends Activity {
"""+method('InstallResultActivity.java','@Override protected void onCreate(')+"""
}
class PackageInfo {String packageName="com.morad.mobox",versionName="2.3.2"; int versionCode=25; long getLongVersionCode(){return versionCode;}}
class PackageManager {PackageInfo archive=new PackageInfo(),current=new PackageInfo();boolean capable=true;
 PackageInstaller installer=new PackageInstaller();
 PackageInfo getPackageArchiveInfo(String s,int i){return archive;} PackageInfo getPackageInfo(String s,int i){return current;}
 boolean canRequestPackageInstalls(){return capable;} PackageInstaller getPackageInstaller(){return installer;}}
class PendingIntent {static final int FLAG_UPDATE_CURRENT=2,FLAG_MUTABLE=4;static PendingIntent getActivity(Object c,int id,Intent i,int f){return new PendingIntent();}
 Object getIntentSender(){return this;}}
class PackageInstaller {static final String EXTRA_STATUS="status"; static final int STATUS_FAILURE=1, STATUS_SUCCESS=0,STATUS_PENDING_USER_ACTION=-1;
 int created,abandoned; Session session=new Session(); boolean failOpen;
 static class SessionParams {static final int MODE_FULL_INSTALL=1;SessionParams(int n){} void setAppPackageName(String s){}}
 static class Session implements AutoCloseable {boolean closed,failSync,failCommit,committed;ByteArrayOutputStream data=new ByteArrayOutputStream();
 OutputStream openWrite(String n,int pos,long length){return data;} void fsync(OutputStream s)throws IOException{if(failSync)throw new IOException();}
 void commit(Object o)throws IOException{if(failCommit)throw new IOException();committed=true;} public void close(){closed=true;}}
 int createSession(SessionParams p){return ++created;} Session openSession(int i)throws IOException{if(failOpen)throw new IOException();return session;}
 void abandonSession(int i){abandoned++;}}
class InstallHarness {
 PackageManager pm=new PackageManager(); PackageManager getPackageManager(){return pm;} String getPackageName(){return "com.morad.mobox";}
"""+method('MainActivity.java','private void installApkSession(')+"""
 static int count;static void check(boolean ok,String name){if(!ok)throw new AssertionError(name);count++;System.out.println("PASS "+name);}
 public static void main(String[] args)throws Exception{
 File f=File.createTempFile("package-fixture-", ".bin",new File(args[0]));Files.write(f.toPath(),new byte[]{1,2,3});
 for(String test:new String[]{"ok","wrong-package","wrong-version","not-upgrade","no-permission","missing","open-fail","sync-fail","commit-fail"}){
 InstallHarness h=new InstallHarness(); PackageManager p=h.pm;PackageInstaller i=p.installer;p.current.versionCode=24;
 switch(test){case "wrong-package":p.archive.packageName="other";break;case "wrong-version":p.archive.versionName="2.1";break;
 case "not-upgrade":p.archive.versionCode=24;break;case "no-permission":p.capable=false;break;case "missing":p.archive=null;break;
 case "open-fail":i.failOpen=true;break;case "sync-fail":i.session.failSync=true;break;case "commit-fail":i.session.failCommit=true;break;}
 boolean success=true;try{h.installApkSession(f,h.getPackageName(),"2.3.2");}catch(IOException e){success=false;}
 boolean staged=test.equals("ok")||test.endsWith("-fail");
 check(success==test.equals("ok") && i.created==(staged?1:0) && i.abandoned==(test.endsWith("-fail")?1:0)
 && i.session.closed==(staged&&!i.failOpen) && i.session.committed==success && (!success||i.session.data.size()==3),test+" staging and ownership");}
 for(String mode:new String[]{"success","failure","confirm","missing-screen","recreated","no-status"}){
 InstallResultActivity a=new InstallResultActivity();Intent e=a.event=new Intent();e.status=1;
 if(mode.equals("success"))e.status=0;
 if(mode.equals("confirm")||mode.equals("recreated")||mode.equals("missing-screen")){e.status=-1;if(!mode.equals("missing-screen"))e.next=new Intent();}
 if(mode.equals("no-status"))e.statusPresent=false;
 a.onCreate(mode.equals("recreated")?new Bundle():null);
 check(a.finishes==1 && a.opens==(mode.equals("confirm")?1:0) && (mode.equals("success")== (a.message!=null&&a.message.startsWith("Android confirmed"))),
 mode+" result"); }
 System.out.println(count+" checks");
 }}
"""
with tempfile.TemporaryDirectory() as d:
 d=Path(d);(d/'InstallHarness.java').write_text(src)
 subprocess.run(['javac','--release','11','-d',str(d),str(d/'InstallHarness.java')],check=True)
 subprocess.run(['java','-cp',str(d),'InstallHarness',str(d)],check=True)
