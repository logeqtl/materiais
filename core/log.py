# Logging estruturado com correlation ID
from __future__ import annotations
import logging
import logging.handlers
import os
import sys
import uuid
from pathlib import Path
from contextvars import ContextVar
from typing import Any

from .config import carregar_config, _RAIZ

# ContextVar para request_id propagado automaticamente
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_TASK_FILE_HANDLERS: set[str] = set()


class RequestIdFilter(logging.Filter):
    """Injeta request_id nos records de log."""
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def configurar_logging(nome_app: str = "solicitacao_materiais") -> logging.Logger:
    """Configura logging global com rotação e request_id."""
    cfg = carregar_config()
    log_cfg = cfg.get("logging", {})
    level = getattr(logging, log_cfg.get("level", "INFO"))
    fmt = log_cfg.get("format", "%(asctime)s | %(levelname)-8s | req=%(request_id)s | %(name)s | %(message)s")
    datefmt = log_cfg.get("datefmt", "%H:%M:%S")

    # Diretório de logs
    log_dir = _RAIZ / "log"
    log_dir.mkdir(parents=True, exist_ok=True)

    # Handler console
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(level)
    console.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
    console.addFilter(RequestIdFilter())

    # Handler arquivo com rotação (5MB, 5 backups)
    arquivo = logging.handlers.RotatingFileHandler(
        log_dir / "servidor.log",
        maxBytes=5_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    arquivo.setLevel(level)
    arquivo.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
    arquivo.addFilter(RequestIdFilter())

    # Logger raiz
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(arquivo)

    # Logger da aplicação
    logger = logging.getLogger(nome_app)
    logger.setLevel(level)
    return logger


def novo_request_id() -> str:
    """Gera novo request_id curto."""
    rid = uuid.uuid4().hex[:8]
    request_id_var.set(rid)
    return rid


def get_logger(nome: str | None = None) -> logging.Logger:
    """Obtém logger com request_id atual."""
    return logging.getLogger(nome or "solicitacao_materiais")


def setup_task_logging(task_id: str, arquivo_log: str = "automation.log") -> None:
    """Configura request_id e logging em arquivo para scripts de automação.

    Cada automação (subprocesso) grava seu próprio log em log/<arquivo_log>,
    com o task_id no campo req, permitindo diagnosticar falhas do Playwright.
    """
    request_id_var.set(task_id)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    fmt = "%(asctime)s | %(levelname)-8s | req=%(request_id)s | %(name)s | %(message)s"
    datefmt = "%H:%M:%S"
    try:
        cfg = carregar_config()
        log_cfg = cfg.get("logging", {}) or {}
        root.setLevel(getattr(logging, str(log_cfg.get("level", "INFO")).upper(), logging.INFO))
        fmt = log_cfg.get("format", fmt)
        datefmt = log_cfg.get("datefmt", datefmt)
    except Exception:
        pass

    if not any(getattr(handler, "_task_console", False) for handler in root.handlers):
        console = logging.StreamHandler(sys.stderr)
        console._task_console = True
        console.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
        console.addFilter(RequestIdFilter())
        root.addHandler(console)

    try:
        log_dir = _RAIZ / "log"
        log_dir.mkdir(parents=True, exist_ok=True)
        caminho = (log_dir / (arquivo_log or "automation.log")).resolve()
        chave = str(caminho).casefold()
        if chave not in _TASK_FILE_HANDLERS:
            arquivo = logging.handlers.RotatingFileHandler(
                caminho,
                maxBytes=5_000_000,
                backupCount=5,
                encoding="utf-8",
            )
            arquivo.setFormatter(logging.Formatter(fmt, datefmt=datefmt))
            arquivo.addFilter(RequestIdFilter())
            root.addHandler(arquivo)
            _TASK_FILE_HANDLERS.add(chave)
    except Exception:
        # Log em arquivo é diagnóstico; nunca deve impedir a automação.
        pass


# Conveniência para uso direto
log = get_logger(__name__)