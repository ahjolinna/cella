# Test files: the host's Qualcomm Codec2 service inside Android (2026-12-13)

Copies of what the live test on the tablet has in `/var/lib/waydroid/overlay/vendor/etc/`, kept here
because that test isn't in cella's code yet. See `sfos/HANDOVER.md` §7 ("Hardware video") and §5.

- `etc/init/cella-host-codec2.rc`: runs `/vendor_extra/bin/hw/vendor.qti.media.c2@1.0-service` like the
  host's own rc does.
- `etc/vintf/manifest/cella-host-codec2.xml`: declares `android.hardware.media.c2@1.0::IComponentStore/default`.
- `etc/media_codecs_ffmpeg_c2.xml`: shadows the guest's own list. It includes the host's
  `media_codecs_c2.xml` and has the guest's FFmpeg decoders, without AV1, with the ones the hardware
  also decodes at rank 512.

Not here: `etc/seccomp_policy/codec2.vendor.{base,ext}.policy`. On the tablet those are copies of the
host's own files (copied there with `cp`, because a symlink fails), and they are vendor files, so they
stay out of the repo. Likewise, never copy the host's `media_codecs_c2.xml`: it is Qualcomm's.

To put the test back on a tablet: copy these into `/var/lib/waydroid/overlay/vendor/etc/` (mode 644),
`cp /vendor/etc/seccomp_policy/codec2.vendor.*.policy` into its `seccomp_policy/`, then restart Android.
To undo, delete the five files and restart Android.

Throwaway: once cella generates these itself (HANDOVER §7 step 3), delete this folder.
