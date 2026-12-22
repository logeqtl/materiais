# -*- coding: utf-8 -*-
import unicodedata
from datetime import datetime

ESTADO = {
    "shrpnt": {"area": "", "dias": "", "cabecalhos": [], "linhas": [], "parciais": [], "saldo_analisado": False},
    "mb52": {"cabecalhos": [], "linhas": [], "raw_rows": []},
    "cn52n": {"cabecalhos": [], "linhas": []},
    "zmm": {"cabecalhos": [], "linhas": []},
    "ajustes_reserva": {"cabecalhos": ["MATERIAL", "DESCRICAO", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "QTD RESERVA", "DEPOSITO", "LOTE", "RECEBEDOR", "PT. DESCARGA", "DT. NECESSIDADE"], "linhas": [], "validacoes": [], "validacao_inicio": 7, "qtd_reserva_ativa": False},
    "base": {"cabecalhos": [], "linhas": []}
}

def texto_seguro(valor):
    if valor is None:
        return ""
    return str(valor).replace("\xa0", " ").strip()

def normalizar_texto(texto):
    s = texto_seguro(texto).upper()
    for ch in ["\xa0", "\r", "\n", "\t"]:
        s = s.replace(ch, " ")
    s = ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')
    while "  " in s:
        s = s.replace("  ", " ")
    return s.strip()

def formatar_valor(val):
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%d/%m/%Y")
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str):
        return " ".join(val.replace("\xa0", " ").strip().split())
    return val

def localizar_coluna(cabecalhos, nome_alvo):
    alvo = normalizar_texto(nome_alvo)
    for idx, col in enumerate(cabecalhos):
        if normalizar_texto(col) == alvo:
            return idx
    return -1
