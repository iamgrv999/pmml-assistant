import re

SENSITIVE_KEYS = ["password", "secret", "token", "key", "credential", "auth", "authorization", "cookie"]

def redact_dict(d: dict) -> dict:
    redacted = {}
    for k, v in d.items():
        if any(sk in k.lower() for sk in SENSITIVE_KEYS):
            redacted[k] = "[REDACTED]"
        elif isinstance(v, dict):
            redacted[k] = redact_dict(v)
        elif isinstance(v, list):
            redacted[k] = [redact_dict(i) if isinstance(i, dict) else i for i in v]
        else:
            redacted[k] = v
    return redacted

def redact_email(s: str) -> str:
    if "@" not in s:
        return s
    parts = s.split("@")
    if len(parts[0]) <= 2:
        return f"{parts[0]}***@{parts[1]}"
    return f"{parts[0][:2]}***@{parts[1]}"

def redact_phone(s: str) -> str:
    digits = re.sub(r"\D", "", s)
    if len(digits) < 5:
        return "***"
    return f"{digits[:3]}{'*' * (len(digits)-5)}{digits[-2:]}"
