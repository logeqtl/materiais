# -*- coding: utf-8 -*-
"""Gera o manifesto incremental com todos os arquivos rastreados do aplicativo.

Uso:
    python py/publicar_atualizacao.py --auto
    python py/publicar_atualizacao.py 1.2.3 --note "Descrição da atualização"

O modo automático incrementa PATCH somente quando há diferença real de conteúdo.
"""
import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path, PurePosixPath

RAIZ = Path(__file__).resolve().parents[1]
MANIFESTO = RAIZ / "atualizacoes" / "manifest.json"

# Pastas de dados/ambiente local e infraestrutura que nunca são distribuídas.
COMPONENTES_BLOQUEADOS = {
    ".git", ".github", "atualizacoes", "bootstrap",
    "provisorio", "dados", "json", "historico", "atd", "iqy", "log",
    "backup", "backups", "atualizador", "node_modules",
    ".venv", "venv", "__pycache__", "dist", "build",
}
ARQUIVOS_BLOQUEADOS = {
    ".gitignore", "README.md", "README_PUBLICACAO.md",
    "py/mro.py",
}
EXTENSOES_BLOQUEADAS = {
    ".csv", ".xlsx", ".xls", ".xlsm", ".sqlite", ".sqlite3",
    ".db", ".log", ".pyc", ".pyo", ".token", ".key", ".pem",
}
NOMES_BLOQUEADOS = {
    ".env", "credentials.json", "token.json",
}


def sha256(caminho):
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def version_key(v):
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(v)):
        raise ValueError("A versão deve seguir MAJOR.MINOR.PATCH, por exemplo 1.0.1.")
    return tuple(int(x) for x in str(v).split("."))


def proxima_versao(atual):
    partes = list(version_key(atual))
    partes[2] += 1
    return ".".join(str(x) for x in partes)


def arquivo_publicavel(relativo):
    p = PurePosixPath(relativo)
    partes = p.parts
    if not partes or p.is_absolute() or any(x in ("", ".", "..") for x in partes):
        return False
    if relativo in ARQUIVOS_BLOQUEADOS:
        return False
    if any(parte in COMPONENTES_BLOQUEADOS for parte in partes):
        return False
    if any(parte.startswith(".") for parte in partes):
        return False
    nome = p.name.lower()
    if nome in NOMES_BLOQUEADOS or nome.startswith(".env."):
        return False
    if p.suffix.lower() in EXTENSOES_BLOQUEADAS:
        return False
    return True


def arquivos_publicaveis():
    """Usa somente arquivos rastreados pelo Git, incluindo novos diretórios."""
    resultado = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=RAIZ,
        check=True,
        stdout=subprocess.PIPE,
    )
    encontrados = []
    for bruto in resultado.stdout.split(b"\0"):
        if not bruto:
            continue
        relativo = bruto.decode("utf-8", errors="strict").replace("\\", "/")
        if not arquivo_publicavel(relativo):
            continue
        caminho = RAIZ / Path(*PurePosixPath(relativo).parts)
        if caminho.is_file() and not caminho.is_symlink():
            encontrados.append((relativo, caminho))
    return sorted(encontrados, key=lambda item: item[0])


def main():
    parser = argparse.ArgumentParser(description="Gera o manifesto de atualização do aplicativo.")
    parser.add_argument("version", nargs="?", help="Nova versão MAJOR.MINOR.PATCH.")
    parser.add_argument("--auto", action="store_true", help="Incrementa PATCH automaticamente se houver diferenças.")
    parser.add_argument("--note", action="append", default=[], help="Nota da versão. Pode ser repetida.")
    args = parser.parse_args()

    MANIFESTO.parent.mkdir(parents=True, exist_ok=True)
    anterior = {}
    if MANIFESTO.exists():
        anterior = json.loads(MANIFESTO.read_text(encoding="utf-8"))

    arquivos = []
    for relativo, caminho in arquivos_publicaveis():
        arquivos.append({
            "path": relativo,
            "source": relativo,
            "sha256": sha256(caminho),
            "size": caminho.stat().st_size,
        })

    publicados = {
        item.get("path"): item.get("sha256")
        for item in anterior.get("files", [])
        if isinstance(item, dict)
    }
    atuais = {item["path"]: item["sha256"] for item in arquivos}

    if atuais == publicados:
        print("Manifesto já representa todos os arquivos rastreados do aplicativo.")
        return

    atual = str(anterior.get("version", "0.0.0"))
    if args.auto:
        nova_versao = proxima_versao(atual) if anterior else "1.0.0"
    elif args.version:
        nova_versao = args.version
        if anterior and version_key(nova_versao) <= version_key(atual):
            raise SystemExit(f"A nova versão ({nova_versao}) deve ser maior que a atual ({atual}).")
    else:
        parser.error("Informe uma versão ou utilize --auto.")

    manifesto = {
        "version": nova_versao,
        "published_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "notes": args.note or ["Atualização do sistema."],
        "files": arquivos,
    }
    MANIFESTO.write_text(
        json.dumps(manifesto, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Manifesto gerado: {MANIFESTO}")
    print(f"Versão: {nova_versao}")
    print(f"Arquivos publicados: {len(arquivos)}")


if __name__ == "__main__":
    main()
