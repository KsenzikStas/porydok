"""Synthetic PE fixtures and real ephemeral RSA signatures; never launch fixture bytes."""
import io
import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zipfile

import update_security as security


def fake_pe(arch='x64'):
    raw = bytearray(2048)
    raw[:2] = b'MZ'
    struct.pack_into('<I', raw, 0x3c, 128)
    raw[128:132] = b'PE\0\0'
    machine, magic, size = (0x8664, 0x20b, 240) if arch == 'x64' else (0x14c, 0x10b, 224)
    struct.pack_into('<HHIIIHHH', raw, 132, machine, 1, 0, 0, 0, size, 2, magic)
    return bytes(raw)


def make_keys(tmp, name='release'):
    priv = os.path.join(tmp, name + '-private.pem')
    pub = os.path.join(tmp, security.PUBLIC_KEY_FILENAME if name == 'release' else name + '-public.pem')
    subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:2048', '-out', priv],
                   capture_output=True, check=True)
    subprocess.run(['openssl', 'pkey', '-in', priv, '-pubout', '-out', pub], capture_output=True, check=True)
    return priv, pub


def signed_release(raw, arch, version, private, notes='Проверка'):
    manifest = security.make_manifest(raw, arch, version, notes)
    signature = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', private, '-sigopt', 'rsa_padding_mode:pkcs1'],
                               input=manifest, capture_output=True, check=True).stdout
    return manifest, signature


def package_release(raw, manifest, signature):
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        archive.writestr('PoryadokClient.exe', raw)
        archive.writestr('manifest.json', manifest)
        archive.writestr('manifest.sig', signature)
    return out.getvalue()


@unittest.skipUnless(shutil.which('openssl'), 'OpenSSL CLI required only to create temporary signing fixtures')
class UpdateSecurityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.private, cls.pub = make_keys(cls.tmp.name)
        cls.other_private, cls.other_pub = make_keys(cls.tmp.name, 'other')
        cls.raw = fake_pe()
        cls.manifest, cls.sig = signed_release(cls.raw, 'x64', '7.3.0', cls.private)
        cls.pkg = package_release(cls.raw, cls.manifest, cls.sig)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_signed_release_and_exact_payload(self):
        raw, data, fields = security.unpack_release(self.pkg, self.pub, 'x64', '7.3.0')
        self.assertEqual(raw, self.raw)
        self.assertEqual(security.verify_info({**data, **fields}, self.pub, 'x64'), data)
        with self.assertRaises(ValueError):
            security.verify_payload(raw[:-1] + b'x', data)
        with self.assertRaises(ValueError):
            security.verify_info({**data, **fields, 'sha256': ''}, self.pub, 'x64')
        with self.assertRaises(ValueError):
            security.verify_info({**data, **fields, 'version': '9.9'}, self.pub, 'x64')

    def test_reject_untrusted_signer_missing_key_arch_version_and_signature(self):
        for key, arch, version in ((self.other_pub, 'x64', '7.3.0'), ('missing-key', 'x64', '7.3.0'),
                                   (self.pub, 'x86', '7.3.0'), (self.pub, 'x64', '7.4.0')):
            with self.subTest(key=key, arch=arch, version=version):
                with self.assertRaises(ValueError):
                    security.unpack_release(self.pkg, key, arch, version)
        with self.assertRaises(ValueError):
            security.unpack_release(package_release(self.raw, self.manifest, b''), self.pub, 'x64', '7.3.0')
        with self.assertRaises(ValueError):
            security.unpack_release(package_release(self.raw, self.manifest + b' ', self.sig), self.pub, 'x64', '7.3.0')
        with self.assertRaises(ValueError):
            security.unpack_release(package_release(self.raw[:-1] + b'x', self.manifest, self.sig), self.pub, 'x64', '7.3.0')

    def test_reject_fake_or_wrong_arch_pe_even_signed(self):
        with self.assertRaises(ValueError):
            security.make_manifest(b'MZ' + b'0' * 2048, 'x64', '7.3.0')
        with self.assertRaises(ValueError):
            security.make_manifest(fake_pe('x86'), 'x64', '7.3.0')
        self.assertEqual(security.version_tuple('7.3'), security.version_tuple('7.3.0'))


class UpdateRollbackTest(unittest.TestCase):
    def test_launch_failure_restores_old_and_success_retains_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'client.exe')
            with open(path, 'wb') as out:
                out.write(b'old release')
            def fail(path):
                raise OSError('simulated launch failure')
            with self.assertRaises(OSError):
                security.replace_executable(path, b'new release', fail)
            with open(path, 'rb') as src:
                self.assertEqual(src.read(), b'old release')
            self.assertFalse(os.path.exists(path + '.new'))
            launches = []
            security.replace_executable(path, b'new release', launches.append)
            with open(path, 'rb') as src:
                self.assertEqual(src.read(), b'new release')
            with open(path + '.old', 'rb') as src:
                self.assertEqual(src.read(), b'old release')
            self.assertEqual(launches, [path])


if __name__ == '__main__':
    unittest.main()
