# -*- coding: utf-8 -*-
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
import os
import sys
import glob
import time
import subprocess
import openpyxl
from flask import Blueprint, jsonify, request
from .estado import ESTADO, texto_seguro, formatar_valor

bp_mb52 = Blueprint('bp_mb52', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_PY = os.path.join(BASE_DIR, "py")
NOME_SCRIPT_MB52 = "mb52.py"
ARG_PYTHON_MB52 = "--mb52-background"
NOME_TEMP_XLSX = "TEMP.xlsx"

def localizar_python_sap():
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidatos = [
        os.path.join(local_app, r"Programs\Python\Python314\python.exe"),
        os.path.join(local_app, r"Programs\Python\Python314\pythonw.exe"),
        r"C:\Python314\python.exe",
        r"C:\Python314\pythonw.exe",
        r"C:\Program Files\Python314\python.exe",
        r"C:\Program Files\Python314\pythonw.exe",
        sys.executable
    ]
    for c in candidatos:
        _verificar_cancelamento()
        if c and os.path.exists(c):
            return c
    return sys.executable

def obter_temp_mais_recente(pasta_downloads):
    arquivos = glob.glob(os.path.join(pasta_downloads, "TEMP_*.xlsx"))
    agora = time.time()
    mais_recente, maior_mtime = "", 0
    for arq in arquivos:
        _verificar_cancelamento()
        try:
            mtime = os.path.getmtime(arq)
            if (agora - mtime) <= 180 and mtime > maior_mtime:
                maior_mtime, mais_recente = mtime, arq
        except OSError:
            pass
    return mais_recente

@bp_mb52.route('/mb52_fiori', methods=['POST'])
def mb52_fiori():
    pasta_downloads = os.path.join(os.environ.get("USERPROFILE", ""), "Downloads")
    arquivo_temp = os.path.join(pasta_downloads, NOME_TEMP_XLSX)
    if not os.path.isdir(pasta_downloads):
        return jsonify({"erro": "PASTA DOWNLOADS NÃO ENCONTRADA."}), 404

    if os.path.exists(arquivo_temp):
        try:
            os.chmod(arquivo_temp, 0o777)
            os.remove(arquivo_temp)
        except Exception:
            return jsonify({"erro": "FECHE O ARQUIVO TEMP.xlsx ANTES DE CONTINUAR."}), 400

    try:
        # Executa a implementação nativa Playwright no MESMO processo Flask.
        # Assim ela usa a instância proprietária do navegador em C:\EDGE;
        # não inicia outro Edge nem cria um segundo gerenciador CDP em subprocesso.
        from .mb52_playwright import executar_mb52_playwright
        resultado = executar_mb52_playwright()
        arquivo_gerado = os.path.abspath(str(resultado.get("arquivo", ""))) if resultado else ""
        arquivo_esperado = os.path.abspath(arquivo_temp)
        if not arquivo_gerado or os.path.normcase(arquivo_gerado) != os.path.normcase(arquivo_esperado):
            return jsonify({
                "erro": ("A AUTOMAÇÃO MB52 NÃO GEROU O ARQUIVO ESPERADO TEMP.xlsx. "
                         f"Esperado: {arquivo_esperado}; recebido: {arquivo_gerado or '(nenhum caminho retornado)'}. "
                         "Consulte log/mb52_playwright.log.")
            }), 500
        if not os.path.isfile(arquivo_temp):
            detalhe = str(resultado.get("log", "")).strip() if resultado else ""
            return jsonify({"erro": "TEMP.xlsx NÃO FOI GERADO. " + detalhe[-1000:]}), 500

        wb = openpyxl.load_workbook(arquivo_temp, data_only=True, read_only=True)
        try:
            rows = wb.worksheets[0].iter_rows(values_only=True)
            header = next(rows, None)
            if not header or len(header) < 9:
                return jsonify({"erro": "RELATÓRIO MB52 VAZIO OU INCOMPLETO."}), 400
            cabecalhos_mb52 = ["CHAVE (D_L)"] + [texto_seguro(c) for c in header]
            linhas_mb52, raw_rows = [], []
            for row in rows:
                _verificar_cancelamento()
                if not any(v is not None and v != "" for v in row):
                    continue
                val_d = texto_seguro(row[0])
                val_l = texto_seguro(row[8])
                chave_c = f"{val_d}_{val_l}" if val_d else ""
                linhas_mb52.append([chave_c] + [formatar_valor(v) for v in row])
                raw_rows.append(row)
        finally:
            wb.close()

        try:
            os.chmod(arquivo_temp, 0o777)
            os.remove(arquivo_temp)
        except Exception:
            pass

        ESTADO["mb52"] = {"cabecalhos": cabecalhos_mb52, "linhas": linhas_mb52, "raw_rows": raw_rows}
        ESTADO["shrpnt"]["saldo_analisado"] = False
        if (request.get_json(silent=True) or {}).get("resumo_apenas"):
            return jsonify({"total": len(linhas_mb52)})
        return jsonify({"cabecalhos": cabecalhos_mb52, "linhas": linhas_mb52, "total": len(linhas_mb52)})

    except Exception as e:
        return jsonify({"erro": f"ERRO NA AUTOMAÇÃO MB52: {str(e)}"}), 500
