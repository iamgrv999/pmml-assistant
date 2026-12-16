"""Configure backend/.env to send support emails through Amazon SES (SMTP interface).

Run from the pmml_chatbot folder:
    backend\\.venv\\Scripts\\python.exe ses_smtp_setup.py

Asks for the IAM access key + secret (input is hidden), derives the SES SMTP password
(AWS's documented algorithm), checks the login against SES WITHOUT sending any email,
and only then writes the SMTP_* settings into backend/.env. Nothing secret is printed.
"""

import base64
import getpass
import hashlib
import hmac
import smtplib
import ssl
import sys
from pathlib import Path

REGION = "ap-south-1"
HOST = f"email-smtp.{REGION}.amazonaws.com"
PORT = 587
ENV_PATH = Path(__file__).resolve().parent / "backend" / ".env"


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def smtp_password(secret_key: str, region: str) -> str:
    signature = _sign(("AWS4" + secret_key).encode("utf-8"), "11111111")
    for part in (region, "ses", "aws4_request", "SendRawEmail"):
        signature = _sign(signature, part)
    return base64.b64encode(bytes([0x04]) + signature).decode("utf-8")


def check_login(username: str, password: str) -> bool:
    try:
        ctx = ssl.create_default_context()
        with smtplib.SMTP(HOST, PORT, timeout=20) as server:
            print(f"connect {HOST}:{PORT}: OK")
            server.ehlo()
            server.starttls(context=ctx)
            server.ehlo()
            print("starttls: OK")
            server.login(username, password)
            print("login: OK (no email sent)")
        return True
    except Exception as exc:
        message = str(exc).replace(username, "***").replace(password, "***")
        print(f"FAILED: {type(exc).__name__}: {message}")
        return False


def report_ses_status(access_key: str, secret_key: str) -> None:
    """Read-only SES checks; needs ses:GetAccount / ses:GetEmailIdentity on these keys."""
    try:
        import boto3

        ses = boto3.client(
            "sesv2",
            region_name=REGION,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
        )
        account = ses.get_account()
        print(f"SES production access: {account.get('ProductionAccessEnabled')} "
              f"(False = sandbox), sending enabled: {account.get('SendingEnabled')}")
        for identity in ("manageradmin@pmml.gov.in", "pmml.gov.in"):
            try:
                info = ses.get_email_identity(EmailIdentity=identity)
                print(f"identity {identity}: verified={info.get('VerifiedForSendingStatus')}")
            except Exception as exc:
                print(f"identity {identity}: {type(exc).__name__}")
    except Exception as exc:
        message = str(exc).replace(access_key, "***").replace(secret_key, "***")
        print(f"SES status check skipped: {type(exc).__name__}: {message}")


def update_env(values: dict[str, str]) -> None:
    raw = ENV_PATH.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    remaining = dict(values)
    for i, line in enumerate(lines):
        name = line.split("=", 1)[0].strip()
        if name in remaining:
            lines[i] = f"{name}={remaining.pop(name)}"
    lines.extend(f"{name}={value}" for name, value in remaining.items())
    ENV_PATH.write_bytes((newline.join(lines) + newline).encode("utf-8"))


def main() -> int:
    access_key = getpass.getpass("IAM access key ID (hidden): ").strip()
    secret_key = getpass.getpass("IAM secret access key (hidden): ").strip()
    if not access_key or not secret_key:
        print("Both values are required.")
        return 1

    report_ses_status(access_key, secret_key)
    password = smtp_password(secret_key, REGION)
    if not check_login(access_key, password):
        print("backend/.env NOT changed.")
        return 1

    update_env(
        {
            "SUPPORT_NOTIFICATION_MODE": "smtp",
            "SMTP_HOST": HOST,
            "SMTP_PORT": str(PORT),
            "SMTP_USE_TLS": "true",
            "SMTP_USERNAME": access_key,
            "SMTP_PASSWORD": password,
        }
    )
    print("backend/.env updated: SUPPORT_NOTIFICATION_MODE, SMTP_HOST, SMTP_PORT, "
          "SMTP_USE_TLS, SMTP_USERNAME, SMTP_PASSWORD. Restart the backend to apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
