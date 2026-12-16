import logging
import json
import traceback
from datetime import datetime
from typing import Any

class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_obj: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created).isoformat(),
            "level": record.levelname,
            "service": "pmml-chatbot-api",
            "message": record.getMessage(),
        }
        
        if hasattr(record, "correlation_id"):
            log_obj["correlation_id"] = record.correlation_id
            
        if record.exc_info:
            log_obj["extra"] = {"traceback": "".join(traceback.format_exception(*record.exc_info))}
            
        return json.dumps(log_obj)

def setup_logging(log_level: str) -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level.upper())
    
    handler = logging.StreamHandler()
    handler.setFormatter(JSONFormatter())
    
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
