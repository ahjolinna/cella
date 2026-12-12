// SPDX-License-Identifier: GPL-3.0-or-later
package cella.keyboard;

import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;

/**
 * The binder link to cella's host service "cellakeyboard"
 * (tools/services/keyboard_manager.py, which has the protocol). Calls to the host
 * are one-way; the host's calls come back through {@link #client} and run on the
 * main thread.
 */
final class HostLink implements IBinder.DeathRecipient {
    private static final String TAG = "CellaKeyboard";
    private static final String SERVICE = "cellakeyboard";
    private static final String HOST = "cella.keyboard.IHost";
    private static final String CLIENT = "cella.keyboard.IClient";

    private static final int ATTACH = IBinder.FIRST_CALL_TRANSACTION;
    private static final int FOCUS_IN = IBinder.FIRST_CALL_TRANSACTION + 1;
    private static final int UPDATE = IBinder.FIRST_CALL_TRANSACTION + 2;
    private static final int SHOW = IBinder.FIRST_CALL_TRANSACTION + 3;
    private static final int HIDE = IBinder.FIRST_CALL_TRANSACTION + 4;
    private static final int FOCUS_OUT = IBinder.FIRST_CALL_TRANSACTION + 5;

    private static final int COMMIT = IBinder.FIRST_CALL_TRANSACTION;
    private static final int PREEDIT = IBinder.FIRST_CALL_TRANSACTION + 1;
    private static final int KEY = IBinder.FIRST_CALL_TRANSACTION + 2;
    private static final int SET_SELECTION = IBinder.FIRST_CALL_TRANSACTION + 3;
    private static final int HIDE_REQUESTED = IBinder.FIRST_CALL_TRANSACTION + 4;
    private static final int AREA = IBinder.FIRST_CALL_TRANSACTION + 5;
    private static final int SELECTION = IBinder.FIRST_CALL_TRANSACTION + 6;

    /** What the Sailfish keyboard asks for. Called on the main thread. */
    interface Keyboard {
        void commit(String text, int replaceStart, int replaceLength, int cursorPos);
        void preedit(String text, int cursorPos, int replaceStart, int replaceLength);
        void key(int type, int qtKey, int qtModifiers, String text);
        void setSelection(int start, int length);
        void hideRequested();
        void area(int x, int y, int width, int height);
        /** The selected text, or null. */
        String selection();
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Keyboard keyboard;
    private final Binder client = new Binder() {
        @Override
        protected boolean onTransact(int code, Parcel data, Parcel reply, int flags)
                throws RemoteException {
            if (code < COMMIT || code > SELECTION) {
                return super.onTransact(code, data, reply, flags);
            }
            data.enforceInterface(CLIENT);
            if (code == SELECTION) {
                // The host waits for this one: read the selection on the main thread.
                String[] text = new String[1];
                Object done = new Object();
                synchronized (done) {
                    main.post(() -> {
                        synchronized (done) {
                            text[0] = keyboard.selection();
                            done.notify();
                        }
                    });
                    try {
                        done.wait(1000);
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                    }
                }
                reply.writeNoException();
                reply.writeString(text[0]);
                return true;
            }
            Runnable call = read(code, data);
            if (call != null) {
                main.post(call);
            }
            return true;
        }
    };

    private IBinder host;

    HostLink(Keyboard keyboard) {
        this.keyboard = keyboard;
    }

    private Runnable read(int code, Parcel data) {
        switch (code) {
            case COMMIT: {
                String text = data.readString();
                int start = data.readInt(), length = data.readInt(), cursor = data.readInt();
                return () -> keyboard.commit(text == null ? "" : text, start, length, cursor);
            }
            case PREEDIT: {
                String text = data.readString();
                int cursor = data.readInt(), start = data.readInt(), length = data.readInt();
                return () -> keyboard.preedit(text == null ? "" : text, cursor, start, length);
            }
            case KEY: {
                int type = data.readInt(), key = data.readInt(), modifiers = data.readInt();
                String text = data.readString();
                return () -> keyboard.key(type, key, modifiers, text == null ? "" : text);
            }
            case SET_SELECTION: {
                int start = data.readInt(), length = data.readInt();
                return () -> keyboard.setSelection(start, length);
            }
            case HIDE_REQUESTED:
                return keyboard::hideRequested;
            case AREA: {
                int x = data.readInt(), y = data.readInt(), w = data.readInt(), h = data.readInt();
                return () -> keyboard.area(x, y, w, h);
            }
            default:
                return null;
        }
    }

    /** The host's binder, connecting (and introducing our client) when needed. */
    private IBinder host() {
        if (host != null && host.isBinderAlive()) {
            return host;
        }
        host = null;
        try {
            // A hidden API, but on the "unsupported" list: apps may call it.
            IBinder found = (IBinder) Class.forName("android.os.ServiceManager")
                    .getMethod("checkService", String.class).invoke(null, SERVICE);
            if (found == null) {
                return null;
            }
            found.linkToDeath(this, 0);
            Parcel data = Parcel.obtain();
            try {
                data.writeInterfaceToken(HOST);
                data.writeStrongBinder(client);
                found.transact(ATTACH, data, null, IBinder.FLAG_ONEWAY);
            } finally {
                data.recycle();
            }
            host = found;
        } catch (ReflectiveOperationException | RemoteException | RuntimeException e) {
            Log.w(TAG, "No cella keyboard service: " + e);
        }
        return host;
    }

    @Override
    public void binderDied() {
        // The session ended. The next text field finds the next session's service.
        main.post(() -> host = null);
    }

    private interface Args {
        void write(Parcel data);
    }

    private void send(int code, Args args) {
        IBinder to = host();
        if (to == null) {
            return;
        }
        Parcel data = Parcel.obtain();
        try {
            data.writeInterfaceToken(HOST);
            if (args != null) {
                args.write(data);
            }
            to.transact(code, data, null, IBinder.FLAG_ONEWAY);
        } catch (RemoteException e) {
            host = null;
        } finally {
            data.recycle();
        }
    }

    boolean available() {
        return host() != null;
    }

    void focusIn(int hints, int enterKeyType, String text, int cursor, int anchor, int rotation) {
        send(FOCUS_IN, data -> {
            data.writeInt(hints);
            data.writeInt(enterKeyType);
            data.writeString(text);
            data.writeInt(cursor);
            data.writeInt(anchor);
            data.writeInt(rotation);
        });
    }

    void update(String text, int cursor, int anchor, int rotation) {
        send(UPDATE, data -> {
            data.writeString(text);
            data.writeInt(cursor);
            data.writeInt(anchor);
            data.writeInt(rotation);
        });
    }

    void show() {
        send(SHOW, null);
    }

    void hide() {
        send(HIDE, null);
    }

    void focusOut() {
        send(FOCUS_OUT, null);
    }
}
