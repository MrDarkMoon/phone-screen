import android.content.Context;
import android.graphics.Bitmap;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.util.List;

/** Prints what's playing on the phone, one "name TAB value" a line, with its picture: for the
 *  pull-down (panels.py). Run through adb like AppList. */
public class Status {
    static void put(String k, Object v) {
        System.out.println(k + "\t" + String.valueOf(v).replace('\n', ' ').replace('\t', ' '));
    }

    public static void main(String[] args) throws Exception {
        Looper.prepareMainLooper();
        Class<?> at = Class.forName("android.app.ActivityThread");
        try {       // sets up the media service's client, as Android does for every app
            at.getMethod("initializeMainlineModules").invoke(null);
        } catch (ReflectiveOperationException e) {
            put("note", e);
        }
        Object thread = at.getMethod("systemMain").invoke(null);
        Context c = (Context) at.getMethod("getSystemContext").invoke(thread);
        try {
            MediaSessionManager m = (MediaSessionManager) c.getSystemService(Context.MEDIA_SESSION_SERVICE);
            List<MediaController> all = m.getActiveSessions(null);
            MediaController best = null;
            for (MediaController x : all) {
                if (x.getMetadata() == null || x.getMetadata().getDescription().getTitle() == null) continue;
                PlaybackState s = x.getPlaybackState();
                boolean on = s != null && s.isActive();
                if (best == null || on && !(best.getPlaybackState() != null && best.getPlaybackState().isActive())) best = x;
            }
            if (best != null) {
                MediaMetadata d = best.getMetadata();
                PlaybackState s = best.getPlaybackState();
                put("package", best.getPackageName());
                put("title", d.getDescription().getTitle());
                CharSequence artist = d.getText(MediaMetadata.METADATA_KEY_ARTIST);
                put("artist", artist != null ? artist : d.getDescription().getSubtitle() == null ? "" : d.getDescription().getSubtitle());
                put("duration", d.getLong(MediaMetadata.METADATA_KEY_DURATION));
                if (s != null) {
                    boolean on = s.isActive();
                    put("playing", on);
                    put("actions", s.getActions());
                    put("position", s.getPosition() + (on ? (long) ((SystemClock.elapsedRealtime() - s.getLastPositionUpdateTime()) * s.getPlaybackSpeed()) : 0));
                }
                Bitmap b = d.getBitmap(MediaMetadata.METADATA_KEY_ART);
                if (b == null) b = d.getBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART);
                if (b == null) b = d.getBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON);
                if (b != null) {
                    float k = Math.min(1f, 640f / Math.max(b.getWidth(), b.getHeight()));
                    b = Bitmap.createScaledBitmap(b.copy(Bitmap.Config.ARGB_8888, false), Math.max(1, (int) (b.getWidth() * k)), Math.max(1, (int) (b.getHeight() * k)), true);
                    ByteArrayOutputStream o = new ByteArrayOutputStream();
                    b.compress(Bitmap.CompressFormat.JPEG, 85, o);
                    put("art", Base64.encodeToString(o.toByteArray(), Base64.NO_WRAP));
                }
            }
        } catch (Throwable t) {
            put("error", t);
        }
        put("done", 1);
        System.exit(0);
    }
}
