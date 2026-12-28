# -*- coding: utf-8 -*-
"""Consulta o manifesto público e prepara atualização incremental do aplicativo (V2)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from threading import Timer
from urllib.request import Request, urlopen

from flask import Blueprint, jsonify

bp_atualizacao = Blueprint("bp_atualizacao", __name__)
RAIZ = Path(__file__).resolve().parents[1]
REPOSITORIO = "logeqtl/materiais"
BRANCH = "main"
MANIFEST_URL = (
    f"https://raw.githubusercontent.com/{REPOSITORIO}/{BRANCH}/"
    "atualizacoes/manifest.json"
)
ARQUIVO_VERSAO = RAIZ / "atualizador" / "versao.json"

# Somente estes caminhos podem ser substituídos por uma atualização remota.
# Pastas e arquivos locais (dados, histórico, cadastros, logs e credenciais)
# não fazem parte da lista permitida.
PASTAS_PERMITIDAS = {"api", "core", "config", "automation", "static", "templates"}
ARQUIVOS_RAIZ_PERMITIDOS = {"solicitar.vbs", "instalar_dependencias.bat", "atualizador.py", "servidor.py"}
CAMINHOS_BLOQUEADOS = {
    "automation/mro.py",  # contém endereço particular do SharePoint, mantido localmente
    "py/mro.py",          # caminho legado da mesma proteção
}
RE_SHA256 = re.compile(r"^[a-f0-9]{64}$")


def _versao_local():
    try:
        dados = json.loads(ARQUIVO_VERSAO.read_text(encoding="utf-8"))
        return str(dados.get("versao", "1.0.0"))
    except Exception:
        return "1.0.0"


def _versao_mais_antiga(remota, local):
    try:
        return tuple(int(x) for x in str(remota).split(".")) < tuple(int(x) for x in str(local).split("."))
    except Exception:
        return False


def _baixar_manifesto():
    req = Request(
        MANIFEST_URL,
        headers={"User-Agent": "SolicitacaoMateriais-Updater/1.0", "Cache-Control": "no-cache"},
    )
    with urlopen(req, timeout=10) as resposta:
        bruto = resposta.read(1_000_001)
    if len(bruto) > 1_000_000:
        raise ValueError("O manifesto excede o tamanho permitido.")
    dados = json.loads(bruto.decode("utf-8-sig"))
    if not isinstance(dados, dict) or not isinstance(dados.get("files", []), list):
        raise ValueError("Formato do manifesto inválido.")
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(dados.get("version", ""))):
        raise ValueError("Versão remota inválida.")
    return dados


def _caminho_seguro(relativo):
    if not isinstance(relativo, str) or not relativo or "\\" in relativo:
        raise ValueError("Caminho de arquivo inválido no manifesto.")
    p = Path(relativo)
    if p.is_absolute() or any(parte in ("", ".", "..") for parte in p.parts):
        raise ValueError("Caminho fora da pasta do aplicativo.")
    normalizado = p.as_posix()
    if normalizado in CAMINHOS_BLOQUEADOS:
        raise ValueError("O manifesto tentou substituir um arquivo local protegido.")
    if len(p.parts) == 1 and p.parts[0] in ARQUIVOS_RAIZ_PERMITIDOS:
        return p
    if len(p.parts) >= 2 and p.parts[0] in PASTAS_PERMITIDAS:
        if p.parts[0] == "automation" and p.parts[1] == "mro.py":
            raise ValueError("O arquivo particular automation/mro.py é protegido.")
        return p
    if len(p.parts) >= 2 and p.parts[0] == "py":
        raise ValueError(f"Arquivo não autorizado para atualização (caminho legado): {normalizado}")
    raise ValueError(f"Arquivo não autorizado para atualização: {normalizado}")


def _hash_local(caminho):
    if not caminho.is_file():
        return None
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def _analisar_manifesto(manifesto):
    alterados = []
    total_bytes = 0
    vistos = set()
    for item in manifesto.get("files", []):
        if not isinstance(item, dict):
            raise ValueError("Entrada de arquivo inválida no manifesto.")
        relativo = item.get("path")
        destino_rel = _caminho_seguro(relativo)
        normalizado = destino_rel.as_posix()
        if normalizado in vistos:
            raise ValueError(f"Arquivo duplicado no manifesto: {normalizado}")
        vistos.add(normalizado)
        sha = str(item.get("sha256", "")).lower()
        if not RE_SHA256.fullmatch(sha):
            raise ValueError(f"Hash SHA-256 inválido: {normalizado}")
        source = item.get("source")
        source_rel = _caminho_seguro(source)
        if source_rel.as_posix() != normalizado:
            raise ValueError(f"A origem deve corresponder ao caminho de destino: {normalizado}")
        destino = (RAIZ / destino_rel).resolve()
        if not destino.is_relative_to(RAIZ.resolve()):
            raise ValueError(f"O caminho aponta para fora da pasta do aplicativo: {normalizado}")
        atual = _hash_local(destino)
        if atual != sha:
            tamanho = int(item.get("size", 0) or 0)
            if tamanho < 0 or tamanho > 50 * 1024 * 1024:
                raise ValueError(f"Tamanho inválido para {normalizado}")
            alterados.append({
                "path": normalizado,
                "source": source,
                "sha256": sha,
                "size": tamanho,
                "description": str(item.get("description", ""))[:200],
            })
            total_bytes += tamanho
    return alterados, total_bytes


@bp_atualizacao.route("/atualizacao/consultar", methods=["GET"])
def consultar_atualizacao():
    try:
        manifesto = _baixar_manifesto()
        local = _versao_local()
        remota = str(manifesto["version"])
        if _versao_mais_antiga(remota, local):
            raise ValueError(
                f"O manifesto remoto está na versão {remota}, anterior à versão instalada {local}. "
                "Atualize o repositório de publicação antes de consultar atualizações neste computador."
            )
        arquivos, bytes_total = _analisar_manifesto(manifesto)
        disponivel = bool(arquivos)
        return jsonify({
            "ok": True,
            "disponivel": disponivel,
            "versao_local": local,
            "versao_remota": str(manifesto["version"]),
            "notas": [str(x)[:300] for x in manifesto.get("notes", [])[:30]],
            "arquivos": arquivos,
            "quantidade": len(arquivos),
            "bytes": bytes_total,
            "publicado_em": str(manifesto.get("published_at", "")),
        })
    except Exception as erro:
        return jsonify({"ok": False, "erro": str(erro), "versao_local": _versao_local()}), 502


@bp_atualizacao.route("/atualizacao/iniciar", methods=["POST"])
def iniciar_atualizacao():
    try:
        manifesto = _baixar_manifesto()
        local = _versao_local()
        remota = str(manifesto["version"])
        if _versao_mais_antiga(remota, local):
            raise ValueError(
                f"O manifesto remoto está na versão {remota}, anterior à versão instalada {local}. "
                "Atualize o repositório de publicação antes de aplicar atualizações."
            )
        arquivos, _ = _analisar_manifesto(manifesto)
        if not arquivos:
            return jsonify({"erro": "Este computador já está atualizado."}), 409
        atualizador = RAIZ / "atualizador.py"
        if not atualizador.is_file():
            return jsonify({"erro": "O componente atualizador.py não foi encontrado."}), 500
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            [sys.executable, str(atualizador), "--wait-pid", str(os.getpid()), "--manifest-url", MANIFEST_URL, "--restart"],
            cwd=str(RAIZ),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
        # Dá tempo para o Flask devolver a resposta. Antes de encerrar o processo,
        # fecha o contexto persistente do Playwright para liberar C:\EDGE ao reiniciar.
        def encerrar_servidor_para_atualizacao():
            try:
                from core.tasks import encerrar_tarefas_ativas
                encerrar_tarefas_ativas("Atualização do painel em andamento.")
            except Exception:
                pass
            try:
                from automation.edge_service import EDGE_PLAYWRIGHT
                EDGE_PLAYWRIGHT.encerrar(timeout=12)
            except Exception:
                pass
            os._exit(0)

        Timer(1.4, encerrar_servidor_para_atualizacao).start()
        return jsonify({"ok": True, "mensagem": "Atualização iniciada. O painel será reiniciado automaticamente."})
    except Exception as erro:
        return jsonify({"erro": f"Não foi possível iniciar a atualização: {erro}"}), 500
