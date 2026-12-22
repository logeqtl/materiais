# -*- coding: utf-8 -*-
"""Gera o manifesto incremental completo para uma nova versão do aplicativo.

Uso na raiz do repositório:
    python py/publicar_atualizacao.py 1.0.1 --note "Correção na validação CN52N"

Depois, envie para a branch main os arquivos de código alterados e
atualizacoes/manifest.json no mesmo commit.
"""
import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MANIFESTO = RAIZ / "atualizacoes" / "manifest.json"
PASTAS = ("modulos", "py", "static", "templates")
ARQUIVOS_RAIZ = ("solicitar.vbs", "instalar_dependencias.bat")
BLOQUEADOS = {"py/mro.py"}


def sha256(caminho):
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def version_key(v):
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise ValueError("A versão deve seguir MAJOR.MINOR.PATCH, por exemplo 1.0.1.")
    return tuple(int(x) for x in v.split("."))


def arquivos_publicaveis():
    encontrados = []
    for pasta in PASTAS:
        raiz_pasta = RAIZ / pasta
        if not raiz_pasta.exists():
            continue
        for caminho in raiz_pasta.rglob("*"):
            if not caminho.is_file() or caminho.is_symlink():
                continue
            relativo = caminho.relative_to(RAIZ).as_posix()
            if relativo in BLOQUEADOS or "__pycache__" in caminho.parts or caminho.suffix in {".pyc", ".pyo"}:
                continue
            # Arquivos de dados e logs nunca entram no manifesto.
            encontrados.append((relativo, caminho))
    for relativo in ARQUIVOS_RAIZ:
        caminho = RAIZ / relativo
        if caminho.is_file() and not caminho.is_symlink():
            encontrados.append((relativo, caminho))
    return sorted(encontrados)


def main():
    parser = argparse.ArgumentParser(description="Gera manifesto de atualização do SOLICITAÇÃO DE MATERIAIS.")
    parser.add_argument("version", help="Nova versão no formato MAJOR.MINOR.PATCH")
    parser.add_argument("--note", action="append", default=[], help="Nota da versão. Pode ser usada mais de uma vez.")
    args = parser.parse_args()
    nova = version_key(args.version)

    MANIFESTO.parent.mkdir(parents=True, exist_ok=True)
    anterior = {}
    if MANIFESTO.exists():
        anterior = json.loads(MANIFESTO.read_text(encoding="utf-8"))
        atual = str(anterior.get("version", "0.0.0"))
        if nova <= version_key(atual):
            raise SystemExit(f"A nova versão ({args.version}) deve ser maior que a versão atual ({atual}).")

    arquivos = []
    for relativo, caminho in arquivos_publicaveis():
        arquivos.append({
            "path": relativo,
            "source": relativo,
            "sha256": sha256(caminho),
            "size": caminho.stat().st_size,
        })

    manifesto = {
        "version": args.version,
        "published_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "notes": args.note or ["Atualização do sistema."],
        "files": arquivos,
    }
    MANIFESTO.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Manifesto gerado: {MANIFESTO}")
    print(f"Versão: {args.version}")
    print(f"Arquivos monitorados: {len(arquivos)}")
    print("Agora publique os arquivos alterados e o manifesto juntos na branch main.")


if __name__ == "__main__":
    main()
