import secrets
from datetime import UTC, datetime

def generate_session_id() -> str:
    date_str = datetime.now(UTC).strftime("%Y%m%d")
    hex_str = secrets.token_hex(4).upper()
    return f"PMML-{date_str}-{hex_str}"

def generate_message_id() -> str:
    return f"MSG-{secrets.token_hex(4).upper()}"

def generate_escalation_id(date: datetime) -> str:
    date_str = date.strftime("%Y%m%d")
    digits = "".join([str(secrets.randbelow(10)) for _ in range(4)])
    return f"PMML-SUP-{date_str}-{digits}"

def generate_correlation_id() -> str:
    return f"CORR-{secrets.token_hex(4).upper()}"
