package local.redroid;

import android.content.Context;
import android.database.Cursor;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Base64;
import java.io.*;
import java.util.concurrent.*;
import java.nio.charset.StandardCharsets;

/** Private stdin/stdout worker for Debian's redroid-shared-index. No network listener. */
public final class SharedIndexer implements MediaScannerConnection.MediaScannerConnectionClient {
    private static final String BASE="/storage/emulated/0/Shared/";
    private static final Uri FILES=Uri.parse("content://media/external_primary/file");
    private static final String[] COLS={"_data","_size","date_modified","width","height"};
    private static final int FLAGS = Base64.NO_WRAP;
    private final Context ctx;
    private final MediaScannerConnection scanner;
    private final CountDownLatch connected=new CountDownLatch(1);
    private final BlockingQueue<Boolean> done=new ArrayBlockingQueue<>(1);
    private static volatile long until;
    private static final android.os.IBinder token=new android.os.Binder();
    private static void deadline(long ms){until=SystemClock.elapsedRealtime()+ms;}
    private SharedIndexer(Context c) {
        ctx=c;
        scanner=new MediaScannerConnection(ctx,this);
    }
    public void onMediaScannerConnected(){connected.countDown();}
    public void onScanCompleted(String path,Uri uri){done.offer(uri!=null);}
    private static void reply(String s) {
        System.out.println(s);
        if(System.out.checkError()) System.exit(0);
    }
    private static String encode(String s) {
        return Base64.encodeToString(s.getBytes(StandardCharsets.UTF_8),FLAGS);
    }
    private static String decode(String s) throws Exception {
        String rel=new String(Base64.decode(s,FLAGS),StandardCharsets.UTF_8);
        if(rel.isEmpty() || rel.indexOf('\0')>=0)throw new IOException("path");
        for(String n:rel.split("/",-1)) if(n.isEmpty() || n.startsWith("."))throw new IOException("path");
        return BASE+rel;
    }
    private static boolean safe(String path) throws Exception {
        File f=new File(path);
        if(!path.equals(f.getCanonicalPath()) || f.isDirectory())return false;
        for(File dir=f.getParentFile();dir!=null && (dir.getPath()+"/").startsWith(BASE);dir=dir.getParentFile())
            if(new File(dir,".nomedia").exists())return false;
        if(f.isFile()){
            // Avoid registering plain text or incomplete headers as JPEG/PNG.
            // Let Android recognize mislabeled but otherwise decodable pictures.
            String ext=path.toLowerCase(java.util.Locale.ROOT);
            if(ext.endsWith(".jpg")||ext.endsWith(".jpeg")||ext.endsWith(".png")){
                try(DataInputStream input=new DataInputStream(new FileInputStream(f))){
                    int prefix=input.readInt();
                    if((prefix>>>8)!=0xffd8ff && prefix!=0x89504e47){
                        android.graphics.BitmapFactory.Options opts=new android.graphics.BitmapFactory.Options();
                        opts.inJustDecodeBounds=true;
                        android.graphics.BitmapFactory.decodeFile(path,opts);
                        return opts.outWidth>0 && opts.outHeight>0;
                    }
                }
            }
        }
        return true;
    }
    private void list(String[] parts)throws Exception {
        String where="relative_path LIKE 'Shared/%' AND media_type IN (1,3) AND is_pending=0 AND is_trashed=0";
        String[] args=null;
        if(parts.length>1) {
            args=new String[parts.length-1];
            StringBuilder filter=new StringBuilder(" AND _data IN (");
            for(int j=1;j<parts.length;j++){
                args[j-1]=decode(parts[j]);
                if(j>1)filter.append(',');
                filter.append('?');
            }
            where+=filter.append(')').toString();
        }
        try(Cursor c=ctx.getContentResolver().query(FILES,COLS,where,args,null)){
            if(c==null)throw new IOException("query");
            while(c.moveToNext()){
                String path=c.getString(0);
                if(path==null || !path.startsWith(BASE))continue;
                long size=(c.getInt(3)>0 && c.getInt(4)>0)?c.getLong(1):-1;
                reply("R "+size+" "+c.getLong(2)+" "+encode(path.substring(BASE.length())));
            }
        }
        reply("END");
    }
    private static String mountId(String path)throws Exception {
        android.system.StructStat st=android.system.Os.stat(path);
        return st.st_dev+":"+st.st_ino;
    }
    private void serve()throws Exception {
        final String expected=mountId("/data/media/0/Shared");
        scanner.connect();
        if(!connected.await(10,TimeUnit.SECONDS))throw new IOException("connect");
        BufferedReader in=new BufferedReader(new InputStreamReader(System.in,StandardCharsets.US_ASCII));
        reply("READY "+android.os.Process.myPid());
        while(true) {
            deadline(120000);
            String line=in.readLine();
            if(line==null || line.equals("QUIT"))break;
            deadline(35000);
            String[] parts=line.split(" ");
            if(parts.length>101)throw new IOException("batch");
            if(!expected.equals(mountId("/data/media/0/Shared")) ||
               !expected.equals(mountId("/mnt/pass_through/0/emulated/0/Shared")) ||
               !new File(BASE).isDirectory()) throw new IOException("mount changed");
            if(parts[0].equals("PING"))reply("PONG");
            else if(parts[0].equals("LIST"))list(parts);
            else if(parts[0].equals("SCAN")){
                for(int i=1;i<parts.length;i++){
                    deadline(32000);
                    String path=decode(parts[i]);
                    try {
                        if(!safe(path)){reply("SKIP"); continue;}
                    } catch(IOException|SecurityException ex){reply("SKIP"); continue;}
                    scanner.scanFile(path,null);
                    Boolean success=done.poll(30,TimeUnit.SECONDS);
                    if(success==null){reply("TIMEOUT");System.exit(3);}
                    reply(success?"OK":"EMPTY");
                }
            } else throw new IOException("protocol");
        }
        scanner.disconnect();
    }
    public static void main(String[] args)throws Exception {
        deadline(30000);
        Thread guard=new Thread(()->{
            for(;;){
                SystemClock.sleep(1000);
                if(SystemClock.elapsedRealtime()>until)System.exit(4);
            }
        },"shared-watchdog");
        guard.setDaemon(true); guard.start();
        Looper.prepareMainLooper();
        Class<?> cls=Class.forName("android.app.ActivityThread");
        Object at=cls.getMethod("systemMain").invoke(null);
        Context system=(Context)cls.getMethod("getSystemContext").invoke(at);
        final Context ctx=system.createPackageContext("com.android.shell",0);
        // Hold an external MediaProvider reference for this standalone Android 13 process.
        Object am=Class.forName("android.app.ActivityManager").getMethod("getService").invoke(null);
        Class<?> iam=Class.forName("android.app.IActivityManager");
        Object holder=iam.getMethod("getContentProviderExternal",String.class,int.class,
                android.os.IBinder.class,String.class).invoke(am,"media",0,token,"shared.index");
        if(holder==null)throw new IOException("provider");
        Class<?> hc=holder.getClass();
        Object info=hc.getField("info").get(holder);
        java.lang.reflect.Method install=cls.getDeclaredMethod("installProvider",Context.class,hc,
                android.content.pm.ProviderInfo.class,boolean.class,boolean.class,boolean.class);
        install.setAccessible(true);
        install.invoke(at,ctx,holder,info,false,true,true);
        new Thread(()->{
            try{
                new SharedIndexer(ctx).serve();
                System.exit(0);
            }catch(Throwable e){
                e.printStackTrace();
                System.exit(2);
            }
        },"shared-requests").start();
        Looper.loop();
    }
}
