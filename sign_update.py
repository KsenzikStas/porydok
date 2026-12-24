"""Offline release packager. Run only on the trusted signing workstation."""
import argparse
import os
import subprocess
import tempfile
import zipfile

import update_security


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("exe")
    p.add_argument("arch", choices=("x86", "x64"))
    p.add_argument("version")
    p.add_argument("private_key", help="RSA private PEM key (never put in Git or server/client)")
    p.add_argument("output", help="destination ZIP (must not already exist)")
    p.add_argument("--notes", default="")
    args = p.parse_args()
    with open(args.exe, "rb") as src:
        raw = src.read(update_security.MAX_EXE_BYTES + 1)
    manifest = update_security.make_manifest(raw, args.arch, args.version, args.notes)
    with tempfile.TemporaryDirectory() as tmp:
        pub, sig = (os.path.join(tmp, name) for name in ("public.pem", "signature.bin"))
        subprocess.run(["openssl", "pkey", "-in", args.private_key, "-pubout", "-out", pub], check=True)
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", args.private_key, "-out", sig,
                        "-sigopt", "rsa_padding_mode:pkcs1"], input=manifest, check=True)
        with open(sig, "rb") as src:
            signature = src.read(update_security.MAX_SIGNATURE_BYTES + 1)
        update_security.verify_signature(pub, manifest, signature)
    with zipfile.ZipFile(args.output, "x", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("PoryadokClient.exe", raw)
        zf.writestr("manifest.json", manifest)
        zf.writestr("manifest.sig", signature)
    print("Signed release:", args.output)


if __name__ == "__main__":
    main()
