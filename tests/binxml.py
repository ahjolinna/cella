# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small binary AndroidManifest.xml for tests, in the layout tools/helpers/apk.py reads."""
import struct
import zipfile

# Attribute names that carry Android's resource ids, first in the string pool.
_RESOURCE_IDS = (("name", 0x01010003), ("versionCode", 0x0101021b), ("versionName", 0x0101021c))
_NONE = 0xffffffff


def manifest(elements):
    """elements: [(tag, {attribute: str or int})], the first one being <manifest>."""
    strings = [name for name, _ in _RESOURCE_IDS]

    def index(text):
        if text not in strings:
            strings.append(text)
        return strings.index(text)

    chunks = []
    for tag, attributes in elements:
        tag_index = index(tag)
        encoded = []
        for key, value in attributes.items():
            key_index = index(key)
            if isinstance(value, int):
                encoded.append(struct.pack("<IIIHBBI", _NONE, key_index, _NONE, 8, 0, 0x10, value))
            else:
                value_index = index(value)
                encoded.append(struct.pack("<IIIHBBI", _NONE, key_index, value_index, 8, 0, 0x03,
                                           value_index))
        body = struct.pack("<II", 1, _NONE)  # line number, comment
        body += struct.pack("<IIHHHHHH", _NONE, tag_index, 20, 20, len(encoded), 0, 0, 0)
        body += b"".join(encoded)
        chunks.append(struct.pack("<HHI", 0x0102, 16, 8 + len(body)) + body)

    pool = b""
    offsets = []
    for text in strings:
        offsets.append(len(pool))
        pool += struct.pack("<H", len(text)) + text.encode("utf-16-le") + b"\0\0"
    pool += b"\0" * (-len(pool) % 4)
    strings_start = 28 + 4 * len(strings)
    string_chunk = struct.pack("<HHIIIIII", 0x0001, 28, strings_start + len(pool), len(strings), 0, 0,
                               strings_start, 0)
    string_chunk += b"".join(struct.pack("<I", o) for o in offsets) + pool
    ids = [rid for _, rid in _RESOURCE_IDS]
    resource_map = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(ids)) + b"".join(
        struct.pack("<I", rid) for rid in ids)

    content = string_chunk + resource_map + b"".join(chunks)
    return struct.pack("<HHI", 0x0003, 8, 8 + len(content)) + content


def write_apk(path, elements, files=()):
    """An (unsigned) APK at path with that manifest and files [(name, bytes, compressed)]."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", manifest(elements))
        for name, data, compressed in files:
            z.writestr(zipfile.ZipInfo(name), data,
                       compress_type=zipfile.ZIP_DEFLATED if compressed else zipfile.ZIP_STORED)
