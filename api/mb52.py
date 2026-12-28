# -*- coding: utf-8 -*-
"""MB52: extração dos saldos SAP via Playwright (assíncrona) e consulta ZMM."""
from __future__ import annotations

import os
import re
from pathlib import Path

import openpyxl
from flask import Blueprint, jsonify

from automation.playwright_base import _downloads_dir
from core.estado import ESTADO, formatar_valor, normalizar_texto, texto_seguro
from core.log import get_logger
from core.tasks import TaskStatus, iniciar_tarefa

bp_mb52 = Blueprint("bp_mb52", __name__)
log = get_logger(__name__)

BASE_DIR = Path(__file__).resolve().parents[1]
NOME_TEMP_XLSX = "TEMP.xlsx"


def coletar_materiais():
    """Materiais únicos da coluna MATERIAL da página VALIDAR (em memória)."""
    dados = ESTADO["shrpnt"]
    cabecalhos = dados.get("cabecalhos", [])
    indice = next(
        (
            i
            for i, nome in enumerate(cabecalhos)
            if re.sub(r"[^A-Z0-9]", "", normalizar_texto(nome)) == "MATERIAL"
        ),
        None,
    )
    if indice is None:
        raise ValueError("COLUNA 'MATERIAL' NÃO ENCONTRADA NA PÁGINA VALIDAR.")
    unicos = {}
    for linha in dados.get("linhas", []):
        valor = texto_seguro(linha[indice]) if indice < len(linha) else ""
        if valor:
            unicos.setdefault(valor.casefold(), valor)
    return list(unicos.values())


def _detalhar_erro_mb52(mensagem_base):
    mensagem = f"ERRO NA AUTOMAÇÃO MB52: {mensagem_base}"
    try:
        detalhe = (BASE_DIR / "log" / "mb52.log").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        detalhe = ""
    if detalhe:
        mensagem += "\n\nLOG MB52:\n" + detalhe[-3500:]
    return mensagem


@bp_mb52.route("/mb52_fiori", methods=["POST"])
def mb52_fiori():
    """Dispara automation/mb52.py em background; a UI consulta /task/<id>."""
    downloads = _downloads_dir()
    if not downloads.is_dir():
        return jsonify({"erro": "PASTA DOWNLOADS NÃO ENCONTRADA."}), 404

    arquivo_temp = downloads / NOME_TEMP_XLSX
    if arquivo_temp.exists():
        try:
            os.chmod(arquivo_temp, 0o777)
            arquivo_temp.unlink()
        except Exception:
            return jsonify({"erro": "FECHE O ARQUIVO TEMP.xlsx ANTES DE CONTINUAR."}), 400

    def finalizar(task):
        try:
            if task.status == TaskStatus.CANCELLED:
                log.info("MB52: automação cancelada pelo usuário.")
                return
            if task.status == TaskStatus.ERROR:
                task.erro = _detalhar_erro_mb52(task.erro or "Falha na automação.")
                return

            resultado_automacao = task.resultado if isinstance(task.resultado, dict) else {}
            arquivo_gerado = texto_seguro(resultado_automacao.get("arquivo"))
            arquivo = Path(arquivo_gerado) if arquivo_gerado else arquivo_temp
            if not arquivo.is_file():
                raise FileNotFoundError(
                    "A AUTOMAÇÃO MB52 NÃO GEROU O ARQUIVO ESPERADO TEMP.xlsx. "
                    f"Esperado: {arquivo}. Consulte log/mb52.log."
                )

            wb = openpyxl.load_workbook(arquivo, data_only=True, read_only=True)
            try:
                ws = wb.worksheets[0]
                todas_linhas = list(ws.iter_rows(values_only=True))
            finally:
                wb.close()

            if not todas_linhas:
                raise ValueError("TEMP.xlsx ESTÁ VAZIO.")

            cabecalhos_mb52 = ["CHAVE (D_L)"] + [texto_seguro(c) for c in todas_linhas[0]]
            linhas_mb52, raw_rows = [], []

            for row in todas_linhas[1:]:
                row_list = list(row)
                if not any(row_list):
                    continue
                val_d = texto_seguro(row_list[0]) if len(row_list) > 0 else ""
                val_l = texto_seguro(row_list[8]) if len(row_list) > 8 else ""
                chave_c = f"{val_d}_{val_l}" if val_d else ""
                linhas_mb52.append([chave_c] + [formatar_valor(v) for v in row_list])
                raw_rows.append(row_list)

            try:
                os.chmod(arquivo, 0o777)
                arquivo.unlink()
            except Exception:
                pass

            ESTADO["mb52"] = {
                "cabecalhos": cabecalhos_mb52,
                "linhas": linhas_mb52,
                "raw_rows": raw_rows,
            }
            ESTADO["shrpnt"]["saldo_analisado"] = False
            task.resultado = {
                "ok": True,
                "cabecalhos": cabecalhos_mb52,
                "linhas": linhas_mb52,
                "total": len(linhas_mb52),
            }
        except Exception as erro:
            task.status = TaskStatus.ERROR
            task.erro = _detalhar_erro_mb52(f"{type(erro).__name__}: {erro}")
            task.mensagem = "Erro"
            log.exception("MB52: falha no pós-processamento")

    if not ESTADO["shrpnt"].get("linhas"):
        return jsonify({"erro": "SELECIONE A ÁREA E PREENCHA AS LINHAS ANTES DE EXECUTAR A MB52."}), 400

    try:
        materiais = coletar_materiais()
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400
    if not materiais:
        return jsonify({"erro": "NENHUM MATERIAL ENCONTRADO NA COLUNA 'MATERIAL' DA PÁGINA VALIDAR."}), 400

    try:
        task_id = iniciar_tarefa(
            "automation/mb52.py",
            ["--materiais", ",".join(str(m) for m in materiais)],
            finalizador=finalizar,
        )
    except Exception as erro:
        return jsonify({"erro": _detalhar_erro_mb52(f"{type(erro).__name__}: {erro}")}), 500

    return jsonify({
        "task_id": task_id,
        "status": "pending",
        "materiais": len(materiais),
        "mensagem": "MB52 iniciada. Aguarde a conclusão.",
    }), 202


@bp_mb52.route("/dados_zmm", methods=["GET"])
def obter_dados_zmm():
    return jsonify(ESTADO["zmm"])
