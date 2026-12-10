"""Offline owner helper; paste only output into Render's private field."""
import getpass
import hashlib
import base64
import secrets

p = getpass.getpass("Password already saved in your password manager: ")
check = getpass.getpass("Confirm password: ")
if len(p) < 24 or p != check or len(p) > 256:
    raise SystemExit("STOP: use a password-manager-generated password of 24–256 characters and confirm it.")
salt = secrets.token_hex(16)
rounds = 1_500_000
digest = hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), rounds)
print(f"pbkdf2_sha256${rounds}${salt}${base64.b64encode(digest).decode()}")
