"""Écrit des lignes de journal au format JSON dans logs/api.jsonl."""
import json, logging, os, time

os.makedirs("logs", exist_ok=True)
_logger = logging.getLogger("adoptionia")
_logger.setLevel(logging.INFO)
if not _logger.handlers:                         # évite d'écrire deux fois chaque ligne
    _handler = logging.FileHandler("logs/api.jsonl")
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)

def log_event(**fields):
    """Exemple : log_event(path='/analyze', latency_ms=1830)"""
    fields["ts"] = time.time()
    _logger.info(json.dumps(fields, ensure_ascii=False))