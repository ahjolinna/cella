# OneBack in cella

Sailfish OS keeps every screen edge for its own gestures, so an Android app has no swipe for Back. cella hides Android's status and navigation bars. Back comes from [OneBack](https://github.com/lorenz-graf/oneback) by Lorenz Graf (MIT licence): a small floating button drawn by an Android accessibility service. Tap it, or swipe from it, for Back. Long-press to move it. The OneBack app, in the Sailfish launcher, sets its size, opacity and style.

The service cannot read what other apps show (`canRetrieveWindowContent=false`) and has no permissions besides the accessibility binding. Some banking apps refuse to run while any accessibility service is on. Switch OneBack off for them in Android's accessibility settings.

`build.sh` builds the pinned release with the patches here:

- `tablet-landscape.patch`: OneBack hides itself in landscape. Tablets (smallest width 600dp and up) keep it there.

cella installs `/usr/share/cella/apps/oneback.apk` when the user is unlocked and OneBack is not installed yet. It turns the accessibility service on only for that first install, so switching it off later stays off.

OneBack's `sailfish/` folder (RPM, settings page, `/etc/appsupport.conf.d`) is for Jolla's Android App Support and is not used here.
