# -*- coding: utf-8 -*-
"""AJUSTES RESERVA, edição de células,Base e agenda (rotas portadas do servidor V1)."""
from __future__ import annotations

import csv
import json
import os
import tempfile
import time
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, jsonify, request, send_from_directory

from api.agenda import ARQUIVO_AGENDA, carregar_agenda
from core.config import get
from core.estado import ESTADO, normalizar_texto, texto_seguro
from core.log import get_logger
from core.tasks import TaskStatus, iniciar_tarefa

bp_ajustes = Blueprint("bp_ajustes", __name__)
log = get_logger(__name__)

RAIZ = Path(__file__).resolve().parents[1]
PASTA_DADOS = RAIZ / "dados"
ARQUIVO_MATERIAIS = PASTA_DADOS / "materiais.csv"
ARQUIVO_AJUSTES_RELATIVO = str(
    get("transactions.ZPS0001.arquivo_padrao", "dados/ajustes.xls")
).replace("\\", "/").strip("/")
ARQUIVO_AJUSTES = RAIZ / ARQUIVO_AJUSTES_RELATIVO
PASTA_IMAGENS = RAIZ / "img"

CABECALHOS_AJUSTES = [
    "MATERIAL", "DESCRICAO", "QTD SOLICITADA", "RESERVA",
    "ITEM RESERVA", "QTD RESERVA", "DEPOSITO", "LOTE",
    "RECEBEDOR", "PT DESCARGA", "DT NECESSIDADE",
]

CABECALHOS_ESPERADOS = (
    "NUMERORESERVA",
    "ITEMRESERVA",
    "QUANTIDADE",
    "DEPOSITO",
    "LOTE",
    "RECEBEDOR",
    "PONTODEDESCARGA",
    "DATADANECESSIDADE",
)

AREA_PARA_COLUNA = {
    "SUBESTAÇÃO": "SUBESTACAO",
    "LD": "LINHAS",
    "AUTOMAÇÃO AT": "AUTOMACAO",
    "MANUTENÇÃO AT": "MANUTENÇÃO",
    "AUT. REGIONAIS": "AUTOMAÇÃO",
}


# =============================================================================
# CATÁLOGO DE MATERIAIS (preenchimento automático de DESCRICAO/UNIDADE)
# =============================================================================

@lru_cache(maxsize=1)
def _carregar_materiais():
    """Carrega o catálogo CSV uma única vez por execução do servidor."""
    catalogo = {}
    with open(ARQUIVO_MATERIAIS, "r", encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")
        for item in leitor:
            codigo = str(item.get("MATERIAL", "")).strip()
            if codigo:
                catalogo[codigo] = {
                    "descricao": str(item.get("DESCRICAO", "") or "").strip(),
                    # O catálogo atual usa UNID; versões anteriores podem usar UNID.
                    "unidade": str(
                        item.get("UNID", "") or
                        item.get("UNID.", "") or
                        item.get("UNIDADE", "") or
                        item.get("UNID. MEDIDA", "")
                    ).strip(),
                }
    return catalogo


def _preencher_material(estado, linha_idx):
    cab = estado.get("cabecalhos", [])
    linha = estado.get("linhas", [])[linha_idx]
    indices = {str(nome).strip().upper(): i for i, nome in enumerate(cab)}
    idx_material = indices.get("MATERIAL", -1)
    idx_descricao = indices.get("DESCRICAO", -1)
    idx_unidade = indices.get("UNIDADE", -1)
    if min(idx_material, idx_descricao, idx_unidade) < 0:
        return
    codigo = str(linha[idx_material] or "").strip()
    item = _carregar_materiais().get(codigo, {}) if codigo else {}
    linha[idx_descricao] = item.get("descricao", "")
    linha[idx_unidade] = item.get("unidade", "")


def _preencher_area_linha(estado, linha_idx):
    cab = estado.get("cabecalhos", [])
    idx_area = next((i for i, nome in enumerate(cab) if str(nome).strip().upper() == "AREA"), -1)
    if idx_area >= 0:
        area = estado.get("area", "")
        estado["linhas"][linha_idx][idx_area] = AREA_PARA_COLUNA.get(area, "")


def _coluna_afeta_calculo_saldo(nome):
    """Campos de entrada efetivamente usados pelo cálculo SALDO LIVRE."""
    chave = "".join(ch for ch in normalizar_texto(nome) if ch.isalnum())
    return chave in {
        "PEP", "ELEMENTOPEP", "MATERIAL",
        "QTDSOLICITADA", "QUANTIDADESOLICITADA",
        "QTDNECESSARIA", "QUANTIDADENECESSARIA",
    }


def _recalcular_validacoes_edicao(modulo, estado, invalidar_saldo=True):
    if modulo == "SHRPNT" and invalidar_saldo:
        estado["saldo_analisado"] = False
    if modulo != "SHRPNT" or not isinstance(estado.get("validacao_inicio"), int) or estado.get("validacao_inicio", -1) < 0:
        return None
    inicio = estado["validacao_inicio"]
    cabecalhos = estado.get("cabecalhos", [])
    linhas = estado.get("linhas", [])
    area = estado.get("area", "")
    try:
        from api.cn52n import _indices_shrpnt, _validar_condicional
        indices = _indices_shrpnt(cabecalhos[:inicio])
        validacoes = []
        for linha in linhas:
            resultado = list(linha[inicio:inicio + 10])
            resultado.extend([None] * max(0, 10 - len(resultado)))
            validacoes.append(_validar_condicional(area, linha, resultado, indices["qtd_solicitada"]))
        estado["validacoes"] = validacoes
        return validacoes
    except Exception:
        # EDIÇÃO DE DADOS NÃO DEVE SER PERDIDA SE A RECALCULAÇÃO DE COR FALHAR.
        return estado.get("validacoes")


def _resolver_estado_edicao(modulo):
    mapa = {
        "SHRPNT": "shrpnt", "MB52": "mb52", "CN52N": "cn52n",
        "ZMM": "zmm", "AJUSTES": "ajustes_reserva", "BASE": "base",
    }
    chave = mapa.get(modulo)
    return chave, ESTADO.get(chave, {}) if chave else {}


def _validar_alteracao(estado, item):
    try:
        linha = int(item.get("linha"))
        coluna = int(item.get("coluna"))
    except (TypeError, ValueError):
        raise ValueError("ÍNDICE DE LINHA OU COLUNA INVÁLIDO.")
    linhas = estado.get("linhas", [])
    cabecalhos = estado.get("cabecalhos", [])
    if linha < 0 or linha >= len(linhas):
        raise IndexError("LINHA NÃO ENCONTRADA.")
    if coluna < 0 or coluna >= len(cabecalhos) or coluna >= len(linhas[linha]):
        raise IndexError("COLUNA NÃO ENCONTRADA.")
    valor = item.get("valor", "")
    if isinstance(valor, (dict, list)):
        raise ValueError("VALOR DE CÉLULA INVÁLIDO.")
    valor = "" if valor is None else str(valor).strip()
    if len(valor) > 10000:
        raise OverflowError("VALOR EXCEDE O LIMITE PERMITIDO.")
    return linha, coluna, valor


# =============================================================================
# AJUSTES RESERVA (configuração e manipulação das linhas)
# =============================================================================

@bp_ajustes.route("/ajustes_reserva/config", methods=["GET"])
def obter_config_ajustes_reserva():
    caminho = RAIZ / "json" / "ajustes.json"
    try:
        with open(caminho, "r", encoding="utf-8") as arquivo:
            return jsonify(json.load(arquivo))
    except (OSError, ValueError) as erro:
        return jsonify({"erro": f"Não foi possível carregar json/ajustes.json: {erro}"}), 500


@bp_ajustes.route("/ajustes_reserva/aplicar", methods=["POST"])
def aplicar_padrao_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    estado = ESTADO.get("ajustes_reserva", {})
    linhas = estado.get("linhas", [])
    if not linhas:
        return jsonify({"erro": "Não há linhas em AJUSTES RESERVA."}), 400
    coluna = str(dados.get("coluna", "")).strip().upper()
    mapa = {
        "RECEBEDOR": 8, "PT DESCARGA": 9, "DEPOSITO": 6, "LOTE": 7,
        "DT NECESSIDADE": 10, "DT. NECESSIDADE": 10,
        "DATA NECESSIDADE": 10, "DATA DA NECESSIDADE": 10,
    }
    if coluna not in mapa:
        return jsonify({"erro": "Coluna não permitida."}), 400
    valor = str(dados.get("valor", "") or "").strip()
    if len(valor) > 500:
        return jsonify({"erro": "Valor acima do limite."}), 400
    for linha in linhas:
        while len(linha) < 11:
            linha.append("")
        linha[mapa[coluna]] = valor
    return jsonify({"ok": True, "total": len(linhas)})


@bp_ajustes.route("/ajustes_reserva/quantidade", methods=["POST"])
def ajustar_quantidade_reserva():
    dados = request.get_json(silent=True) or {}
    estado = ESTADO.get("ajustes_reserva", {})
    linhas = estado.get("linhas", [])
    ativo = bool(dados.get("ativo"))
    if ativo:
        for linha in linhas:
            while len(linha) < 11:
                linha.append("")
            linha[5] = linha[2] if len(linha) > 2 else ""
    estado["qtd_reserva_ativa"] = ativo
    return jsonify({"ok": True, "total": len(linhas), "ativo": ativo})


@bp_ajustes.route("/ajustes_reserva/substituir", methods=["POST"])
def substituir_ajustes_reserva():
    """Recebe as linhas com divergências de VALIDAR para preparar a tabela AJUSTES RESERVA."""
    dados = request.get_json(silent=True) or {}
    linhas = dados.get("linhas")
    if not isinstance(linhas, list) or len(linhas) > 50000:
        return jsonify({"erro": "LISTA DE LINHAS INVÁLIDA OU ACIMA DO LIMITE."}), 400
    cabecalhos = list(CABECALHOS_AJUSTES)
    validacoes_recebidas = dados.get("validacoes", [])
    if not isinstance(validacoes_recebidas, list) or (validacoes_recebidas and len(validacoes_recebidas) != len(linhas)):
        return jsonify({"erro": "VALIDAÇÕES DE AJUSTES INVÁLIDAS."}), 400
    preparadas = []
    validacoes_ajustes = []
    for indice, linha in enumerate(linhas):
        if not isinstance(linha, list) or len(linha) not in (10, 11):
            return jsonify({
                "erro": (
                    "CADA REGISTRO DEVE CONTER MATERIAL, DESCRICAO, QTD SOLICITADA, RESERVA, "
                    "ITEM RESERVA, QTD RESERVA, DEPOSITO, LOTE, RECEBEDOR E PT DESCARGA."
                )
            }), 400
        valores = [str(valor).strip() if valor is not None else "" for valor in linha]
        preparadas.append(valores if len(valores) == 11 else valores + [""])
        origem = validacoes_recebidas[indice] if validacoes_recebidas else []
        # As marcações chegam na ordem das colunas de AJUSTES, desde MATERIAL.
        if not isinstance(origem, list):
            return jsonify({"erro": "VALIDAÇÕES DE LINHA INVÁLIDAS."}), 400
        validacoes_ajustes.append([v if isinstance(v, bool) else None for v in origem[:len(cabecalhos)]])
    ESTADO["ajustes_reserva"] = {
        "cabecalhos": cabecalhos,
        "linhas": preparadas,
        "validacoes": validacoes_ajustes,
        "validacao_inicio": 0,
        "qtd_reserva_ativa": False,
    }
    return jsonify({"ok": True, "total": len(preparadas)})


def _normalizar_cabecalho(valor) -> str:
    import unicodedata
    texto = str(valor or "").strip().upper()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return "".join(ch for ch in texto if ch.isalnum())


def _atualizar_arquivo_ajustes(linhas, caminho_arquivo=None):
    """Substitui as linhas de dados de dados/ajustes.xls (modelo tabulado do SAP)."""
    caminho = Path(caminho_arquivo) if caminho_arquivo else ARQUIVO_AJUSTES
    if not caminho.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    if not isinstance(linhas, list):
        raise ValueError("Os dados para AJUSTES precisam ser uma lista de linhas.")
    if len(linhas) > 50000:
        raise ValueError("A quantidade de linhas excede o limite de 50.000.")

    dados = []
    for numero, linha in enumerate(linhas, start=1):
        if not isinstance(linha, (list, tuple)) or len(linha) != 8:
            raise ValueError(f"A linha {numero} precisa conter exatamente 8 colunas.")
        registro = []
        for valor in linha:
            texto = "" if valor is None else str(valor)
            # O modelo do SAP é texto tabulado: tabulações/quebras quebrariam as colunas.
            texto = texto.replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()
            registro.append(texto)
        dados.append(registro)

    bruto = caminho.read_bytes()
    if bruto.startswith(b"PK"):
        raise ValueError(
            "O arquivo de ajustes está em formato XLSX, mas o SAP ZPS0001 exige o "
            "modelo .xls (texto tabulado). Substitua-o pelo modelo gerado no SAP."
        )
    try:
        conteudo = bruto.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"O arquivo {caminho.name} não está no formato de texto tabulado esperado pelo SAP: {exc}"
        ) from exc

    linhas_modelo = conteudo.splitlines()
    if not linhas_modelo:
        raise ValueError(f"O arquivo {caminho.name} está vazio.")
    cabecalho = linhas_modelo[0].split("\t")
    while len(cabecalho) > 8 and not cabecalho[-1].strip():
        cabecalho.pop()
    if len(cabecalho) != 8:
        raise ValueError(
            f"O cabeçalho de {caminho.name} precisa ter 8 colunas separadas por TAB. "
            f"Encontrado: {len(cabecalho)}."
        )
    cabecalhos = tuple(_normalizar_cabecalho(coluna) for coluna in cabecalho)
    if cabecalhos != CABECALHOS_ESPERADOS:
        raise ValueError(
            f"Os cabeçalhos de {caminho.name} não correspondem à estrutura esperada. "
            f"Encontrado: {cabecalhos}"
        )

    linhas_saida = ["\t".join(cabecalho)]
    linhas_saida.extend("\t".join(registro) for registro in dados)
    try:
        saida = ("\r\n".join(linhas_saida) + "\r\n").encode("cp1252")
    except UnicodeEncodeError as exc:
        raise ValueError(
            "Os dados de AJUSTES contêm caractere não aceito pelo modelo ANSI do SAP "
            f"({caminho.name}): {exc}"
        ) from exc

    temporario = None
    try:
        # Grava em arquivo temporário no mesmo diretório e substitui o original.
        with tempfile.NamedTemporaryFile(
            prefix=f".{caminho.stem}_",
            suffix=".tmp",
            dir=str(caminho.parent),
            delete=False,
        ) as temporario_arquivo:
            temporario = Path(temporario_arquivo.name)
            temporario_arquivo.write(saida)
            temporario_arquivo.flush()
            os.fsync(temporario_arquivo.fileno())

        ultimo_erro = None
        for _tentativa in range(5):
            try:
                os.replace(temporario, caminho)
                temporario = None
                ultimo_erro = None
                break
            except PermissionError as exc:
                ultimo_erro = exc
                time.sleep(0.2)
        if ultimo_erro is not None:
            raise PermissionError(
                f"Feche o arquivo {caminho.name} no Excel e tente novamente."
            ) from ultimo_erro

        return {
            "total": len(dados),
            "arquivo": str(caminho),
            "formato": "xls_tabulado",
        }
    finally:
        if temporario is not None:
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass


@bp_ajustes.route("/ajustes_reserva/ajustar", methods=["POST"])
def executar_ajuste_reserva():
    """Salva dados/ajustes.xls (modelo tabulado) e dispara automation/zps0001.py em background."""
    estado = ESTADO.get("ajustes_reserva", {})
    linhas_origem = estado.get("linhas", [])
    if not linhas_origem:
        return jsonify({"erro": "NÃO HÁ LINHAS EM AJUSTES RESERVA PARA EXPORTAR."}), 400

    # Ordem exigida pelo modelo ajustes.xls: A:H (8 colunas separadas por TAB).
    indices = (3, 4, 5, 6, 7, 8, 9, 10)
    dados = []
    for linha in linhas_origem:
        valores = list(linha or [])
        registro = [
            valores[indice] if indice < len(valores) and valores[indice] is not None else ""
            for indice in indices
        ]
        # Linhas adicionadas, mas ainda totalmente vazias, não entram no arquivo.
        if any(str(valor).strip() for valor in registro):
            dados.append(registro)
    if not dados:
        return jsonify({"erro": "NÃO HÁ DADOS PREENCHIDOS NAS COLUNAS DE AJUSTE."}), 400

    try:
        # Primeiro salva o arquivo local. Só depois inicia a importação SAP.
        resultado = _atualizar_arquivo_ajustes(dados)
    except Exception as erro:
        return jsonify({
            "erro": f"FALHA AO ATUALIZAR {ARQUIVO_AJUSTES_RELATIVO}: {type(erro).__name__}: {erro}"
        }), 500

    total = resultado["total"]

    def finalizar(task):
        if task.status == TaskStatus.CANCELLED:
            return
        if task.status == TaskStatus.ERROR:
            detalhe = str(task.erro or "Falha desconhecida").strip().rstrip(".")
            mensagem = (
                f"O ARQUIVO {ARQUIVO_AJUSTES_RELATIVO} FOI SALVO, MAS A IMPORTAÇÃO NO SAP "
                f"ZPS0001 NÃO FOI CONCLUÍDA: {detalhe}. Consulte log/zps0001.log."
            )
            task.resultado = {
                "ok": False,
                "erro": mensagem,
                "arquivo_salvo": True,
                "arquivo": ARQUIVO_AJUSTES_RELATIVO,
                "total": total,
            }
            task.erro = mensagem
            return

        sap = task.resultado if isinstance(task.resultado, dict) else {}
        job = sap.get("job")
        mensagem = f"{ARQUIVO_AJUSTES_RELATIVO.upper()} SALVO E CARGA CONFIRMADA NO SAP ZPS0001."
        if job:
            mensagem += f" JOB CRIADO: {job}"
        task.resultado = {
            "ok": True,
            "total": total,
            "arquivo": ARQUIVO_AJUSTES_RELATIVO,
            "sap": sap,
            "mensagem": mensagem,
        }

    try:
        task_id = iniciar_tarefa(
            "automation/zps0001.py",
            ["--arquivo", ARQUIVO_AJUSTES_RELATIVO],
            finalizador=finalizar,
        )
    except Exception as erro:
        return jsonify({
            "erro": f"FALHA AO INICIAR A IMPORTAÇÃO ZPS0001: {type(erro).__name__}: {erro}"
        }), 500

    return jsonify({
        "task_id": task_id,
        "status": "pending",
        "total": total,
        "mensagem": "AJUSTES.XLS salvo. Importando e confirmando no SAP ZPS0001...",
    }), 202


@bp_ajustes.route("/ajustes_reserva/adicionar-linha", methods=["POST"])
def adicionar_linha_ajustes_reserva():
    estado = ESTADO.setdefault("ajustes_reserva", {})
    cabecalhos = estado.setdefault("cabecalhos", list(CABECALHOS_AJUSTES))
    linhas = estado.setdefault("linhas", [])
    validacoes = estado.setdefault("validacoes", [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    if len(validacoes) > len(linhas):
        del validacoes[len(linhas):]
    linha = [""] * len(cabecalhos)
    linhas.append(linha)
    validacoes.append([])
    return jsonify({"ok": True, "linha": len(linhas) - 1, "total": len(linhas)})


@bp_ajustes.route("/ajustes_reserva/excluir-linha", methods=["POST"])
def excluir_linha_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    try:
        indice = int(dados.get("linha"))
    except (TypeError, ValueError):
        return jsonify({"erro": "ÍNDICE DE LINHA INVÁLIDO."}), 400

    estado = ESTADO.get("ajustes_reserva", {})
    linhas = estado.get("linhas", [])
    if indice < 0 or indice >= len(linhas):
        return jsonify({"erro": "LINHA NÃO ENCONTRADA."}), 404

    validacoes = estado.setdefault("validacoes", [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    linhas.pop(indice)
    validacoes.pop(indice)
    return jsonify({"ok": True, "excluidas": 1, "total": len(linhas)})


@bp_ajustes.route("/ajustes_reserva/excluir-linhas", methods=["POST"])
def excluir_linhas_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    indices = dados.get("linhas")
    if not isinstance(indices, list) or not indices:
        return jsonify({"erro": "NENHUMA LINHA FOI INFORMADA PARA EXCLUSÃO."}), 400

    estado = ESTADO.get("ajustes_reserva", {})
    linhas = estado.get("linhas", [])
    validacoes = estado.setdefault("validacoes", [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    if len(validacoes) > len(linhas):
        del validacoes[len(linhas):]
    try:
        indices_unicos = sorted({int(indice) for indice in indices}, reverse=True)
    except (TypeError, ValueError):
        return jsonify({"erro": "LISTA DE ÍNDICES INVÁLIDA."}), 400

    if any(indice < 0 or indice >= len(linhas) for indice in indices_unicos):
        return jsonify({"erro": "UMA OU MAIS LINHAS NÃO FORAM ENCONTRADAS."}), 404

    for indice in indices_unicos:
        linhas.pop(indice)
        if indice < len(validacoes):
            validacoes.pop(indice)
    return jsonify({"ok": True, "excluidas": len(indices_unicos), "total": len(linhas)})


# =============================================================================
# EDIÇÃO DE CÉLULAS (grade web editável)
# =============================================================================

@bp_ajustes.route("/editar_celula", methods=["POST"])
def editar_celula():
    """Atualiza uma célula e recalcula a cor das validações SHRPNT."""
    dados = request.get_json(silent=True) or {}
    modulo = str(dados.get("modulo", "")).strip().upper()
    chave, estado = _resolver_estado_edicao(modulo)
    if not chave:
        return jsonify({"erro": "MÓDULO INVÁLIDO."}), 400
    try:
        linha, coluna, valor = _validar_alteracao(estado, dados)
    except IndexError as erro:
        return jsonify({"erro": str(erro)}), 404
    except OverflowError as erro:
        return jsonify({"erro": str(erro)}), 413
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400
    cabecalhos_edicao = estado.get("cabecalhos", [])
    nome_coluna_edicao = normalizar_texto(cabecalhos_edicao[coluna]) if coluna < len(cabecalhos_edicao) else ""
    if modulo == "SHRPNT" and nome_coluna_edicao == "STATUS":
        if normalizar_texto(valor) not in ("ENCAMINHAR", "SEM SALDO", "ANALISAR"):
            return jsonify({"erro": "STATUS PERMITIDO: ENCAMINHAR, SEM SALDO OU ANALISAR."}), 400
    if modulo == "SHRPNT" and estado.get("manual"):
        cab = estado.get("cabecalhos", [])
        controladas = {"CENTRO WMS", "EMPREITEIRA", "REGIONAL/ PARCEIRA"}
        nome_coluna = str(cab[coluna]).strip().upper() if coluna < len(cab) else ""
        if nome_coluna in controladas:
            return jsonify({"erro": "ESTA COLUNA É CONTROLADA PELO CADASTRO. USE O DROPDOWN."}), 400
        if nome_coluna == "VALIDOU?" and valor.upper() not in ("SIM", "NÃO", "NAO"):
            return jsonify({"erro": "SELECIONE SIM OU NÃO NO MENU VALIDOU?"}), 400
        if nome_coluna == "VALIDOU?" and valor.upper() == "NAO":
            valor = "NÃO"
    estado["linhas"][linha][coluna] = valor
    if modulo == "SHRPNT" and estado.get("manual"):
        cab = estado.get("cabecalhos", [])
        nome_coluna = str(cab[coluna]).strip().upper() if coluna < len(cab) else ""
        if nome_coluna == "MATERIAL":
            _preencher_material(estado, linha)
    altera_fator_saldo = modulo == "SHRPNT" and _coluna_afeta_calculo_saldo(nome_coluna_edicao)
    validacoes = _recalcular_validacoes_edicao(modulo, estado, invalidar_saldo=altera_fator_saldo)
    return jsonify({
        "ok": True, "modulo": modulo, "linha": linha, "coluna": coluna,
        "valor": valor, "validacoes": validacoes,
    })


@bp_ajustes.route("/editar_celulas", methods=["POST"])
def editar_celulas():
    """Aplica um lote de alterações como colagem de intervalo do Excel."""
    dados = request.get_json(silent=True) or {}
    modulo = str(dados.get("modulo", "")).strip().upper()
    chave, estado = _resolver_estado_edicao(modulo)
    if not chave:
        return jsonify({"erro": "MÓDULO INVÁLIDO."}), 400
    alteracoes = dados.get("alteracoes")
    if not isinstance(alteracoes, list) or not alteracoes:
        return jsonify({"erro": "NENHUMA CÉLULA FOI INFORMADA."}), 400
    if len(alteracoes) > 50000:
        return jsonify({"erro": "LIMITE DE 50.000 CÉLULAS POR COLAGEM EXCEDIDO."}), 413

    # A GRADE MANUAL PODE RECEBER MAIS LINHAS DO QUE AS QUE JÁ EXISTEM.
    # A COLAGEM CRIA AS LINHAS NECESSÁRIAS ANTES DE APLICAR O LOTE.
    preparadas = []
    linhas_originais = len(estado.get("linhas", []))
    try:
        indices_linha = []
        for item in alteracoes:
            if not isinstance(item, dict):
                raise ValueError("FORMATO DE CÉLULA INVÁLIDO.")
            try:
                linha = int(item.get("linha"))
                coluna = int(item.get("coluna"))
            except (TypeError, ValueError):
                raise ValueError("ÍNDICE DE LINHA OU COLUNA INVÁLIDO.")
            if linha < 0 or coluna < 0 or coluna >= len(estado.get("cabecalhos", [])):
                raise ValueError("ÍNDICE DE LINHA OU COLUNA INVÁLIDO.")
            valor = item.get("valor", "")
            if isinstance(valor, (dict, list)) or len(str(valor or "")) > 10000:
                raise ValueError("VALOR DE CÉLULA INVÁLIDO OU EXCEDE O LIMITE PERMITIDO.")
            indices_linha.append(linha)

        maior_linha = max(indices_linha, default=-1)
        if maior_linha >= linhas_originais:
            if modulo != "SHRPNT" or not estado.get("manual"):
                raise IndexError("LINHA NÃO ENCONTRADA.")
            if maior_linha >= 10000:
                raise OverflowError("LIMITE DE 10.000 LINHAS POR COLAGEM EXCEDIDO.")
            cabecalhos = estado.get("cabecalhos", [])
            while len(estado["linhas"]) <= maior_linha:
                nova = [""] * len(cabecalhos)
                idx_validou = next(
                    (i for i, c in enumerate(cabecalhos)
                     if "".join(ch for ch in str(c).upper() if ch.isalnum()) == "VALIDOU"),
                    -1,
                )
                if idx_validou >= 0:
                    nova[idx_validou] = "NÃO"
                estado["linhas"].append(nova)
                estado.setdefault("parciais", []).append(False)
                estado.setdefault("validacoes", []).append([])
                estado.setdefault("chaves", []).append(f'MANUAL:{len(estado["linhas"])}')

        cabecalhos_lote = estado.get("cabecalhos", [])
        indice_status_lote = next(
            (i for i, nome in enumerate(cabecalhos_lote) if normalizar_texto(nome) == "STATUS"), -1
        )
        for item in alteracoes:
            linha_previa, coluna_previa, valor_previo = _validar_alteracao(estado, item)
            if modulo == "SHRPNT" and coluna_previa == indice_status_lote:
                if normalizar_texto(valor_previo) not in ("ENCAMINHAR", "SEM SALDO", "ANALISAR"):
                    raise ValueError("STATUS PERMITIDO: ENCAMINHAR, SEM SALDO OU ANALISAR.")
            preparadas.append((linha_previa, coluna_previa, valor_previo))
    except IndexError as erro:
        return jsonify({"erro": str(erro)}), 404
    except OverflowError as erro:
        return jsonify({"erro": str(erro)}), 413
    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    for linha, coluna, valor in preparadas:
        estado["linhas"][linha][coluna] = valor
    if modulo == "SHRPNT" and estado.get("manual"):
        cabecalhos = estado.get("cabecalhos", [])
        idx_material = next((i for i, c in enumerate(cabecalhos) if str(c).strip().upper() == "MATERIAL"), -1)
        linhas_material = {l for l, c, _ in preparadas if c == idx_material} if idx_material >= 0 else set()
        for linha_idx in linhas_material:
            _preencher_material(estado, linha_idx)
        for linha_idx in range(linhas_originais, len(estado.get("linhas", []))):
            _preencher_area_linha(estado, linha_idx)
        try:
            from api.shrpnt import carregar_cadastros
            cab = estado.get("cabecalhos", [])
            area = estado.get("area", "")
            idx_centro = next((i for i, c in enumerate(cab) if str(c).strip().upper() == "CENTRO WMS"), -1)
            idx_emp = next((i for i, c in enumerate(cab) if str(c).strip().upper() == "EMPREITEIRA"), -1)
            idx_reg = next((i for i, c in enumerate(cab) if str(c).strip().upper() == "REGIONAL/ PARCEIRA"), -1)
            if idx_centro >= 0 and (idx_emp >= 0 or idx_reg >= 0):
                cadastro = carregar_cadastros()
                tipo, idx_nome, campo = (
                    ("empreiteiras", idx_emp, "empreiteira") if idx_emp >= 0
                    else ("regionais_parceiras", idx_reg, "regional_parceira")
                )
                normalizar = lambda valor: " ".join(str(valor or "").replace("\xa0", " ").split()).casefold()
                area_key = normalizar(area)
                mapa = {
                    normalizar(x.get(campo)): x.get("centro_wms", "")
                    for x in cadastro[tipo]
                    if any(normalizar(a) == area_key for a in x.get("areas", []))
                }
                for row in estado["linhas"]:
                    nome = str(row[idx_nome] or "").replace("\xa0", " ").strip()
                    chave = normalizar(nome)
                    if chave and chave not in mapa:
                        return jsonify({"erro": f"OPÇÃO DE CADASTRO NÃO PERMITIDA PARA {area}: {nome}"}), 400
                    row[idx_centro] = mapa.get(chave, "")
        except (OSError, ValueError, KeyError) as erro:
            return jsonify({"erro": f"FALHA AO VALIDAR CADASTRO JSON: {erro}"}), 500
    lote_altera_fator_saldo = (
        modulo == "SHRPNT" and any(
            _coluna_afeta_calculo_saldo(cabecalhos_lote[coluna])
            for _, coluna, _ in preparadas
        )
    )
    validacoes = _recalcular_validacoes_edicao(modulo, estado, invalidar_saldo=lote_altera_fator_saldo)
    return jsonify({
        "ok": True,
        "modulo": modulo,
        "total": len(preparadas),
        "alteracoes": [{"linha": l, "coluna": c, "valor": v} for l, c, v in preparadas],
        "validacoes": validacoes,
    })


# =============================================================================
# BASE, AGENDA E IMAGENS
# =============================================================================

@bp_ajustes.route("/dados_base", methods=["GET"])
def obter_base():
    return jsonify(ESTADO["base"])


@bp_ajustes.route("/agenda_atendimento", methods=["GET"])
def obter_agenda_atendimento():
    """Relê a agenda JSON em cada chamada, sem reiniciar o servidor."""
    try:
        dados = carregar_agenda()
        dados["arquivo_modificado"] = datetime.fromtimestamp(
            os.path.getmtime(ARQUIVO_AGENDA)
        ).strftime("%d/%m/%Y %H:%M")
        resposta = jsonify(dados)
        resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resposta.headers["Pragma"] = "no-cache"
        return resposta
    except (FileNotFoundError, ValueError, OSError) as erro:
        return jsonify({"erro": str(erro)}), 500


@bp_ajustes.route("/img/<path:filename>")
def imagem_raiz(filename):
    return send_from_directory(PASTA_IMAGENS, filename)
