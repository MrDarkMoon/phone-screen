import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.os.Looper;
import java.io.ByteArrayOutputStream;
import java.io.DataOutputStream;
import java.io.FileOutputStream;

/** Writes every app on the phone's app list to a file: package, name and icon. Run by applist.py
 *  through adb (app_process), like scrcpy's server; nothing is installed or shown. */
public class AppList {
    public static void main(String[] args) throws Exception {
        Looper.prepareMainLooper();
        Class<?> at = Class.forName("android.app.ActivityThread");
        Object thread = at.getMethod("systemMain").invoke(null);
        Context c = (Context) at.getMethod("getSystemContext").invoke(thread);
        PackageManager pm = c.getPackageManager();
        int size = Integer.parseInt(args[1]);
        Intent main = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        try (DataOutputStream out = new DataOutputStream(new FileOutputStream(args[0]))) {
            for (ResolveInfo r : pm.queryIntentActivities(main, 0)) {
                byte[] png = new byte[0];
                String label = r.activityInfo.packageName;
                try {
                    label = String.valueOf(r.loadLabel(pm));
                    Drawable d = r.loadIcon(pm);
                    Bitmap b = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
                    d.setBounds(0, 0, size, size);
                    d.draw(new Canvas(b));
                    ByteArrayOutputStream o = new ByteArrayOutputStream();
                    b.compress(Bitmap.CompressFormat.PNG, 100, o);
                    png = o.toByteArray();
                } catch (Throwable t) {
                    System.err.println(r.activityInfo.packageName + ": " + t);
                }
                out.writeUTF(r.activityInfo.packageName);
                out.writeUTF(label);
                out.writeInt(png.length);
                out.write(png);
            }
        }
        System.out.println("done");
        System.exit(0);
    }
}
