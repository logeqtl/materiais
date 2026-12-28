# -*- coding: utf-8 -*-
"""SHRPNT: lote manual, cadastros, envio ao SharePoint e arquivo de apoio do Power Automate."""
from __future__ import annotations

import json
import os
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from threading import Lock

from flask import Blueprint, jsonify, request
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, range_boundaries

from core.estado import (
    ESTADO, formatar_valor, localizar_coluna, localizar_coluna_validou,
    normalizar_texto, texto_seguro,
)
from core.log import get_logger
from core.tasks import iniciar_tarefa

log = get_logger(__name__)

bp_shrpnt = Blueprint("bp_shrpnt", __name__)

BASE_DIR = Path(__file__).resolve().parents[1]
PASTA_JSON = BASE_DIR / "json"
PASTA_ATD = BASE_DIR / "atd"

# =============================================================================
# SHRPNT MANUAL: SELEÇÃO DE ÁREA E INCLUSÃO DE LINHAS
# =============================================================================
CABECALHOS_MANUAIS = {
    "SUBESTAÇÃO": ["PEP", "DESCRICAO OBRA / PEP", "CENTRO WMS", "EMPREITEIRA", "MATERIAL", "DESCRICAO", "UNIDADE", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "VALIDOU?", "AREA"],
    "LD": ["PEP", "DESCRICAO OBRA / PEP", "CENTRO WMS", "EMPREITEIRA", "MATERIAL", "DESCRICAO", "UNIDADE", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "VALIDOU?", "AREA"],
    "AUTOMAÇÃO AT": ["PEP", "DESCRICAO OBRA / PEP", "CENTRO WMS", "EMPREITEIRA", "MATERIAL", "DESCRICAO", "UNIDADE", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "VALIDOU?", "AREA"],
    "MANUTENÇÃO AT": ["PEP", "DESCRICAO OBRA / PEP", "CENTRO WMS", "REGIONAL/ PARCEIRA", "MATERIAL", "DESCRICAO", "UNIDADE", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "VALIDOU?", "AREA"],
    "AUT. REGIONAIS": ["PEP", "DESCRICAO OBRA / PEP", "CENTRO WMS", "REGIONAL/ PARCEIRA", "MATERIAL", "DESCRICAO", "UNIDADE", "QTD SOLICITADA", "RESERVA", "ITEM RESERVA", "VALIDOU?", "AREA"],
}
CAMPOS_INTERNOS = ["QTD ATENDIDA", "STATUS"]

AREA_COLUNA = {
    "SUBESTAÇÃO": "SUBESTACAO",
    "LD": "LINHAS",
    "AUTOMAÇÃO AT": "AUTOMACAO",
    "MANUTENÇÃO AT": "MANUTENÇÃO",
    "AUT. REGIONAIS": "AUTOMAÇÃO",
}


def _linha_inicial(cabecalhos: list[str], area: str) -> list[str]:
    linha = [""] * len(cabecalhos)
    idx_validou = localizar_coluna_validou(cabecalhos)
    if idx_validou >= 0:
        linha[idx_validou] = "NÃO"
    idx_area = localizar_coluna(cabecalhos, "AREA")
    if idx_area >= 0:
        linha[idx_area] = AREA_COLUNA.get(area, "")
    return linha


def carregar_cadastros():
    def ler(nome):
        with open(PASTA_JSON / nome, "r", encoding="utf-8") as arquivo:
            return json.load(arquivo).get("itens", [])
    return {"empreiteiras": ler("empreiteiras.json"), "regionais_parceiras": ler("regionais_parceiras.json")}


@bp_shrpnt.get("/shrpnt/cadastros")
def obter_cadastros():
    try:
        return jsonify(carregar_cadastros())
    except (OSError, ValueError, KeyError) as erro:
        return jsonify(erro=f"NÃO FOI POSSÍVEL LER OS CADASTROS JSON: {erro}"), 500


@bp_shrpnt.post("/shrpnt/selecionar-cadastro")
def selecionar_cadastro_manual():
    req = request.get_json(silent=True) or {}
    dados = ESTADO.get("shrpnt", {})
    try:
        linha_idx = int(req.get("linha"))
    except (TypeError, ValueError):
        return jsonify(erro="LINHA INVÁLIDA."), 400
    if not dados.get("manual") or not 0 <= linha_idx < len(dados.get("linhas", [])):
        return jsonify(erro="LINHA NÃO ENCONTRADA."), 404
    area = dados.get("area", "")
    tipo = "empreiteiras" if area in ("SUBESTAÇÃO", "LD", "AUTOMAÇÃO AT") else "regionais_parceiras"
    chave_nome = "empreiteira" if tipo == "empreiteiras" else "regional_parceira"
    try:
        opcoes = carregar_cadastros()[tipo]
    except Exception as erro:
        return jsonify(erro=f"FALHA AO LER CADASTRO: {erro}"), 500
    valor = str(req.get("valor", "")).replace("\xa0", " ").strip()
    chave_valor = normalizar_texto(valor)
    chave_area = normalizar_texto(area)
    item = next((
        x for x in opcoes
        if normalizar_texto(x.get(chave_nome, "")) == chave_valor
        and any(normalizar_texto(a) == chave_area for a in x.get("areas", []))
    ), None)
    if not item and valor:
        return jsonify(erro="OPÇÃO NÃO PERMITIDA PARA A ÁREA SELECIONADA."), 400
    cab = dados.get("cabecalhos", [])
    idx_nome = localizar_coluna(cab, "EMPREITEIRA" if tipo == "empreiteiras" else "REGIONAL/ PARCEIRA")
    idx_centro = localizar_coluna(cab, "CENTRO WMS")
    if idx_nome < 0 or idx_centro < 0:
        return jsonify(erro="COLUNAS DE CADASTRO NÃO ENCONTRADAS."), 400
    dados["linhas"][linha_idx][idx_nome] = valor
    dados["linhas"][linha_idx][idx_centro] = item.get("centro_wms", "") if item else ""
    # Empreiteira/parceira e centro WMS são campos de cadastro; não entram
    # na fórmula do SALDO LIVRE, portanto preservam a análise e o percentual.
    dados["alterado"] = True
    return jsonify(ok=True, linha=linha_idx, valor=valor, centro_wms=dados["linhas"][linha_idx][idx_centro])


@bp_shrpnt.post("/shrpnt/selecionar-area")
def selecionar_area_manual():
    from api.atendimento import iniciar_lote

    req = request.get_json(silent=True) or {}
    area = normalizar_texto(req.get("area", ""))
    mapa = {normalizar_texto(k): k for k in CABECALHOS_MANUAIS}
    if area not in mapa:
        return jsonify(erro="SELECIONE UMA ÁREA VÁLIDA."), 400
    area = mapa[area]
    cabecalhos = CABECALHOS_MANUAIS[area] + CAMPOS_INTERNOS
    linha_inicial = _linha_inicial(cabecalhos, area)
    dados = {"area": area, "dias": "", "cabecalhos": cabecalhos, "linhas": [linha_inicial],
             "parciais": [False], "validacoes": [[]], "validacao_inicio": -1, "chaves": ["MANUAL:1"],
             "alterado": False, "manual": True, "saldo_analisado": False}
    iniciar_lote(dados)
    ESTADO["shrpnt"].update(manual=True, validacao_inicio=-1, validacoes=[])
    return jsonify(area=area, cabecalhos=cabecalhos, total=0)


@bp_shrpnt.post("/shrpnt/adicionar-linha")
def adicionar_linha_manual():
    dados = ESTADO.get("shrpnt", {})
    if not dados.get("manual") or not dados.get("area"):
        return jsonify(erro="SELECIONE UMA ÁREA ANTES DE ADICIONAR LINHAS."), 400
    cabecalhos = dados.get("cabecalhos", [])
    # A nova linha deve iniciar integralmente vazia.
    linha = _linha_inicial(cabecalhos, dados.get("area", ""))
    dados.setdefault("linhas", []).append(linha)
    dados.setdefault("parciais", []).append(False)
    dados.setdefault("validacoes", []).append([])
    dados.setdefault("chaves", []).append(f"MANUAL:{len(dados['linhas'])}")
    dados["alterado"] = True
    # Nova linha vazia não altera o conjunto de linhas já analisadas.
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(total=len(dados["linhas"]), linha=len(dados["linhas"]) - 1)


@bp_shrpnt.post("/shrpnt/excluir-linhas")
def excluir_linhas_manualmente():
    dados = ESTADO.get("shrpnt", {})
    req = request.get_json(silent=True) or {}
    indices = req.get("linhas")
    linhas = dados.get("linhas", [])
    if not dados.get("manual"):
        return jsonify(erro="A EXCLUSÃO EM MASSA ESTÁ DISPONÍVEL SOMENTE NA PÁGINA VALIDAR."), 400
    if not isinstance(indices, list) or not indices or any(not isinstance(i, int) or isinstance(i, bool) for i in indices):
        return jsonify(erro="NENHUMA LINHA VÁLIDA FOI SELECIONADA."), 400
    indices = sorted(set(indices), reverse=True)
    if any(i < 0 or i >= len(linhas) for i in indices):
        return jsonify(erro="A TABELA FOI ALTERADA. ATUALIZE A GRADE E TENTE NOVAMENTE."), 409
    for i in indices:
        for campo in ("linhas", "chaves", "parciais", "validacoes", "raw_rows"):
            valores = dados.get(campo)
            if isinstance(valores, list) and i < len(valores):
                valores.pop(i)
    dados["saldo_analisado"] = False
    dados["validacao_inicio"] = -1
    dados["alterado"] = True
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(ok=True, excluidas=len(indices), total=len(dados.get("linhas", [])))


@bp_shrpnt.post("/shrpnt/excluir-linha")
def excluir_linha_manual():
    dados = ESTADO.get("shrpnt", {})
    req = request.get_json(silent=True) or {}
    indice = req.get("linha")
    linhas = dados.get("linhas", [])
    if not dados.get("manual"):
        return jsonify(erro="A EXCLUSÃO INDIVIDUAL ESTÁ DISPONÍVEL SOMENTE NA PÁGINA VALIDAR."), 400
    if not isinstance(indice, int) or isinstance(indice, bool) or indice < 0 or indice >= len(linhas):
        return jsonify(erro="A LINHA SELECIONADA NÃO EXISTE MAIS."), 404
    for campo in ("linhas", "chaves", "parciais", "validacoes", "raw_rows"):
        valores = dados.get(campo)
        if isinstance(valores, list) and indice < len(valores):
            valores.pop(indice)
    dados["saldo_analisado"] = False
    dados["validacao_inicio"] = -1
    dados["alterado"] = True
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(ok=True, total=len(dados.get("linhas", [])))


@bp_shrpnt.post("/shrpnt/confirmar-validacao")
def confirmar_validacao_linhas_visiveis():
    """Marca VALIDOU? como SIM nas linhas visíveis, sem recalcular a CN52N."""
    req = request.get_json(silent=True) or {}
    indices = req.get("linhas")
    dados = ESTADO.get("shrpnt", {})
    linhas = dados.get("linhas", [])
    if not isinstance(indices, list) or not indices:
        return jsonify(erro="NENHUMA LINHA VISÍVEL FOI INFORMADA."), 400
    if len(indices) > 5000 or any(
        not isinstance(indice, int) or isinstance(indice, bool)
        for indice in indices
    ):
        return jsonify(erro="LISTA DE LINHAS INVÁLIDA."), 400
    indices_unicos = list(dict.fromkeys(indices))
    if any(indice < 0 or indice >= len(linhas) for indice in indices_unicos):
        return jsonify(erro="A TABELA FOI ALTERADA. ATUALIZE A GRADE E TENTE NOVAMENTE."), 409
    idx_validou = localizar_coluna_validou(dados.get("cabecalhos", []))
    if idx_validou < 0:
        return jsonify(erro="COLUNA VALIDOU? NÃO ENCONTRADA."), 400
    if any(idx_validou >= len(linhas[indice]) for indice in indices_unicos):
        return jsonify(erro="A COLUNA VALIDOU? NÃO ESTÁ DISPONÍVEL EM TODAS AS LINHAS."), 409

    for indice in indices_unicos:
        linhas[indice][idx_validou] = "SIM"
    dados["alterado"] = True
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(ok=True, total=len(indices_unicos), linhas=indices_unicos,
                   coluna=idx_validou, valor="SIM")


@bp_shrpnt.post("/shrpnt/enviar")
def enviar_shrpnt_sharepoint():
    """Dispara automation/shrpnt.py (Playwright) em background; a UI consulta /task/<id>."""
    dados = request.get_json(silent=True) or {}
    linhas = dados.get("linhas")
    if not isinstance(linhas, list) or not linhas:
        return jsonify({"erro": "NÃO HÁ LINHAS VISÍVEIS PARA ENVIAR."}), 400
    largura = len(linhas[0]) if isinstance(linhas[0], list) else 0
    if (len(linhas) > 5000 or not 1 <= largura <= 50
            or any(not isinstance(linha, list) or len(linha) != largura for linha in linhas)):
        return jsonify({"erro": "DADOS INVÁLIDOS. AS LINHAS PRECISAM TER A MESMA QUANTIDADE DE COLUNAS."}), 400

    # Segunda barreira: só permite enviar as linhas recebidas que estejam
    # explicitamente confirmadas como SIM na coluna VALIDOU?. A UI envia
    # somente as linhas visíveis e recorta cada linha de PEP até AREA.
    estado_shrpnt = ESTADO.get("shrpnt", {})
    cabecalhos_shrpnt = estado_shrpnt.get("cabecalhos", [])
    idx_inicio_shrpnt = localizar_coluna(cabecalhos_shrpnt, "PEP")
    idx_validou_shrpnt = localizar_coluna_validou(cabecalhos_shrpnt)
    indice_validou_relativo = idx_validou_shrpnt - idx_inicio_shrpnt
    if idx_inicio_shrpnt < 0 or idx_validou_shrpnt < idx_inicio_shrpnt:
        return jsonify({"erro": "COLUNA VALIDOU? NÃO ENCONTRADA PARA CONFIRMAR O ENVIO."}), 400
    if any(indice_validou_relativo >= len(linha)
           or normalizar_texto(linha[indice_validou_relativo]) != "SIM"
           for linha in linhas):
        return jsonify({"erro": "CONFIRME VALIDAÇÃO DE TODAS AS LINHAS"}), 400

    PASTA_ATD.mkdir(parents=True, exist_ok=True)
    caminho_dados = PASTA_ATD / f"shrpnt_envio_{os.getpid()}_{time.time_ns()}.json"
    try:
        with open(caminho_dados, "w", encoding="utf-8") as arquivo:
            json.dump({"linhas": linhas}, arquivo, ensure_ascii=False)
    except OSError as erro:
        return jsonify({"erro": f"FALHA AO GRAVAR ARQUIVO TEMPORÁRIO: {type(erro).__name__}: {erro}"}), 500

    def finalizar(task):
        try:
            caminho_dados.unlink(missing_ok=True)
        except OSError:
            pass
        if task.status.value == "cancelled":
            return
        if task.resultado is None and task.status.value == "done":
            task.resultado = {}
        if task.status.value == "error":
            detalhe = ""
            try:
                detalhe = (BASE_DIR / "log" / "shrpnt.log").read_text(encoding="utf-8", errors="replace")[-5000:]
            except OSError:
                detalhe = task.erro or "Verifique log/shrpnt.log."
            task.erro = "FALHA NO ENVIO AO SHAREPOINT. " + detalhe
            return
        base = dict(task.resultado or {})
        base.update({"ok": True, "sucesso": True, "total": len(linhas),
                     "linhas_enviadas": len(linhas), "mensagem": "ENVIO CONCLUÍDO."})
        task.resultado = base

    try:
        task_id = iniciar_tarefa("automation/shrpnt.py", ["--arquivo", str(caminho_dados)], finalizador=finalizar)
    except Exception as erro:
        try:
            caminho_dados.unlink(missing_ok=True)
        except OSError:
            pass
        return jsonify({"erro": f"FALHA AO INICIAR shrpnt.py: {type(erro).__name__}: {erro}"}), 500
    return jsonify({"task_id": task_id, "status": "pending", "total": len(linhas)}), 202


# =============================================================================
# ATUALIZAÇÃO DO ARQUIVO DE APOIO DO POWER AUTOMATE (SHRPNT)
# =============================================================================
ARQUIVO_ATUALIZAR = "ATUALIZAR_SE_LD_AUT.xlsx"
_LOCK_ATUALIZAR_ONEDRIVE = Lock()


def _chave_cabecalho_export(valor):
    return "".join(ch for ch in normalizar_texto(valor) if ch.isalnum())


def _indice_campo_export(cabecalhos, aliases):
    # Mantém a PRIMEIRA ocorrência: SHRPNT também recebe um segundo STATUS
    # das validações CN52N, mas o destino Power Automate usa o STATUS original.
    mapa = {}
    for i, nome in enumerate(cabecalhos):
        mapa.setdefault(_chave_cabecalho_export(nome), i)
    for alias in aliases:
        indice = mapa.get(_chave_cabecalho_export(alias))
        if indice is not None:
            return indice
    return -1


def montar_matriz_atualizacao(area, cabecalhos, linhas, indices_visiveis):
    """Monta a exportação com os mesmos campos definidos nas macros VBA."""
    area_normalizada = _chave_cabecalho_export(area)
    if area_normalizada in {"SUBESTACAO", "LD", "AUTAT"}:
        aba_destino = "ATUALIZAR"
        tabela_destino = "tab_atualizar_se_ld_aut"
        campos = [
            ("ID", ("ID", "ID SHAREPOINT")),
            ("STATUS", ("STATUS",)),
            ("QTD ATENDIDA", ("QTD ATENDIDA", "QUANTIDADE ATENDIDA", "QTD. ATENDIDA")),
            ("DOC ATENDIMENTO", ("DOC ATENDIMENTO", "DOC. ATENDIMENTO", "DOCUMENTO ATENDIMENTO")),
            ("OBS", ("OBS", "OBS.", "OBSERVACAO", "OBSERVACOES", "OBSERVACAO ATENDIMENTO")),
        ]
    elif area_normalizada in {"MANUTENCAOAT", "AUTREGIONAIS"}:
        aba_destino = "MANUT_AT"
        tabela_destino = "tab_atualizar_manut"
        campos = [
            ("ID", ("ID", "ID SHAREPOINT")),
            ("STATUS", ("STATUS",)),
            ("QTD ATENDIDA", ("QTD ATENDIDA", "QUANTIDADE ATENDIDA", "QTD. ATENDIDA")),
            ("OBS", ("OBS", "OBS.", "OBSERVACAO", "OBSERVACOES", "OBSERVACAO ATENDIMENTO")),
        ]
    else:
        raise ValueError(f"ÁREA NÃO SUPORTADA PARA ATUALIZAÇÃO: {area or 'NÃO DEFINIDA'}.")

    indices = {}
    faltantes = []
    for nome, aliases in campos:
        indice = _indice_campo_export(cabecalhos, aliases)
        indices[nome] = indice
        if indice < 0:
            faltantes.append(nome)
    if faltantes:
        raise ValueError(
            "COLUNAS NÃO ENCONTRADAS EM VALIDAR: " + ", ".join(faltantes)
            + " | CABEÇALHOS DISPONÍVEIS: " + " ; ".join(texto_seguro(c) for c in cabecalhos)
        )

    ordem = [indices[nome] for nome, _ in campos]
    if len(set(ordem)) != len(ordem):
        detalhe = ", ".join(f"{nome}={indices[nome]}:{cabecalhos[indices[nome]]}" for nome, _ in campos)
        raise ValueError("DOIS CAMPOS DO DESTINO APONTAM PARA A MESMA COLUNA DE VALIDAR: " + detalhe)

    if not isinstance(indices_visiveis, list):
        raise ValueError("A LISTA DE LINHAS VISÍVEIS NÃO FOI INFORMADA.")

    saida, vistos, referencias = [], set(), []
    for item in indices_visiveis:
        if isinstance(item, bool):
            continue
        try:
            indice_linha = int(item)
        except (TypeError, ValueError):
            continue
        if indice_linha in vistos:
            continue
        vistos.add(indice_linha)
        if indice_linha < 0 or indice_linha >= len(linhas):
            raise ValueError("A SELEÇÃO CONTÉM UMA LINHA FORA DA TABELA VALIDAR.")

        origem = linhas[indice_linha]
        registro = {
            nome: (formatar_valor(origem[indice]) if indice < len(origem) else "")
            for (nome, _), indice in zip(campos, ordem)
        }
        registro = {k: ("" if v is None else v) for k, v in registro.items()}
        if not any(v not in (None, "") for v in registro.values()):
            continue

        id_valor = registro["ID"]
        if id_valor in (None, "") or not str(id_valor).strip().isdigit():
            raise ValueError(f"ID INVÁLIDO NA LINHA VISÍVEL {indice_linha + 1}; EXPORTAÇÃO CANCELADA.")
        referencias.append({"linha": indice_linha + 1, "id": str(id_valor), "status": str(registro["STATUS"])})
        saida.append([registro[nome] for nome, _ in campos])

    if not saida:
        raise ValueError("NENHUM REGISTRO VÁLIDO NAS LINHAS VISÍVEIS.")

    return {
        "aba": aba_destino,
        "tabela": tabela_destino,
        "campos": [nome for nome, _ in campos],
        "indices_origem": indices,
        "linhas": saida,
        "referencias": referencias,
    }


def _localizar_arquivo_atualizar():
    """Prioriza o arquivo apontado pelo VBA; usa o OneDrive detectado como fallback."""
    caminho_vba = r"C:\Users\T39545\OneDrive - IMC Saste\LOGÍSTICA\AUTOMACAO\ATUALIZAR_SE_LD_AUT.xlsx"
    if os.path.isfile(caminho_vba):
        return os.path.normpath(caminho_vba)

    relativo = os.path.join("LOGÍSTICA", "AUTOMACAO", ARQUIVO_ATUALIZAR)
    raizes = [
        os.environ.get("OneDriveCommercial", ""),
        os.environ.get("OneDrive", ""),
        os.path.join(os.path.expanduser("~"), "OneDrive - IMC Saste"),
    ]
    vistos = set()
    tentativas = [caminho_vba]
    for raiz in raizes:
        if not raiz:
            continue
        caminho = os.path.normpath(os.path.join(raiz, relativo))
        chave = os.path.normcase(caminho)
        if chave in vistos:
            continue
        vistos.add(chave)
        tentativas.append(caminho)
        if os.path.isfile(caminho):
            return caminho

    raise FileNotFoundError(
        "ARQUIVO EXATO DO VBA NÃO ENCONTRADO NO ONEDRIVE. "
        "VERIFIQUE A SINCRONIZAÇÃO DA PASTA LOGÍSTICA/AUTOMACAO.\n" + "\n".join(tentativas)
    )


def _normalizar_valor_verificacao(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


VERSAO_ATUALIZACAO_ONEDRIVE = "2026-12-23-V2-OPENPYXL-01"


def _pastas_log_atualizacao():
    return [str(BASE_DIR / "log")]


def _registrar_atualizacao(caminho, mensagem):
    """Registra os diagnósticos na pasta log do projeto."""
    erros = []
    linha = f"\n[{datetime.now():%d/%m/%Y %H:%M:%S}] {caminho} | {mensagem}\n"
    for pasta_log in _pastas_log_atualizacao():
        try:
            os.makedirs(pasta_log, exist_ok=True)
            arquivo_log = os.path.join(pasta_log, "atualizar_onedrive.log")
            with open(arquivo_log, "a", encoding="utf-8", buffering=1) as log_file:
                log_file.write(linha)
                log_file.flush()
            return os.path.abspath(arquivo_log)
        except Exception as erro:
            erros.append(f"{pasta_log}: {type(erro).__name__}: {erro}")
    raise OSError("NÃO FOI POSSÍVEL CRIAR atualizar_onedrive.log. " + " | ".join(erros))


def _log_seguro(caminho, mensagem):
    try:
        return _registrar_atualizacao(caminho, mensagem), ""
    except Exception as erro:
        return "", f"{type(erro).__name__}: {erro}"


def _celulas_iguais(esperado, obtido):
    return _normalizar_valor_verificacao(obtido) == _normalizar_valor_verificacao(esperado)


def gravar_matriz_onedrive(caminho, aba, tabela_nome, matriz):
    """Grava a matriz na Tabela indicada usando openpyxl, com salvamento atômico e conferência."""
    esperados = (
        ["ID", "STATUS", "QTD ATENDIDA", "DOC ATENDIMENTO", "OBS."]
        if aba == "ATUALIZAR" else
        ["ID", "STATUS", "QTD ATENDIDA", "OBS."]
    )
    if not matriz or not isinstance(matriz, list):
        raise RuntimeError("A MATRIZ DE ATUALIZAÇÃO ESTÁ VAZIA OU INVÁLIDA.")
    qtd_colunas = len(esperados)
    if any(not isinstance(linha, (list, tuple)) or len(linha) != qtd_colunas for linha in matriz):
        raise RuntimeError(f"MATRIZ INVÁLIDA: A TABELA EXIGE {qtd_colunas} COLUNAS EM TODAS AS LINHAS.")

    temporario = None
    try:
        wb = load_workbook(caminho, read_only=False, data_only=False)
    except PermissionError as erro:
        _registrar_atualizacao(caminho, f"ERRO | ABA={aba} | ARQUIVO BLOQUEADO | {erro}")
        raise RuntimeError(
            "O ARQUIVO ESTÁ ABERTO OU BLOQUEADO POR OUTRA INSTÂNCIA DO EXCEL. FECHE-O E TENTE NOVAMENTE."
        ) from erro
    except Exception as erro:
        _registrar_atualizacao(caminho, f"ERRO | ABA={aba} | TABELA={tabela_nome} | {type(erro).__name__}: {erro}")
        raise

    try:
        if aba not in wb.sheetnames:
            raise RuntimeError(f"ABA '{aba}' NÃO ENCONTRADA EM {caminho}.")
        ws = wb[aba]
        if tabela_nome not in ws.tables:
            raise RuntimeError(f"TABELA '{tabela_nome}' NÃO ENCONTRADA NA ABA '{aba}'.")
        tabela = ws.tables[tabela_nome]

        min_col, min_row, max_col, max_row = range_boundaries(tabela.ref)
        if max_col - min_col + 1 != qtd_colunas:
            raise RuntimeError(
                f"A TABELA '{tabela_nome}' POSSUI {max_col - min_col + 1} COLUNAS; ESPERADO: {qtd_colunas}."
            )
        cab_destino = [texto_seguro(ws.cell(row=min_row, column=min_col + j).value) for j in range(qtd_colunas)]
        if [_chave_cabecalho_export(v) for v in cab_destino] != [_chave_cabecalho_export(v) for v in esperados]:
            raise RuntimeError(
                f"CABEÇALHOS DA TABELA '{tabela_nome}' NÃO CORRESPONDEM AO MAPEAMENTO. "
                f"ENCONTRADO: {cab_destino}; ESPERADO: {esperados}."
            )

        primeira_linha = min_row + 1
        ultima_linha_dados = primeira_linha + len(matriz) - 1
        ultima_linha_limpar = max(max_row, ultima_linha_dados)
        # Replica a macro: limpa valores antigos na área de dados, mantendo
        # o ListObject, a formatação, o cabeçalho e os filtros.
        for numero_linha in range(primeira_linha, ultima_linha_limpar + 1):
            for desloc in range(qtd_colunas):
                ws.cell(row=numero_linha, column=min_col + desloc).value = None
        for i, valores in enumerate(matriz):
            for j, valor in enumerate(valores):
                ws.cell(row=primeira_linha + i, column=min_col + j).value = valor

        if ultima_linha_dados > max_row:
            tabela.ref = (
                f"{get_column_letter(min_col)}{min_row}:"
                f"{get_column_letter(max_col)}{ultima_linha_dados}"
            )

        divergencias = []
        for i, valores in enumerate(matriz):
            for j, valor in enumerate(valores):
                if not _celulas_iguais(valor, ws.cell(row=primeira_linha + i, column=min_col + j).value):
                    divergencias.append(f"{get_column_letter(min_col + j)}{primeira_linha + i}")
                    if len(divergencias) >= 8:
                        break
            if len(divergencias) >= 8:
                break
        if divergencias:
            raise RuntimeError("A CONFERÊNCIA PRÉ-GRAVAÇÃO ENCONTROU DIFERENÇAS: " + ", ".join(divergencias))

        pasta = os.path.dirname(os.path.abspath(caminho)) or "."
        with tempfile.NamedTemporaryFile(prefix=".atualizar_", suffix=".xlsx", dir=pasta, delete=False) as tmp:
            temporario = Path(tmp.name)
        wb.save(temporario)

        # Confere o arquivo salvo reabrindo-o antes de substituir o original.
        verificacao = load_workbook(temporario, read_only=True, data_only=True)
        try:
            ws_v = verificacao[aba]
            divergencias = []
            for i, row in enumerate(ws_v.iter_rows(
                min_row=primeira_linha, max_row=ultima_linha_dados,
                min_col=min_col, max_col=max_col, values_only=True
            )):
                for j, obtido in enumerate(row):
                    if not _celulas_iguais(matriz[i][j], obtido):
                        divergencias.append(f"{get_column_letter(min_col + j)}{primeira_linha + i}")
                        if len(divergencias) >= 8:
                            break
                if len(divergencias) >= 8:
                    break
        finally:
            verificacao.close()
        if divergencias:
            raise RuntimeError("A CONFERÊNCIA PÓS-GRAVAÇÃO ENCONTROU DIFERENÇAS: " + ", ".join(divergencias))

        wb.close()
        wb = None
        os.replace(temporario, caminho)
        temporario = None

        intervalo = (
            f"{get_column_letter(min_col)}{primeira_linha}:"
            f"{get_column_letter(max_col)}{ultima_linha_dados}"
        )
        _registrar_atualizacao(
            caminho,
            f"OK | ABA={aba} | TABELA={tabela_nome} | INTERVALO={intervalo} | REGISTROS={len(matriz)} "
            f"| COLUNAS={qtd_colunas} | CONFERENCIA=OK | SALVO=SIM | PRIMEIRA_LINHA={matriz[0]!r}",
        )
        return {
            "tabela": tabela_nome,
            "registros": len(matriz),
            "caminho": caminho,
            "intervalo": intervalo,
            "cabecalhos": cab_destino,
            "conferido": True,
            "salvo": True,
        }
    except Exception as erro:
        _registrar_atualizacao(caminho, f"ERRO | ABA={aba} | TABELA={tabela_nome} | {type(erro).__name__}: {erro}")
        raise
    finally:
        try:
            if wb is not None:
                wb.close()
        except Exception:
            pass
        if temporario is not None:
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass


@bp_shrpnt.route("/diagnostico_onedrive", methods=["GET"])
def diagnostico_onedrive():
    """Confirma qual módulo está ativo e onde o log será gravado."""
    log_path, log_error = _log_seguro(
        "DIAGNOSTICO",
        f"ENDPOINT_DIAGNOSTICO | BUILD={VERSAO_ATUALIZACAO_ONEDRIVE} | ARQUIVO={os.path.abspath(__file__)}",
    )
    estado = ESTADO.get("shrpnt") or {}
    return jsonify({
        "build": VERSAO_ATUALIZACAO_ONEDRIVE,
        "modulo": os.path.abspath(__file__),
        "area": texto_seguro(estado.get("area", "")),
        "total_linhas": len(estado.get("linhas") or []),
        "log": log_path,
        "erro_log": log_error,
    })


@bp_shrpnt.route("/atualizar_onedrive", methods=["POST"])
def atualizar_onedrive():
    """Atualiza a planilha de apoio usada pelo fluxo manual do Power Automate."""
    log_path, log_error = _log_seguro(
        "REQUISICAO",
        f"ROTA_ATUALIZAR_ONEDRIVE_ACIONADA | BUILD={VERSAO_ATUALIZACAO_ONEDRIVE} | MODULO={os.path.abspath(__file__)}",
    )
    try:
        dados = request.get_json(silent=True) or {}
        estado = ESTADO.get("shrpnt") or {}
        area = texto_seguro(estado.get("area", ""))
        cabecalhos = estado.get("cabecalhos") or []
        linhas = estado.get("linhas") or []
        indices_enviados = dados.get("linhas_visiveis")

        log_segundo, erro2 = _log_seguro(
            "REQUISICAO",
            f"AREA={area!r} | TOTAL_LINHAS_ESTADO={len(linhas)} | CABECALHOS={cabecalhos!r} | "
            f"INDICES_VISIVEIS={indices_enviados!r} | BUILD={VERSAO_ATUALIZACAO_ONEDRIVE}",
        )
        log_path = log_segundo or log_path
        log_error = log_error or erro2

        if not area or not linhas:
            mensagem = "IMPORTE OS DADOS DO SHAREPOINT ANTES DE ATUALIZAR O ARQUIVO."
            _log_seguro("VALIDACAO", f"ERRO | {mensagem} | AREA={area!r} | LINHAS={len(linhas)}")
            return jsonify({"erro": mensagem, "log": log_path, "build": VERSAO_ATUALIZACAO_ONEDRIVE}), 400

        if not _LOCK_ATUALIZAR_ONEDRIVE.acquire(blocking=False):
            mensagem = "A ATUALIZAÇÃO DO ARQUIVO JÁ ESTÁ EM EXECUÇÃO."
            _log_seguro("VALIDACAO", f"ERRO | {mensagem}")
            return jsonify({"erro": mensagem, "log": log_path, "build": VERSAO_ATUALIZACAO_ONEDRIVE}), 409

        try:
            _log_seguro("ETAPA", "MONTANDO_MATRIZ")
            exportacao = montar_matriz_atualizacao(area, cabecalhos, linhas, indices_enviados)
            log_segundo, erro2 = _log_seguro(
                "MATRIZ",
                f"AREA={area} | ABA={exportacao['aba']} | TABELA={exportacao['tabela']} | "
                f"CAMPOS={exportacao['campos']} | INDICES_ORIGEM={exportacao['indices_origem']} | "
                f"TOTAL={len(exportacao['linhas'])} | PRIMEIRAS_3_LINHAS={exportacao['linhas'][:3]!r}",
            )
            log_path = log_segundo or log_path
            log_error = log_error or erro2

            _log_seguro("ETAPA", "LOCALIZANDO_ARQUIVO_DESTINO")
            caminho = _localizar_arquivo_atualizar()
            _log_seguro("ARQUIVO", f"CAMINHO_RESOLVIDO={caminho}")

            mapeamento = {
                nome: {"indice": indice, "cabecalho": texto_seguro(cabecalhos[indice])}
                for nome, indice in exportacao["indices_origem"].items()
            }
            _log_seguro(
                "ETAPA",
                f"INICIANDO_GRAVACAO | ABA={exportacao['aba']} | TABELA={exportacao['tabela']} | "
                f"REGISTROS={len(exportacao['linhas'])}",
            )
            gravacao = gravar_matriz_onedrive(caminho, exportacao["aba"], exportacao["tabela"], exportacao["linhas"])
            log_segundo, erro2 = _log_seguro(
                "CONCLUSAO",
                f"OK | ABA={exportacao['aba']} | TABELA={exportacao['tabela']} | "
                f"INTERVALO={gravacao['intervalo']} | REGISTROS={len(exportacao['linhas'])} | "
                f"AMOSTRA={exportacao['linhas'][:3]!r} | SALVO={gravacao['salvo']} | CONFERIDO={gravacao['conferido']}",
            )
            log_path = log_segundo or log_path
            log_error = log_error or erro2

            return jsonify({
                "ok": True,
                "build": VERSAO_ATUALIZACAO_ONEDRIVE,
                "modulo": os.path.abspath(__file__),
                "area": area,
                "aba": exportacao["aba"],
                "tabela": exportacao["tabela"],
                "total": len(exportacao["linhas"]),
                "colunas": exportacao["campos"],
                "mapeamento": mapeamento,
                "amostra": exportacao["linhas"][:3],
                "intervalo": gravacao["intervalo"],
                "conferido": gravacao["conferido"],
                "salvo": gravacao["salvo"],
                "arquivo": ARQUIVO_ATUALIZAR,
                "caminho": caminho,
                "log": log_path,
                "erro_log": log_error,
                "mensagem": "ARQUIVO ATUALIZADO, CONFERIDO E SALVO NO ONEDRIVE. EXECUTE O FLUXO MANUAL NO POWER AUTOMATE.",
            })
        finally:
            _LOCK_ATUALIZAR_ONEDRIVE.release()

    except Exception as erro:
        mensagem = f"{type(erro).__name__}: {erro}"
        log_segundo, erro2 = _log_seguro("ERRO", mensagem + "\n" + traceback.format_exc())
        log_path = log_segundo or log_path
        log_error = log_error or erro2
        return jsonify({
            "erro": f"FALHA AO ATUALIZAR O ARQUIVO DO ONEDRIVE: {mensagem}",
            "build": VERSAO_ATUALIZACAO_ONEDRIVE,
            "modulo": os.path.abspath(__file__),
            "log": log_path,
            "erro_log": log_error,
        }), 500
