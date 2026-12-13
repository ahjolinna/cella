# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check an APK's signature and read its manifest, in plain Python.

cella puts a downloaded APK on Android's system partition (store_manager). Android does not
verify the signature of an APK there when it scans it: it only reads the certificate. So cella
verifies it before: APK Signature Scheme v2 or v3 (the APK's whole content), RSA keys (PKCS#1
v1.5 or PSS). The Sailfish OS host has neither openssl's command nor Python's cryptography
module, hence the arithmetic here.
"""
import hashlib
import struct
import zipfile

V2_BLOCK_ID = 0x7109871a
V3_BLOCK_ID = 0xf05368c0
_MAGIC = b"APK Sig Block 42"
_CHUNK = 1024 * 1024

# Signature algorithm ids (non-verity ones): (hash, padding).
_ALGORITHMS = {
    0x0101: ("sha256", "pss"),
    0x0102: ("sha512", "pss"),
    0x0103: ("sha256", "pkcs1"),
    0x0104: ("sha512", "pkcs1"),
}
# Strongest first.
_PREFERENCE = (0x0102, 0x0104, 0x0101, 0x0103)
_DIGEST_INFO = {
    "sha256": bytes.fromhex("3031300d060960864801650304020105000420"),
    "sha512": bytes.fromhex("3051300d060960864801650304020305000440"),
}
_RSA_OID = bytes.fromhex("2a864886f70d010101")


class ApkError(Exception):
    pass


def _u32(data, pos):
    if pos + 4 > len(data):
        raise ApkError("truncated signing block")
    return struct.unpack_from("<I", data, pos)[0], pos + 4


def _prefixed(data, pos):
    """A uint32-length-prefixed field: (bytes, next position)."""
    size, pos = _u32(data, pos)
    if pos + size > len(data):
        raise ApkError("truncated signing block")
    return data[pos:pos + size], pos + size


def _sequence(data):
    """The length-prefixed items of a length-prefixed sequence's content."""
    items, pos = [], 0
    while pos < len(data):
        item, pos = _prefixed(data, pos)
        items.append(item)
    return items


def _zip_layout(f, size):
    """(central directory offset, its size, EOCD offset, EOCD bytes)."""
    tail = min(size, 22 + 65535)
    f.seek(size - tail)
    data = f.read(tail)
    for i in range(len(data) - 22, -1, -1):
        if data[i:i + 4] == b"PK\x05\x06":
            comment = struct.unpack_from("<H", data, i + 20)[0]
            if i + 22 + comment == len(data):
                cd_size, cd_offset = struct.unpack_from("<II", data, i + 12)
                eocd = data[i:]
                eocd_offset = size - tail + i
                if cd_offset + cd_size != eocd_offset:
                    raise ApkError("the central directory is not right before its end record")
                return cd_offset, cd_size, eocd_offset, eocd
    raise ApkError("not a zip file")


def _signing_block(f, cd_offset):
    """(block offset, {id: value}) of the APK Signing Block before the central directory."""
    if cd_offset < 32:
        raise ApkError("no APK signing block")
    f.seek(cd_offset - 24)
    footer = f.read(24)
    if footer[8:] != _MAGIC:
        raise ApkError("no APK signing block")
    block_size = struct.unpack_from("<Q", footer, 0)[0]
    offset = cd_offset - block_size - 8
    if block_size < 24 or offset < 0:
        raise ApkError("bad APK signing block size")
    f.seek(offset)
    block = f.read(block_size + 8)
    if struct.unpack_from("<Q", block, 0)[0] != block_size:
        raise ApkError("APK signing block sizes differ")
    pairs, pos, end = {}, 8, len(block) - 24
    while pos < end:
        if pos + 12 > end:
            raise ApkError("truncated signing block entry")
        length = struct.unpack_from("<Q", block, pos)[0]
        if length < 4 or pos + 8 + length > end:
            raise ApkError("bad signing block entry size")
        block_id = struct.unpack_from("<I", block, pos + 8)[0]
        pairs[block_id] = block[pos + 12:pos + 8 + length]
        pos += 8 + length
    return offset, pairs


def _content_digest(f, hash_name, block_offset, cd_offset, cd_size, eocd):
    """The v2/v3 digest of the APK's three sections, in 1 MiB chunks."""
    # The end record's central directory offset counts as the signing block's offset.
    eocd = eocd[:16] + struct.pack("<I", block_offset) + eocd[20:]
    chunks = []

    def add(data):
        chunks.append(hashlib.new(hash_name, b"\xa5" + struct.pack("<I", len(data)) + data).digest())

    for start, length in ((0, block_offset), (cd_offset, cd_size)):
        f.seek(start)
        while length > 0:
            data = f.read(min(_CHUNK, length))
            if not data:
                raise ApkError("truncated APK")
            add(data)
            length -= len(data)
    for i in range(0, len(eocd), _CHUNK):
        add(eocd[i:i + _CHUNK])
    return hashlib.new(hash_name, b"\x5a" + struct.pack("<I", len(chunks)) + b"".join(chunks)).digest()


def _der(data, pos, tag):
    """The content of the DER element with tag at pos: (content, next position)."""
    if pos + 2 > len(data) or data[pos] != tag:
        raise ApkError("unexpected key encoding")
    length, pos = data[pos + 1], pos + 2
    if length & 0x80:
        count = length & 0x7f
        if count == 0 or count > 4 or pos + count > len(data):
            raise ApkError("unexpected key encoding")
        length = int.from_bytes(data[pos:pos + count], "big")
        pos += count
    if pos + length > len(data):
        raise ApkError("unexpected key encoding")
    return data[pos:pos + length], pos + length


def rsa_public_key(spki):
    """(modulus, exponent) of a DER SubjectPublicKeyInfo holding an RSA key."""
    body, _ = _der(spki, 0, 0x30)
    algorithm, pos = _der(body, 0, 0x30)
    oid, _ = _der(algorithm, 0, 0x06)
    if oid != _RSA_OID:
        raise ApkError("not an RSA key")
    bits, _ = _der(body, pos, 0x03)
    if not bits or bits[0] != 0:
        raise ApkError("unexpected key encoding")
    key, _ = _der(bits[1:], 0, 0x30)
    modulus, pos = _der(key, 0, 0x02)
    exponent, _ = _der(key, pos, 0x02)
    return int.from_bytes(modulus, "big"), int.from_bytes(exponent, "big")


def _mgf1(seed, length, hash_name):
    out, counter = b"", 0
    while len(out) < length:
        out += hashlib.new(hash_name, seed + struct.pack(">I", counter)).digest()
        counter += 1
    return out[:length]


def rsa_verify(spki, algorithm, signature, message):
    """True when signature is message's signature by the RSA key spki, with algorithm's padding."""
    hash_name, padding = _ALGORITHMS[algorithm]
    modulus, exponent = rsa_public_key(spki)
    size = (modulus.bit_length() + 7) // 8
    if len(signature) != size or modulus.bit_length() < 2048:
        return False
    value = int.from_bytes(signature, "big")
    if value >= modulus:
        return False
    digest = hashlib.new(hash_name, message).digest()
    if padding == "pkcs1":
        encoded = pow(value, exponent, modulus).to_bytes(size, "big")
        info = _DIGEST_INFO[hash_name] + digest
        expected = b"\x00\x01" + b"\xff" * (size - len(info) - 3) + b"\x00" + info
        return encoded == expected
    # EMSA-PSS with MGF1 of the same hash and a salt as long as the digest (RFC 8017 9.1.2).
    em_bits = modulus.bit_length() - 1
    em_len = (em_bits + 7) // 8
    whole = pow(value, exponent, modulus).to_bytes(size, "big")
    if any(whole[:size - em_len]):
        return False
    encoded = whole[size - em_len:]
    hash_len = len(digest)
    if em_len < 2 * hash_len + 2 or encoded[-1] != 0xbc:
        return False
    masked, h = encoded[:em_len - hash_len - 1], encoded[em_len - hash_len - 1:-1]
    unused = 8 * em_len - em_bits
    if unused and masked[0] >> (8 - unused):
        return False
    db = bytes(a ^ b for a, b in zip(masked, _mgf1(h, len(masked), hash_name)))
    db = bytes([db[0] & (0xff >> unused)]) + db[1:]
    pad_len = em_len - 2 * hash_len - 2
    if db[:pad_len] != b"\x00" * pad_len or db[pad_len] != 1:
        return False
    salt = db[pad_len + 1:]
    return hashlib.new(hash_name, b"\x00" * 8 + digest + salt).digest() == h


def _verify_signer(signer, v3):
    """The signer's certificate (DER) once its signature and digests check out; ApkError if not."""
    signed_data, pos = _prefixed(signer, 0)
    if v3:
        pos += 8  # minSdk, maxSdk
    signatures, pos = _prefixed(signer, pos)
    public_key, _ = _prefixed(signer, pos)
    found = {}
    for item in _sequence(signatures):
        algorithm, at = _u32(item, 0)
        signature, _ = _prefixed(item, at)
        found[algorithm] = signature
    algorithm = next((a for a in _PREFERENCE if a in found), None)
    if algorithm is None:
        raise ApkError("no supported signature algorithm ({})".format(
            ", ".join(hex(a) for a in sorted(found)) or "none"))
    if not rsa_verify(public_key, algorithm, found[algorithm], signed_data):
        raise ApkError("the signature does not verify")
    digests_field, at = _prefixed(signed_data, 0)
    certificates, _ = _prefixed(signed_data, at)
    digests = {}
    for item in _sequence(digests_field):
        digest_algorithm, p = _u32(item, 0)
        digests[digest_algorithm], _ = _prefixed(item, p)
    if sorted(digests) != sorted(found):
        raise ApkError("signed digests and signatures differ")
    certs = _sequence(certificates)
    if not certs:
        raise ApkError("no certificate")
    if not _cert_has_key(certs[0], public_key):
        raise ApkError("the certificate's key is not the signing key")
    return certs[0], algorithm, digests[algorithm]


def _der_element(data, pos):
    """(tag, whole element bytes, next position) of the DER element at pos."""
    if pos + 2 > len(data):
        raise ApkError("unexpected certificate encoding")
    tag, start = data[pos], pos
    content, end = _der(data, pos, tag)
    return tag, data[start:end], end


def certificate_public_key(cert):
    """The DER SubjectPublicKeyInfo of an X.509 certificate."""
    body, _ = _der(cert, 0, 0x30)
    tbs, _ = _der(body, 0, 0x30)
    pos = 0
    tag, _, after = _der_element(tbs, pos)
    if tag == 0xa0:  # [0] version
        pos = after
    # serialNumber, signature, issuer, validity, subject, then subjectPublicKeyInfo.
    for _ in range(5):
        _, _, pos = _der_element(tbs, pos)
    tag, element, _ = _der_element(tbs, pos)
    if tag != 0x30:
        raise ApkError("unexpected certificate encoding")
    return element


def _cert_has_key(cert, public_key):
    return certificate_public_key(cert) == public_key


def verified_certificates(path):
    """The DER certificates of the APK's signers (v3 if present, else v2), all verified.

    Raises ApkError when the APK has no v2/v3 signature, or any check fails.
    """
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        cd_offset, cd_size, _, eocd = _zip_layout(f, size)
        block_offset, pairs = _signing_block(f, cd_offset)
        v3 = V3_BLOCK_ID in pairs
        value = pairs.get(V3_BLOCK_ID if v3 else V2_BLOCK_ID)
        if value is None:
            raise ApkError("no APK Signature Scheme v2 or v3 signature")
        signers, _ = _prefixed(value, 0)
        result = []
        for signer in _sequence(signers):
            cert, algorithm, expected = _verify_signer(signer, v3)
            hash_name = _ALGORITHMS[algorithm][0]
            if _content_digest(f, hash_name, block_offset, cd_offset, cd_size, eocd) != expected:
                raise ApkError("the APK's content does not match its signature")
            result.append(cert)
        if not result:
            raise ApkError("no signer")
        return result


def certificate_sha256(cert):
    return hashlib.sha256(cert).hexdigest()


# Binary XML (AndroidManifest.xml).
_RES_XML_TYPE = 0x0003
_RES_STRING_POOL_TYPE = 0x0001
_RES_XML_RESOURCE_MAP_TYPE = 0x0180
_RES_XML_START_ELEMENT_TYPE = 0x0102
_ATTR_VERSION_CODE = 0x0101021b
_ATTR_VERSION_NAME = 0x0101021c
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11


def _string_pool(data, start):
    count, _, flags, strings_start = struct.unpack_from("<IIII", data, start + 8)
    utf8 = bool(flags & 0x100)
    base = start + strings_start
    strings = []
    for i in range(count):
        pos = base + struct.unpack_from("<I", data, start + 28 + 4 * i)[0]
        if utf8:
            for _ in range(2):  # UTF-16 length, then UTF-8 length; the second one counts
                length = data[pos]
                pos += 1
                if length & 0x80:
                    length = ((length & 0x7f) << 8) | data[pos]
                    pos += 1
            strings.append(data[pos:pos + length].decode("utf-8", "replace"))
        else:
            length = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            if length & 0x8000:
                length = ((length & 0x7fff) << 16) | struct.unpack_from("<H", data, pos)[0]
                pos += 2
            strings.append(data[pos:pos + 2 * length].decode("utf-16-le", "replace"))
    return strings


def parse_manifest(data):
    """package, versionCode and versionName of a binary AndroidManifest.xml."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != _RES_XML_TYPE:
        raise ApkError("not a binary XML manifest")
    strings, resource_ids, pos = [], [], struct.unpack_from("<H", data, 2)[0]
    while pos + 8 <= len(data):
        chunk_type, header_size, size = struct.unpack_from("<HHI", data, pos)
        if size < 8:
            break
        if chunk_type == _RES_STRING_POOL_TYPE:
            strings = _string_pool(data, pos)
        elif chunk_type == _RES_XML_RESOURCE_MAP_TYPE:
            resource_ids = list(struct.unpack_from("<{}I".format((size - header_size) // 4),
                                                   data, pos + header_size))
        elif chunk_type == _RES_XML_START_ELEMENT_TYPE:
            ext = pos + header_size
            name = struct.unpack_from("<I", data, ext + 4)[0]
            attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, ext + 8)
            if strings[name] != "manifest":
                raise ApkError("the manifest's first element is not <manifest>")
            info = {}
            for i in range(attr_count):
                at = ext + attr_start + i * attr_size
                attr_name, raw, _, _, value_type, value = struct.unpack_from("<IIHBBI", data, at + 4)
                key = strings[attr_name] if attr_name < len(strings) else ""
                res = resource_ids[attr_name] if attr_name < len(resource_ids) else 0
                text = strings[raw] if raw != 0xffffffff else (
                    strings[value] if value_type == _TYPE_STRING else None)
                if key == "package" and res == 0:
                    info["package"] = text
                elif res == _ATTR_VERSION_CODE or key == "versionCode":
                    if value_type in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                        info["versionCode"] = value
                    elif text is not None and text.isdigit():
                        info["versionCode"] = int(text)
                elif res == _ATTR_VERSION_NAME or key == "versionName":
                    info["versionName"] = text
            if not info.get("package"):
                raise ApkError("the manifest names no package")
            return info
        pos += size
    raise ApkError("no <manifest> element")


_ATTR_NAME = 0x01010003
_PERMISSION_ELEMENTS = ("uses-permission", "uses-permission-sdk-23")


def parse_requested_permissions(data):
    """The permission names a binary AndroidManifest.xml requests, in manifest order."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != _RES_XML_TYPE:
        raise ApkError("not a binary XML manifest")
    strings, resource_ids, found = [], [], []
    pos = struct.unpack_from("<H", data, 2)[0]
    while pos + 8 <= len(data):
        chunk_type, header_size, size = struct.unpack_from("<HHI", data, pos)
        if size < 8:
            break
        if chunk_type == _RES_STRING_POOL_TYPE:
            strings = _string_pool(data, pos)
        elif chunk_type == _RES_XML_RESOURCE_MAP_TYPE:
            resource_ids = list(struct.unpack_from("<{}I".format((size - header_size) // 4),
                                                   data, pos + header_size))
        elif chunk_type == _RES_XML_START_ELEMENT_TYPE:
            ext = pos + header_size
            name = struct.unpack_from("<I", data, ext + 4)[0]
            if name < len(strings) and strings[name] in _PERMISSION_ELEMENTS:
                attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, ext + 8)
                for i in range(attr_count):
                    at = ext + attr_start + i * attr_size
                    attr_name, raw, _, _, value_type, value = struct.unpack_from("<IIHBBI", data, at + 4)
                    res = resource_ids[attr_name] if attr_name < len(resource_ids) else 0
                    if res != _ATTR_NAME:
                        continue
                    text = strings[raw] if raw != 0xffffffff and raw < len(strings) else (
                        strings[value] if value_type == _TYPE_STRING and value < len(strings) else None)
                    if text and text not in found:
                        found.append(text)
        pos += size
    return found


def _manifest_data(path):
    try:
        with zipfile.ZipFile(path) as z:
            return z.read("AndroidManifest.xml")
    except (OSError, KeyError, zipfile.BadZipFile) as err:
        raise ApkError("cannot read the manifest: {}".format(err))


def manifest(path):
    return parse_manifest(_manifest_data(path))


def requested_permissions(path):
    return parse_requested_permissions(_manifest_data(path))
