"""Make the FRIDAY Alıcı signing key — on YOUR computer, once.

    python tools/make_android_key.py

Creates a new Android signing key (PKCS12, RSA 3072, valid 30 years) in your
home folder — never inside the project, so it can never be committed — and
prints the five values to paste into GitHub:

    GitHub → FRIDAY → Settings → Environments → New environment "android-release"
      Secrets:   FRIDAY_ANDROID_KEYSTORE_BASE64, FRIDAY_ANDROID_STORE_PASSWORD,
                 FRIDAY_ANDROID_KEY_ALIAS, FRIDAY_ANDROID_KEY_PASSWORD
      Variable:  FRIDAY_ANDROID_CERT_SHA256

Keep the folder it makes (FRIDAY-imza): every future Alıcı update must be
signed with this same key, or Android refuses to install it over the old one.
An existing key is never overwritten.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import secrets
import subprocess
import sys
from pathlib import Path

ALIAS = "friday-alici"


def _crypto():
    try:
        import cryptography  # noqa: F401
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "cryptography"])


def make(folder: Path) -> dict:
    _crypto()
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID

    folder.mkdir(parents=True, exist_ok=True)
    store = folder / "friday-alici.p12"
    if store.exists():
        raise SystemExit(f"Zaten bir anahtar var: {store}\nEskisini kullan; yenisi eski kurulumun üstüne kurulamaz.")
    password = secrets.token_urlsafe(24)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "FRIDAY Alici"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "FRIDAY")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365 * 30))
            .sign(key, hashes.SHA256()))
    blob = pkcs12.serialize_key_and_certificates(
        ALIAS.encode(), key, cert, None, serialization.BestAvailableEncryption(password.encode()))
    store.write_bytes(blob)
    fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
    values = {
        "FRIDAY_ANDROID_KEYSTORE_BASE64": base64.b64encode(blob).decode(),
        "FRIDAY_ANDROID_STORE_PASSWORD": password,
        "FRIDAY_ANDROID_KEY_ALIAS": ALIAS,
        "FRIDAY_ANDROID_KEY_PASSWORD": password,          # PKCS12: one password for store and key
        "FRIDAY_ANDROID_CERT_SHA256": fingerprint,
    }
    notes = folder / "github-degerleri.txt"
    notes.write_text("\n\n".join(f"{k}\n{v}" for k, v in values.items()) + "\n", encoding="utf-8")
    return {"store": str(store), "notes": str(notes), **values}


def main() -> None:
    folder = Path.home() / "FRIDAY-imza"
    out = make(folder)
    print(f"\nAnahtar hazır: {out['store']}")
    print(f"GitHub'a yapıştırılacak 5 değer şu dosyada: {out['notes']}")
    print("\nGitHub → FRIDAY → Settings → Environments → New environment → adı: android-release")
    print("  'Add environment secret' ile şu 4'ünü ekle (ad ve değer dosyadaki gibi):")
    for k in ("FRIDAY_ANDROID_KEYSTORE_BASE64", "FRIDAY_ANDROID_STORE_PASSWORD",
              "FRIDAY_ANDROID_KEY_ALIAS", "FRIDAY_ANDROID_KEY_PASSWORD"):
        print("   -", k)
    print("  'Add environment variable' ile şunu ekle:\n   - FRIDAY_ANDROID_CERT_SHA256 =", out["FRIDAY_ANDROID_CERT_SHA256"])
    print("\nFRIDAY-imza klasörünü SAKLA ve kimseyle paylaşma; sonraki güncellemeler bu anahtarla imzalanır.")


if __name__ == "__main__":
    main()
