package com.morad.mobox;
class ReleasePolicyTest {
 static final String TAG="v2.3.2", BASE="https://github.com/aghamorad/mobox/releases/download/"+TAG+"/";
 static final String HASH="abcdef0123456789".repeat(4);
 static int n,fail;
 static void expect(boolean v,String name){n++;if(!v)fail++;System.out.println((v?"PASS ":"FAIL ")+name);}
 static boolean ready(String[][] assets){UpdateRelease r=new UpdateRelease(TAG);for(String[] a:assets)r.add(a[0],a[1]);return r.ready();}
 static String[] apk(String name){return new String[]{name,BASE+name};}
 static String[] hash(){return apk("SHA256SUMS.txt");}
 static boolean manifest(String s){try{return HASH.equals(UpdateRelease.expectedHash(s));}catch(Exception e){return false;}}
 public static void main(String[] args) {
 expect(ready(new String[][]{apk("MoBox.apk"),hash()}),"exact assets");
 expect(ready(new String[][]{hash(),apk("Other.apk"),apk("MoBox.apk")}),"order irrelevant");
 expect(!ready(new String[][]{apk("Other.apk"),hash()}),"unrelated APK refused");
 expect(!ready(new String[][]{apk("MoBox.apk")}),"manifest required");
 expect(!ready(new String[][]{apk("MoBox.apk"),apk("MoBox.apk"),hash()}),"ambiguous APK refused");
 expect(!ready(new String[][]{apk("MoBox.apk"),hash(),hash()}),"ambiguous manifest refused");
 expect(!ready(new String[][]{{"MoBox.apk",BASE.replace("v2.3.2","v2.3.1")+"MoBox.apk"},hash()}),"exact tag");
 expect(!ready(new String[][]{{"MoBox.apk",BASE.replace("aghamorad","another")+"MoBox.apk"},hash()}),"fixed repo");
 expect(!ready(new String[][]{{"MoBox.apk",BASE.replace("https:","http:")+"MoBox.apk"},hash()}),"HTTPS only");
 expect(manifest(HASH+"  MoBox.apk\n"),"exact checksum");
 expect(manifest(HASH+" *MoBox.apk\neee  Unrelated\n"),"binary checksum");
 expect(!manifest(HASH+"  another.apk\n"),"unrelated checksum");
 expect(!manifest(HASH+"  MoBox.apk\n"+HASH+"  MoBox.apk\n"),"ambiguous checksum");
 expect(!manifest(HASH+" ignored  MoBox.apk\n"),"extra manifest field refused");
 expect(!manifest(HASH+"  Mo*Box.apk\n"),"asterisk only at start");
 if(fail>0)throw new AssertionError(fail+" failure(s) / "+n);}
}
