package com.morad.mobox;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.os.Bundle;
import android.widget.Toast;

/** Separate, non-exported recipient: normal launcher/deep links are never installer callbacks. */
public final class InstallResultActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        Intent event = getIntent();
        if (event != null && event.hasExtra(PackageInstaller.EXTRA_STATUS)) {
            int status = event.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent confirmation = event.getParcelableExtra(Intent.EXTRA_INTENT);
                if (state == null && confirmation != null) {
                    try { startActivity(confirmation); }
                    catch (RuntimeException e) { notice("Android could not open the confirmation screen."); }
                } else if (confirmation == null) {
                    notice("Android requested confirmation but supplied no screen. Nothing is confirmed.");
                }
            } else {
                notice(status == PackageInstaller.STATUS_SUCCESS
                        ? "Android confirmed the installation."
                        : "Android did not complete this installation (status " + status + ").");
            }
        }
        finish();
    }

    private void notice(String message) { Toast.makeText(this, message, Toast.LENGTH_LONG).show(); }
}
