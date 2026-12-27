"""Measure thread allocations and wall time of actual metadata reader. Not Android PSS/CPU."""
from android_offline import APP, SRC, method
import subprocess,tempfile
from pathlib import Path
src="""package com.morad.mobox;
import java.io.*; import java.nio.charset.StandardCharsets; import java.util.*;
import com.sun.management.ThreadMXBean; import java.lang.management.ManagementFactory;
class ResponseBench {
 static int sink;
 public static void main(String[] args) throws Exception {
 ThreadMXBean bean=(ThreadMXBean)ManagementFactory.getThreadMXBean();
 for(int size:new int[]{32*1024,4*1024*1024}){
 byte[] input=new byte[size]; long[] time=new long[21],alloc=new long[21]; int accepted=0;
 for(int k=-5;k<21;k++){
 long t=System.nanoTime(),b=bean.getThreadAllocatedBytes(Thread.currentThread().getId());
 boolean ok=true; try{sink^=readStream(new ByteArrayInputStream(input)).length();}catch(IOException limit){ok=false;}
 if(k>=0){time[k]=System.nanoTime()-t;alloc[k]=bean.getThreadAllocatedBytes(Thread.currentThread().getId())-b;if(ok)accepted++;}
 } Arrays.sort(time);Arrays.sort(alloc);System.out.println(size+" bytes: accepted="+accepted+"/21 median_us="+time[10]/1000+" allocated_bytes="+alloc[10]);}}
"""+method('MainActivity.java','private static String readStream(')+'}'
with tempfile.TemporaryDirectory() as d:
 d=Path(d); (d/'ResponseBench.java').write_text(src); extra=[str(SRC/'SafePayload.java')] if (SRC/'SafePayload.java').is_file() else []
 subprocess.run(['javac','--release','11','-d',str(d),str(d/'ResponseBench.java'),*extra],check=True)
 subprocess.run(['java','-Xms64m','-Xmx128m','-cp',str(d),'com.morad.mobox.ResponseBench'],check=True)
