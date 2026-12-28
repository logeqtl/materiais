# Carregador de configuração centralizada (YAML)
from __future__ import annotations
import os
from pathlib import Path
from functools import lru_cache
from typing import Any
import yaml

_RAIZ = Path(__file__).resolve().parents[1]
_CONFIG_PATH = _RAIZ / "config" / "sap.yaml"
_CONFIG_CACHE: dict | None = None


def _resolve_env_vars(obj: Any) -> Any:
    """Resolve ${VAR} ou $VAR em strings recursivamente."""
    if isinstance(obj, str):
        # ${VAR} ou $VAR
        import re
        def repl(match):
            var = match.group(1) or match.group(2)
            return os.environ.get(var, match.group(0))
        return re.sub(r'\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z0-9_]*)', repl, obj)
    if isinstance(obj, dict):
        return {k: _resolve_env_vars(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_vars(v) for v in obj]
    return obj


@lru_cache(maxsize=1)
def carregar_config() -> dict:
    """Carrega e faz cache da configuração YAML com variáveis de ambiente."""
    global _CONFIG_CACHE
    if _CONFIG_CACHE is not None:
        return _CONFIG_CACHE
    if not _CONFIG_PATH.is_file():
        raise FileNotFoundError(f"Arquivo de configuração não encontrado: {_CONFIG_PATH}")
    with _CONFIG_PATH.open("r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg = _resolve_env_vars(cfg)
    _CONFIG_CACHE = cfg
    return cfg


def get(path: str, default=None) -> Any:
    """Acesso por caminho dot-notation: get('fiori.base_url')"""
    cfg = carregar_config()
    for key in path.split("."):
        if isinstance(cfg, dict) and key in cfg:
            cfg = cfg[key]
        else:
            return default
    return cfg


def recarregar() -> dict:
    """Força recarregamento (útil em testes)."""
    carregar_config.cache_clear()
    global _CONFIG_CACHE
    _CONFIG_CACHE = None
    return carregar_config()


# Acesso rápido a seções comuns
EDGE_PROFILE = Path(get("edge_profile", r"C:\EDGE"))
FIORI_BASE = get("fiori.base_url")
FIORI_SHELL_PREFIX = get("fiori.shell_prefix")
SERVER_HOST = get("server.host", "127.0.0.1")
SERVER_PORT_RANGE = tuple(get("server.port_range", [5001, 5050]))