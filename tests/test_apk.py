# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/helpers/apk.py: RSA checks with generated keys, and a whole signed APK when one is given.

CELLA_TEST_APK=<path> CELLA_TEST_APK_SHA256=<cert digest> also checks a real APK and tampered
copies of it (the host's cryptography module makes the keys; the tests skip without it).
"""
import hashlib
import importlib.util
import os
import pathlib
import shutil
import tempfile
import unittest

_PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "helpers" / "apk.py"
_spec = importlib.util.spec_from_file_location("cella_apk", _PATH)
apk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(apk)

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
except ImportError:
    rsa = None


@unittest.skipIf(rsa is None, "no cryptography module")
class RsaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.spki = cls.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    def test_pkcs1(self):
        for algorithm, digest in ((0x0103, hashes.SHA256()), (0x0104, hashes.SHA512())):
            sig = self.key.sign(b"signed data", padding.PKCS1v15(), digest)
            self.assertTrue(apk.rsa_verify(self.spki, algorithm, sig, b"signed data"))
            self.assertFalse(apk.rsa_verify(self.spki, algorithm, sig, b"signed datA"))

    def test_pss(self):
        for algorithm, digest in ((0x0101, hashes.SHA256()), (0x0102, hashes.SHA512())):
            pss = padding.PSS(mgf=padding.MGF1(digest), salt_length=digest.digest_size)
            sig = self.key.sign(b"signed data", pss, digest)
            self.assertTrue(apk.rsa_verify(self.spki, algorithm, sig, b"signed data"))
            bad = bytes([sig[0] ^ 1]) + sig[1:]
            self.assertFalse(apk.rsa_verify(self.spki, algorithm, bad, b"signed data"))
            self.assertFalse(apk.rsa_verify(self.spki, algorithm, sig, b"other data"))

    def test_wrong_padding_is_rejected(self):
        sig = self.key.sign(b"x", padding.PKCS1v15(), hashes.SHA256())
        self.assertFalse(apk.rsa_verify(self.spki, 0x0101, sig, b"x"))

    def test_small_and_non_rsa_keys(self):
        small = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        spki = small.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        sig = small.sign(b"x", padding.PKCS1v15(), hashes.SHA256())
        self.assertFalse(apk.rsa_verify(spki, 0x0103, sig, b"x"))
        ec_spki = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaises(apk.ApkError):
            apk.rsa_public_key(ec_spki)


class ZipTest(unittest.TestCase):
    def test_unsigned_zip_is_rejected(self):
        import zipfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.apk")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("AndroidManifest.xml", b"x")
            with self.assertRaises(apk.ApkError):
                apk.verified_certificates(path)
            with self.assertRaises(apk.ApkError):
                apk.manifest(path)

    def test_not_a_zip(self):
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"no zip here" * 10)
            f.flush()
            with self.assertRaises(apk.ApkError):
                apk.verified_certificates(f.name)


@unittest.skipUnless(os.environ.get("CELLA_TEST_APK"), "CELLA_TEST_APK not set")
class RealApkTest(unittest.TestCase):
    def setUp(self):
        self.path = os.environ["CELLA_TEST_APK"]
        self.digest = os.environ.get("CELLA_TEST_APK_SHA256", "")

    def test_verifies(self):
        certs = apk.verified_certificates(self.path)
        if self.digest:
            self.assertEqual([apk.certificate_sha256(c) for c in certs], [self.digest])
        self.assertTrue(apk.manifest(self.path)["package"])

    def test_tampered_copies_fail(self):
        size = os.path.getsize(self.path)
        with open(self.path, "rb") as f:
            cd_offset = apk._zip_layout(f, size)[0]
        for offset in (0, size // 3, cd_offset + 10):
            with tempfile.TemporaryDirectory() as d:
                bad = os.path.join(d, "bad.apk")
                shutil.copyfile(self.path, bad)
                with open(bad, "r+b") as f:
                    f.seek(offset)
                    byte = f.read(1)
                    f.seek(offset)
                    f.write(bytes([byte[0] ^ 1]))
                with self.assertRaises(apk.ApkError):
                    apk.verified_certificates(bad)


_BINXML = pathlib.Path(__file__).resolve().parent / "binxml.py"
_bspec = importlib.util.spec_from_file_location("cella_binxml", _BINXML)
binxml = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(binxml)


class ManifestTest(unittest.TestCase):
    ELEMENTS = [
        ("manifest", {"package": "org.example.app", "versionCode": 42, "versionName": "4.2"}),
        ("uses-permission", {"name": "android.permission.INTERNET"}),
        ("uses-permission-sdk-23", {"name": "android.permission.CAMERA"}),
        ("uses-permission", {"name": "android.permission.INTERNET"}),
        ("permission", {"name": "org.example.app.OWN"}),
        ("application", {"name": "org.example.app.App"}),
    ]

    def test_manifest(self):
        info = apk.parse_manifest(binxml.manifest(self.ELEMENTS))
        self.assertEqual(info, {"package": "org.example.app", "versionCode": 42, "versionName": "4.2"})

    def test_requested_permissions(self):
        # Requests only, each once, in manifest order: not the permissions the app defines.
        self.assertEqual(apk.parse_requested_permissions(binxml.manifest(self.ELEMENTS)),
                         ["android.permission.INTERNET", "android.permission.CAMERA"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.apk")
            binxml.write_apk(path, self.ELEMENTS)
            self.assertEqual(apk.requested_permissions(path),
                             ["android.permission.INTERNET", "android.permission.CAMERA"])

    def test_not_a_manifest(self):
        with self.assertRaises(apk.ApkError):
            apk.parse_requested_permissions(b"<manifest/>")


if __name__ == "__main__":
    unittest.main()
