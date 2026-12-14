# SPDX-License-Identifier: GPL-3.0-or-later
"""Android's sound through a bridge that runs as the session's user, as Jolla's Android support does.

Sailfish OS's PulseAudio admits clients of its own user, or with its cookie. Android's audio HAL
runs inside the container as another user, so PulseAudio refused it and Android had no sound. The
session listens on a socket the container mounts as Android's PulseAudio socket
($XDG_RUNTIME_DIR/cella/pulse, see helpers/lxc.py). It takes connections only from Android's audio
services (group AID_AUDIO, as the kernel reports it: no host group needed, unlike PulseAudio's
auth-group), opens a connection to PulseAudio as itself for each, and passes the traffic through,
changing only the opening handshake (tools.cella.PulseHandshake). PulseAudio and Sailfish's audio
policy then see the session's own process, which sfos/pulse/xpolicy-cella.conf places in the player
group.
"""
import contextlib
import logging
import os
import pwd
import socket
import struct
import threading

import tools.cella

_UCRED = struct.Struct("3i")
_BUFFER = 65536

_server = None
_path = None
_connections = set()
_stopped = False  # with _lock: stop() ran, so a connection accepted just before it ends at once
_lock = threading.Lock()


def start(args, session):
    global _server, _path, _stopped
    path = tools.cella.pulse_bridge_socket(session["xdg_runtime_dir"])
    pulse = os.path.join(session["pulse_runtime_path"], "native")
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(path)
        # Android's audio services connect as another user; _accept checks each one's group.
        os.chmod(path, 0o666)
        server.listen(8)
    except OSError as err:
        logging.warning("Could not open the PulseAudio bridge for Android: %s", err)
        return
    with _lock:
        _stopped = False
    _server, _path = server, path
    identity = tools.cella.pulse_bridge_identity(os.getpid(), pwd.getpwuid(os.getuid()).pw_name)
    threading.Thread(target=_accept, args=(server, pulse, identity), name="pulse-bridge",
                     daemon=True).start()
    session["pulse_bridge"] = "true"


def stop(args):
    global _server, _path, _stopped
    if _server is None:
        return
    with contextlib.suppress(OSError):
        _server.shutdown(socket.SHUT_RDWR)
    _server.close()
    with contextlib.suppress(OSError):
        os.unlink(_path)
    _server = _path = None
    with _lock:
        _stopped = True
        connections = list(_connections)
    for sock in connections:
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)


def _accept(server, pulse, identity):
    while True:
        try:
            client, _ = server.accept()
        except OSError:
            return  # stop() closed it
        try:
            pid, uid, gid = _UCRED.unpack(client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                            _UCRED.size))
        except OSError:
            client.close()
            continue
        if gid != tools.cella.ANDROID_AUDIO_GID:
            logging.warning("PulseAudio bridge: refused process %d (uid %d, gid %d)", pid, uid, gid)
            client.close()
            continue
        threading.Thread(target=_bridge, args=(client, pulse, identity, pid),
                         name="pulse-bridge-%d" % pid, daemon=True).start()


def _bridge(client, pulse, identity, peer):
    upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    with _lock:
        stopped = _stopped
        _connections.update((client, upstream))
    try:
        if stopped:
            return  # accepted while stop() ran: the finally below closes both
        upstream.connect(pulse)
        downstream = threading.Thread(target=_pump, args=(upstream, client), daemon=True)
        downstream.start()
        handshake = tools.cella.PulseHandshake(identity)
        buf = b""
        while not handshake.done:
            data = client.recv(_BUFFER)
            if not data:
                break
            buf += data
            while not handshake.done:
                packet, buf = tools.cella.pulse_next_packet(buf)
                if packet is None:
                    break
                send_with_credentials(upstream, handshake.rewrite(packet))
        if handshake.done:
            if buf:
                upstream.sendall(buf)
            _pump(client, upstream)
        else:
            # Android left during the handshake: end PulseAudio's side too, or the other pump
            # waits for PulseAudio's authentication timeout.
            upstream.shutdown(socket.SHUT_RDWR)
        downstream.join()
    except (OSError, ValueError) as err:
        logging.warning("PulseAudio bridge for process %d: %s", peer, err)
    finally:
        for sock in (client, upstream):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            sock.close()
        with _lock:
            _connections.difference_update((client, upstream))


def send_with_credentials(sock, data):
    """Send data with the bridge's credentials attached, as libpulse sends its handshake.

    PulseAudio admits a client of its own user by the credentials that come with its AUTH packet.
    Without them attached the kernel adds the sender's only while the connection is waiting to be
    accepted, or once PulseAudio has turned on SO_PASSCRED for it, which it does after accepting
    and setting the connection up: an AUTH sent in between arrived without credentials, and
    PulseAudio refused it ("invalid authentication data"). ATV's audio HAL connects only once, so
    Android then had no sound until its next start (seen once in six starts)."""
    credentials = _UCRED.pack(os.getpid(), os.getuid(), os.getgid())
    sent = sock.sendmsg([data], [(socket.SOL_SOCKET, socket.SCM_CREDENTIALS, credentials)])
    if sent < len(data):
        sock.sendall(data[sent:])


def _pump(source, sink):
    """Pass bytes from source to sink until either side ends, then end both."""
    try:
        while True:
            data = source.recv(_BUFFER)
            if not data:
                break
            sink.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (source, sink):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
