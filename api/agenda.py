# -*- coding: utf-8 -*-
"""Leitura central da agenda editável usada pela interface e pelo SHRPNT."""
from __future__ import annotations

import json
from pathlib import Path

from core.estado import normalizar_texto

RAIZ = Path(__file__).resolve().parents[1]
ARQUIVO_AGENDA = RAIZ / "json" / "agenda_atendimento.json"


def carregar_agenda():
    """Lê o JSON em disco a cada chamada para dispensar reinício do servidor."""
    try:
        with open(ARQUIVO_AGENDA, "r", encoding="utf-8-sig") as arquivo:
            dados = json.load(arquivo)
    except FileNotFoundError as erro:
        raise FileNotFoundError(
            f"ARQUIVO agenda_atendimento.json NÃO ENCONTRADO EM: {ARQUIVO_AGENDA}"
        ) from erro
    except json.JSONDecodeError as erro:
        raise ValueError(
            f"JSON DA AGENDA INVÁLIDO (LINHA {erro.lineno}, COLUNA {erro.colno}): {erro.msg}"
        ) from erro

    if not isinstance(dados, dict) or not isinstance(dados.get("dias"), list):
        raise ValueError("FORMATO INVÁLIDO: O JSON PRECISA CONTER UMA LISTA 'dias'.")

    for dia in dados["dias"]:
        if not isinstance(dia, dict) or not str(dia.get("codigo", "")).strip():
            raise ValueError("CADA DIA PRECISA SER UM OBJETO COM O CAMPO 'codigo'.")
        if not isinstance(dia.get("areas", []), list):
            raise ValueError(f"O CAMPO 'areas' DO DIA {dia.get('codigo')} PRECISA SER UMA LISTA.")
        for area in dia.get("areas", []):
            if not isinstance(area, dict) or not str(area.get("area", "")).strip():
                raise ValueError(f"CADA ÁREA DO DIA {dia.get('codigo')} PRECISA TER O CAMPO 'area'.")
            if not isinstance(area.get("itens", []), list):
                raise ValueError(f"O CAMPO 'itens' DA ÁREA {area.get('area')} PRECISA SER UMA LISTA.")
    return dados


def obter_itens_agenda(area, dias):
    """Retorna os parceiros configurados para uma área nos dias selecionados."""
    dias_selecionados = {
        str(dia).strip().upper()
        for dia in str(dias or "").split(";")
        if str(dia).strip()
    }
    area_alvo = normalizar_texto(area)
    itens: list[str] = []

    if not dias_selecionados or "TODOS" in dias_selecionados:
        return itens

    dados = carregar_agenda()
    for dia in dados["dias"]:
        if str(dia.get("codigo", "")).strip().upper() not in dias_selecionados:
            continue
        for bloco in dia.get("areas", []):
            if normalizar_texto(bloco.get("area", "")) != area_alvo:
                continue
            valores = bloco.get("itens", [])
            if not isinstance(valores, list):
                raise ValueError(
                    f"A LISTA 'itens' DA ÁREA {bloco.get('area', area)} PRECISA SER UMA LISTA."
                )
            for valor in valores:
                texto = str(valor).strip()
                if texto and texto not in itens:
                    itens.append(texto)
    return itens
