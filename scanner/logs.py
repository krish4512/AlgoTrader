"""JSON-lines logging. Credentials are scrubbed from every record as a last line of defence."""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

_STD = set(logging.LogRecord('', 0, '', 0, '', (), None).__dict__) | {'message', 'asctime', 'taskName', 'color_message'}


class JsonFormatter(logging.Formatter):
    def __init__(self, secrets: list[str]):
        super().__init__()
        self.secrets = [s for s in secrets if s]

    def format(self, r: logging.LogRecord) -> str:
        out = {'ts': datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec='milliseconds'),
               'level': r.levelname, 'logger': r.name, 'msg': r.getMessage()}
        out.update({k: v for k, v in r.__dict__.items() if k not in _STD})
        if r.exc_info:
            out['exc'] = self.formatException(r.exc_info)
        line = json.dumps(out, default=str)
        for s in self.secrets:
            line = line.replace(s, '***')
        return line


def setup(level: str, secrets: list[str]) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter(secrets))
    logging.basicConfig(level=level.upper(), handlers=[h], force=True)
    for noisy in ('httpx', 'httpcore', 'websockets', 'uvicorn.access', 'aiosqlite'):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    for name in ('uvicorn', 'uvicorn.error'):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
