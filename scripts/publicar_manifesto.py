# -*- coding: utf-8 -*-
"""Gera o manifesto SHA-256 das partes distribuíveis do aplicativo."""
from __future__ import annotations
import argparse, hashlib, json, re, subprocess
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "atualizacoes" / "manifest.json"
ALLOWED_DIRS = {"api", "automation", "core", "config", "static", "templates"}
ALLOWED_ROOT = {"servidor.py", "atualizador.py", "solicitar.vbs", "instalar_dependencias.bat"}
BLOCKED_PATHS = {"automation/mro.py", "config/sap.yaml"}
BLOCKED_DIRS = {".git", ".github", "atualizacoes", "scripts", "migration", "dados", "atualizador", "log", "atd", "iqy", "historico", "backup", "backups", "__pycache__", ".venv", "venv", "node_modules", "dist", "build"}
BLOCKED_SUFFIXES = {".pyc", ".pyo", ".xls", ".xlsx", ".xlsm", ".sqlite", ".sqlite3", ".db", ".log", ".token", ".key", ".pem"}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def publicavel(rel: str) -> bool:
    p = PurePosixPath(rel)
    if not p.parts or p.is_absolute() or any(x in ("", ".", "..") for x in p.parts): return False
    if rel in BLOCKED_PATHS or any(x in BLOCKED_DIRS for x in p.parts): return False
    if any(x.startswith(".") for x in p.parts): return False
    if p.suffix.lower() in BLOCKED_SUFFIXES: return False
    if len(p.parts) == 1: return p.name in ALLOWED_ROOT
    return p.parts[0] in ALLOWED_DIRS

def arquivos():
    raw = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout
    result = []
    for b in raw.split(b"\0"):
        if not b: continue
        rel = b.decode("utf-8").replace("\\", "/")
        if not publicavel(rel): continue
        path = ROOT / Path(*PurePosixPath(rel).parts)
        if path.is_file() and not path.is_symlink():
            result.append({"path": rel, "source": rel, "sha256": sha256(path), "size": path.stat().st_size})
    return sorted(result, key=lambda x: x["path"])

def key(v):
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(v)): raise ValueError("Versão inválida; use MAJOR.MINOR.PATCH.")
    return tuple(map(int, str(v).split(".")))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version", nargs="?", help="Define uma versão específica, por exemplo 4.0.1.")
    ap.add_argument("--auto", action="store_true", help="Incrementa o PATCH se houver diferenças.")
    ap.add_argument("--note", action="append", default=[])
    args = ap.parse_args()
    previous = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {}
    files = arquivos()
    old = {x.get("path"): x.get("sha256") for x in previous.get("files", []) if isinstance(x, dict)}
    new = {x["path"]: x["sha256"] for x in files}
    if args.auto and old == new:
        print("Manifesto já atualizado; nenhum conteúdo distribuível mudou.")
        return
    current = str(previous.get("version", "0.0.0"))
    if args.version:
        version = args.version
        if previous and key(version) <= key(current): raise SystemExit(f"A versão {version} deve ser maior que {current}.")
    elif args.auto:
        if previous:
            parts = list(key(current)); parts[2] += 1; version = ".".join(map(str, parts))
        else: version = "4.0.1"
    else:
        ap.error("Informe a versão ou use --auto.")
    data = {"version": version, "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "notes": args.note or ["Atualização do sistema."], "files": files}
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Manifesto {version} gerado com {len(files)} arquivo(s).")

if __name__ == "__main__": main()
