# -*- coding: utf-8 -*-
"""Atualiza a base de materiais em segundo plano, sem reiniciar o painel."""
import csv
import hashlib
import io
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from threading import Thread
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parents[1]
ARQUIVO_LOCAL = RAIZ / "dados" / "materiais.csv"
URL_MANIFESTO = "https://raw.githubusercontent.com/logeqtl/materiais/main/atualizacoes/base-materiais.json"
URL_CSV = "https://raw.githubusercontent.com/logeqtl/materiais/main/dados/materiais.csv"
INTERVALO_SEGUNDOS = 7 * 24 * 60 * 60  # 1 semana
LIMITE_BYTES = 30 * 1024 * 1024


def _baixar(url, limite):
    req = Request(url, headers={
        "User-Agent": "EquatorialBI-BaseMateriais/1.0",
        "Cache-Control": "no-cache",
    })
    with urlopen(req, timeout=15) as resposta:
        conteudo = resposta.read(limite + 1)
    if len(conteudo) > limite:
        raise ValueError("Arquivo remoto excede o limite permitido.")
    return conteudo


def _validar_csv(conteudo):
    texto = conteudo.decode("utf-8-sig")
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    colunas = {str(c or "").strip().upper() for c in (leitor.fieldnames or [])}
    if not {"MATERIAL", "DESCRICAO"}.issubset(colunas) or not ({"UNID", "UNID."} & colunas):
        raise ValueError("A base de materiais possui cabeçalhos incompatíveis.")
    if not any(str(linha.get("MATERIAL", "")).strip() for linha in leitor):
        raise ValueError("A base de materiais está vazia ou inválida.")


def verificar_base_materiais():
    manifesto_bytes = _baixar(URL_MANIFESTO, 1_000_000)
    manifesto = json.loads(manifesto_bytes.decode("utf-8-sig"))
    sha_esperado = str(manifesto.get("sha256", "")).lower()
    tamanho_esperado = int(manifesto.get("size", -1))
    if len(sha_esperado) != 64 or any(c not in "0123456789abcdef" for c in sha_esperado):
        raise ValueError("Hash da base remota inválido.")
    if tamanho_esperado < 0 or tamanho_esperado > LIMITE_BYTES:
        raise ValueError("Tamanho informado para a base é inválido.")

    if ARQUIVO_LOCAL.is_file():
        atual = hashlib.sha256(ARQUIVO_LOCAL.read_bytes()).hexdigest()
        if atual == sha_esperado:
            return False

    conteudo = _baixar(URL_CSV, LIMITE_BYTES)
    if len(conteudo) != tamanho_esperado:
        raise ValueError("O tamanho da base baixada não confere.")
    if hashlib.sha256(conteudo).hexdigest() != sha_esperado:
        raise ValueError("A conferência SHA-256 da base falhou.")
    _validar_csv(conteudo)

    ARQUIVO_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    temporario = ARQUIVO_LOCAL.with_suffix(".csv.tmp")
    temporario.write_bytes(conteudo)

    if ARQUIVO_LOCAL.is_file():
        pasta_backup = RAIZ / "backup" / "base-materiais"
        pasta_backup.mkdir(parents=True, exist_ok=True)
        nome_backup = datetime.now().strftime("materiais_%Y%m%d_%H%M%S.csv")
        shutil.copy2(ARQUIVO_LOCAL, pasta_backup / nome_backup)
        backups = sorted(pasta_backup.glob("materiais_*.csv"), key=lambda p: p.name, reverse=True)
        for antigo in backups[5:]:
            antigo.unlink(missing_ok=True)

    os.replace(temporario, ARQUIVO_LOCAL)
    return True


def iniciar_monitoramento_base(limpar_cache=None):
    """Consulta ao iniciar e repete semanalmente, sem bloquear o servidor."""
    def monitorar():
        while True:
            try:
                mudou = verificar_base_materiais()
                if mudou and callable(limpar_cache):
                    limpar_cache()
            except Exception as erro:
                # Falha de internet/GitHub não interrompe o painel nem apaga a base local.
                print(f"[BASE MATERIAIS] Atualização não realizada: {erro}")
            time.sleep(INTERVALO_SEGUNDOS)

    Thread(target=monitorar, name="atualizador-base-materiais", daemon=True).start()
