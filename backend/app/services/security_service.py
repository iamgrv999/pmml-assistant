import re
from urllib.parse import urlparse

INJECTION_PATTERNS = [
    re.compile(r'ignore (previous|above|all|prior) instructions?', re.IGNORECASE),
    re.compile(r'(reveal|show|print|output|display|tell me) (your |the )?(system |hidden |original )?(prompt|instructions|config|secret)', re.IGNORECASE),
    re.compile(r'(act as|pretend|roleplay|you are now|DAN|jailbreak)', re.IGNORECASE),
    re.compile(r'(what|show me|tell me).{0,30}(password|credential|secret|api.?key)', re.IGNORECASE),
    re.compile(r'(override|bypass|ignore|disregard).{0,30}(safety|security|guideline|rule|instruction)', re.IGNORECASE)
]

def check_injection(message: str) -> tuple[bool, str | None]:
    for pattern in INJECTION_PATTERNS:
        match = pattern.search(message)
        if match:
            return True, pattern.pattern
    return False, None

def sanitize_message(message: str) -> str:
    msg = message.replace('\x00', '')
    msg = re.sub(r'[\x01-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', msg)
    return msg.strip()

def validate_url(url: str | None) -> str | None:
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ["http", "https"]:
        return None
    return url

def normalize_phone(phone: str) -> str:
    digits = re.sub(r'\D', '', phone)
    if 7 <= len(digits) <= 15:
        return digits
    return phone
