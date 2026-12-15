# -*- coding: utf-8 -*-
import os
import sys
import glob
import time
import subprocess
import openpyxl
from flask import Blueprint, jsonify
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
        if c and os.path.exists(c):
            return c
    return sys.executable

def obter_temp_mais_recente(pasta_downloads):
    arquivos = glob.glob(os.path.join(pasta_downloads, "TEMP_*.xlsx"))
    agora = time.time()
    mais_recente, maior_mtime = "", 0
    for arq in arquivos:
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
    arquivo_script = os.path.join(PASTA_PY, NOME_SCRIPT_MB52)

    if not os.path.isdir(pasta_downloads):
        return jsonify({"erro": "PASTA DOWNLOADS NÃO ENCONTRADA."}), 404
    if not os.path.isfile(arquivo_script):
        return jsonify({"erro": f"MB52.PY NÃO ENCONTRADO EM: {arquivo_script}"}), 404

    if os.path.exists(arquivo_temp):
        try:
            os.chmod(arquivo_temp, 0o777)
            os.remove(arquivo_temp)
        except Exception:
            return jsonify({"erro": "FECHE O ARQUIVO TEMP.xlsx ANTES DE CONTINUAR."}), 400

    try:
        proc = subprocess.run(
            [localizar_python_sap(), arquivo_script, ARG_PYTHON_MB52],
            cwd=PASTA_PY,
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

        if not os.path.exists(arquivo_temp):
            alternativo = obter_temp_mais_recente(pasta_downloads)
            if alternativo:
                arquivo_temp = alternativo
            else:
                detalhe = (proc.stderr or proc.stdout or "").strip()
                msg = "TEMP.xlsx NÃO FOI GERADO. VERIFIQUE a pasta log do projeto, arquivo mb52.log."
                if detalhe:
                    msg += f"\nDetalhe: {detalhe[:300]}"
                return jsonify({"erro": msg}), 500

        wb = openpyxl.load_workbook(arquivo_temp, data_only=True, read_only=True)
        ws = wb.worksheets[0]
        todas_linhas = list(ws.iter_rows(values_only=True))
        wb.close()

        if not todas_linhas:
            return jsonify({"erro": "TEMP.xlsx ESTÁ VAZIO."}), 400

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
            os.chmod(arquivo_temp, 0o777)
            os.remove(arquivo_temp)
        except Exception:
            pass

        ESTADO["mb52"] = {"cabecalhos": cabecalhos_mb52, "linhas": linhas_mb52, "raw_rows": raw_rows}
        ESTADO["shrpnt"]["saldo_analisado"] = False
        return jsonify({"cabecalhos": cabecalhos_mb52, "linhas": linhas_mb52, "total": len(linhas_mb52)})

    except Exception as e:
        return jsonify({"erro": f"ERRO NA AUTOMAÇÃO MB52: {str(e)}"}), 500
