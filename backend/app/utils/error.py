def make_error(code: str, message: str, correlation_id: str, details: list | None = None) -> dict:
    return {"error": {"code": code, "message": message, "correlationId": correlation_id, "details": details or []}}
