# -*- coding: utf-8 -*-
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
import os
import traceback
import json
from datetime import datetime
import pythoncom
import win32com.client
from threading import Lock
from flask import Blueprint, jsonify, request
from .estado import ESTADO, texto_seguro, normalizar_texto, formatar_valor, localizar_coluna
from .agenda import obter_itens_agenda

bp_shrpnt = Blueprint('bp_shrpnt', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_IQY = os.path.join(BASE_DIR, "iqy")
ARQUIVO_IQY = os.path.join(PASTA_IQY, "AT_OBRAS.iqy")
ARQUIVO_IQY_MANUT_AUT = os.path.join(PASTA_IQY, "AT_MANUTENCAO_AUTOMACAO.iqy")
STATUS_VALIDO = "AGUARDANDO ATENDIMENTO"

def localizar_coluna_validou(cabecalhos):
    """Localiza VALIDOU? ignorando espaços e sinais de pontuação."""
    for idx, nome in enumerate(cabecalhos):
        _verificar_cancelamento()
        chave = "".join(ch for ch in normalizar_texto(nome) if ch.isalnum())
        if chave == "VALIDOU":
            return idx
    return -1


def coluna_id_sequencial(dados):
    if not dados or len(dados) < 2:
        return -1
    ids = [idx for idx, col in enumerate(dados[0]) if normalizar_texto(col) == "ID"]
    if len(ids) < 2:
        return -1
    primeira_id = ids[0]
    for i in range(1, len(dados)):
        _verificar_cancelamento()
        try:
            if float(dados[i][primeira_id]) != i:
                return -1
        except (ValueError, TypeError):
            return -1
    return primeira_id

def _vazio_invisivel(valor):
    if valor is None:
        return True
    texto = str(valor)
    for ch in ("\xa0", "\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"):
        _verificar_cancelamento()
        texto = texto.replace(ch, "")
    return not texto.strip()

def colunas_sem_cabecalho_vazias(dados):
    """Índices de colunas sem título e sem qualquer conteúdo nas linhas."""
    if not dados:
        return set()
    cabecalhos = dados[0]
    registros = dados[1:]
    return {
        idx for idx, nome in enumerate(cabecalhos)
        if _vazio_invisivel(nome) and all(
            idx >= len(registro) or _vazio_invisivel(registro[idx])
            for registro in registros
        )
    }

def arquivo_da_area(area):
    return ARQUIVO_IQY_MANUT_AUT if area in ("MANUTENÇÃO AT", "AUT. REGIONAIS") else ARQUIVO_IQY


def ler_iqy(arquivo):
    if not os.path.isfile(arquivo):
        raise FileNotFoundError(f"Arquivo .iqy não encontrado: {arquivo}")
    pythoncom.CoInitialize()
    motor_iqy = None
    buffer_temp = None
    criou_motor = False

    try:
        try:
            motor_iqy = win32com.client.GetActiveObject("Excel.Application")
        except Exception:
            motor_iqy = win32com.client.Dispatch("Excel.Application")
            criou_motor = True

        buffer_temp = motor_iqy.Workbooks.Add(-4167)
        ws_temp = buffer_temp.Worksheets(1)

        qt = ws_temp.QueryTables.Add(Connection=f"FINDER;{arquivo}", Destination=ws_temp.Range("A1"))
        qt.FieldNames = True
        qt.RowNumbers = False
        qt.BackgroundQuery = False
        qt.RefreshOnFileOpen = False
        qt.Refresh(BackgroundQuery=False)

        rg = ws_temp.Range("A1").CurrentRegion
        if rg.Rows.Count == 1 and rg.Columns.Count == 1:
            return []
        return [list(linha) for linha in rg.Value]
    finally:
        if buffer_temp is not None:
            try: buffer_temp.Close(SaveChanges=False)
            except Exception: pass
        if criou_motor and motor_iqy is not None:
            try: motor_iqy.Quit()
            except Exception: pass
        pythoncom.CoUninitialize()


def filtrar_demandas(dados, area, dias, itens=None):
    manut = area == "MANUTENÇÃO AT"
    aut_reg = area == "AUT. REGIONAIS"
    if not dados:
        return {"area": area, "dias": dias, "cabecalhos": [], "linhas": [], "parciais": []}
    if itens is None:
        itens = obter_itens_agenda(area, dias)
    permitidas = [normalizar_texto(v) for v in itens if texto_seguro(v)]

    def parceira_valida(valor):
        return dias.upper() == "TODOS" or any(p in normalizar_texto(valor) for p in permitidas)

    cabecalhos = dados[0]
    col_status = localizar_coluna(cabecalhos, "STATUS")
    col_area = localizar_coluna(cabecalhos, "AREA")
    col_validou = localizar_coluna_validou(cabecalhos)

    if col_status == -1 or col_area == -1:
        raise ValueError("COLUNA STATUS OU AREA NÃO ENCONTRADA NO .IQY.")
    if col_validou == -1:
        raise ValueError("COLUNA VALIDOU? NÃO ENCONTRADA NO .IQY. O FILTRO SIM É OBRIGATÓRIO PARA TODAS AS ÁREAS.")

    col_regional = _indice_campo_export(cabecalhos, ("REGIONAL / PARCEIRA",)) if (manut or aut_reg) else -1
    if (manut or aut_reg) and dias.upper() != "TODOS" and col_regional == -1:
        raise ValueError("COLUNA REGIONAL/ PARCEIRA NÃO ENCONTRADA.")

    col_reserva = localizar_coluna(cabecalhos, "RESERVA") if manut else -1
    if manut and col_reserva == -1:
        raise ValueError("COLUNA RESERVA NÃO ENCONTRADA.")

    col_empreiteira = localizar_coluna(cabecalhos, "EMPREITEIRA") if area == "SUBESTAÇÃO" else -1
    if area == "SUBESTAÇÃO" and col_empreiteira == -1:
        raise ValueError("COLUNA EMPREITEIRA NÃO ENCONTRADA.")

    col_id_remover = coluna_id_sequencial(dados)

    # REMOVE COLUNAS TOTALMENTE VAZIAS SEM DESLOCAR OS DEMAIS CAMPOS.
    colunas_remover = colunas_sem_cabecalho_vazias(dados)
    if col_id_remover >= 0:
        colunas_remover.add(col_id_remover)

    cabecalhos_saida = [
        texto_seguro(nome)
        for idx, nome in enumerate(cabecalhos)
        if idx not in colunas_remover
    ]

    adicionar_col_atendida = False
    if localizar_coluna(cabecalhos_saida, "QTD ATENDIDA") == -1:
        cabecalhos_saida.append("QTD ATENDIDA")
        adicionar_col_atendida = True

    linhas_saida = []
    for i in range(1, len(dados)):
        _verificar_cancelamento()
        linha = dados[i]

        # FILTRO GLOBAL: SOMENTE REGISTROS COM VALIDOU? = SIM.
        if normalizar_texto(linha[col_validou]) != "SIM":
            continue

        # MANTÉM OS FILTROS ORIGINAIS DE STATUS E ÁREA.
        if normalizar_texto(linha[col_status]) != STATUS_VALIDO:
            continue

        area_val = normalizar_texto(linha[col_area])
        valido = False
        if area == "SUBESTAÇÃO" and area_val == "SUBESTACAO":
            valido = parceira_valida(linha[col_empreiteira])
        elif area == "LD":
            valido = (area_val == "LINHAS")
        elif area in ("AUT. AT", "AUTOMAÇÃO AT"):
            valido = (area_val == "AUTOMACAO")
        elif area == "MANUTENÇÃO AT" and area_val == "MANUTENCAO" and len(normalizar_texto(linha[col_reserva])) > 0:
            valido = (dias.upper() == "TODOS") or parceira_valida(linha[col_regional])
        elif area == "AUT. REGIONAIS" and area_val == "AUTOMACAO":
            valido = (dias.upper() == "TODOS") or parceira_valida(linha[col_regional])

        if valido:
            nova_linha = [
                formatar_valor(valor)
                for idx, valor in enumerate(linha)
                if idx not in colunas_remover
            ]
            if adicionar_col_atendida:
                nova_linha.append("")
            linhas_saida.append(nova_linha)

    return {"area": area, "dias": dias, "cabecalhos": cabecalhos_saida,
            "linhas": linhas_saida, "parciais": [False] * len(linhas_saida)}


@bp_shrpnt.post("/importar")
def importar():
    from .mod_atendimento import iniciar_lote
    req = request.get_json(silent=True) or {}
    area, dias = req.get("area", ""), req.get("dias", "")
    arquivo = arquivo_da_area(area)
    try:
        dados = filtrar_demandas(ler_iqy(arquivo), area, dias)
        if dados["linhas"]:
            iniciar_lote(dados)
        return jsonify(**dados, total=len(dados["linhas"]), arquivo_usado=os.path.basename(arquivo))
    except (FileNotFoundError, ValueError) as erro:
        return jsonify(erro=str(erro)), 400
    except Exception as erro:
        return jsonify(erro=f"Falha na leitura de {area}: {erro}"), 500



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

PASTA_JSON = os.path.join(BASE_DIR, "json")

def carregar_cadastros():
    def ler(nome):
        caminho = os.path.join(PASTA_JSON, nome)
        with open(caminho, "r", encoding="utf-8") as arquivo:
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
    valor = str(req.get("valor", "")).replace("\\xa0", " ").strip()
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
    req = request.get_json(silent=True) or {}
    area = normalizar_texto(req.get("area", ""))
    mapa = {normalizar_texto(k): k for k in CABECALHOS_MANUAIS}
    if area not in mapa:
        return jsonify(erro="SELECIONE UMA ÁREA VÁLIDA."), 400
    area = mapa[area]
    cabecalhos = CABECALHOS_MANUAIS[area] + CAMPOS_INTERNOS
    linha_inicial = [""] * len(cabecalhos)
    idx_validou = localizar_coluna_validou(cabecalhos)
    if idx_validou >= 0:
        linha_inicial[idx_validou] = "NÃO"
    idx_area = localizar_coluna(cabecalhos, "AREA")
    if idx_area >= 0:
        linha_inicial[idx_area] = {
            "SUBESTAÇÃO": "SUBESTACAO", "LD": "LINHAS", "AUTOMAÇÃO AT": "AUTOMACAO",
            "MANUTENÇÃO AT": "MANUTENÇÃO", "AUT. REGIONAIS": "AUTOMAÇÃO"
        }.get(area, "")
    dados = {"area": area, "dias": "", "cabecalhos": cabecalhos, "linhas": [linha_inicial],
             "parciais": [False], "validacoes": [[]], "validacao_inicio": -1, "chaves": ["MANUAL:1"],
             "alterado": False, "manual": True, "saldo_analisado": False}
    from .mod_atendimento import iniciar_lote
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
    linha = [""] * len(cabecalhos)
    idx_validou = localizar_coluna_validou(cabecalhos)
    if idx_validou >= 0:
        linha[idx_validou] = "NÃO"
    idx_area = localizar_coluna(cabecalhos, "AREA")
    if idx_area >= 0:
        linha[idx_area] = {
            "SUBESTAÇÃO": "SUBESTACAO", "LD": "LINHAS", "AUTOMAÇÃO AT": "AUTOMACAO",
            "MANUTENÇÃO AT": "MANUTENÇÃO", "AUT. REGIONAIS": "AUTOMAÇÃO"
        }.get(dados.get("area", ""), "")
    dados.setdefault("linhas", []).append(linha)
    dados.setdefault("parciais", []).append(False)
    dados.setdefault("validacoes", []).append([])
    dados.setdefault("chaves", []).append(f"MANUAL:{len(dados['linhas'])}")
    dados["alterado"] = True
    # Nova linha vazia não altera o conjunto de linhas já analisadas.
    # PEP/MATERIAL/QTD SOLICITADA invalidarão a análise ao serem preenchidos.
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(total=len(dados["linhas"]), linha=len(dados["linhas"])-1)




@bp_shrpnt.post("/shrpnt/excluir-linhas")
def excluir_linhas_manualmente():
    dados = ESTADO.get("shrpnt", {})
    req = request.get_json(silent=True) or {}
    indices = req.get("linhas")
    linhas = dados.get("linhas", [])
    if not dados.get("manual"):
        return jsonify(erro="A EXCLUSÃO EM MASSA ESTÁ DISPONÍVEL SOMENTE NA PÁGINA VALIDAR."), 400
    if not isinstance(indices, list) or not indices or any(not isinstance(i, int) for i in indices):
        return jsonify(erro="NENHUMA LINHA VÁLIDA FOI SELECIONADA."), 400
    indices = sorted(set(indices), reverse=True)
    if any(i < 0 or i >= len(linhas) for i in indices):
        return jsonify(erro="A TABELA FOI ALTERADA. ATUALIZE A GRADE E TENTE NOVAMENTE."), 409
    for i in indices:
        _verificar_cancelamento()
        for campo in ("linhas", "chaves", "parciais", "validacoes", "raw_rows"):
            _verificar_cancelamento()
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
    if not isinstance(indice, int) or indice < 0 or indice >= len(linhas):
        return jsonify(erro="A LINHA SELECIONADA NÃO EXISTE MAIS."), 404
    for campo in ("linhas", "chaves", "parciais", "validacoes", "raw_rows"):
        _verificar_cancelamento()
        valores = dados.get(campo)
        if isinstance(valores, list) and indice < len(valores):
            valores.pop(indice)
    dados["saldo_analisado"] = False
    dados["validacao_inicio"] = -1
    dados["alterado"] = True
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return jsonify(ok=True, total=len(dados.get("linhas", [])))


# =============================================================================
# ATUALIZAÇÃO DO ARQUIVO DE APOIO DO POWER AUTOMATE (SHRPNT)
# =============================================================================

ARQUIVO_ATUALIZAR = "ATUALIZAR_SE_LD_AUT.xlsx"
XL_UP = -4162
_LOCK_ATUALIZAR_ONEDRIVE = Lock()


def _chave_cabecalho_export(valor):
    return "".join(ch for ch in normalizar_texto(valor) if ch.isalnum())


def _indice_campo_export(cabecalhos, aliases):
    # Mantém a PRIMEIRA ocorrência: SHRPNT também recebe um segundo STATUS
    # das validações CN52N em W, mas o destino Power Automate usa o STATUS original (O).
    mapa = {}
    for i, nome in enumerate(cabecalhos):
        _verificar_cancelamento()
        mapa.setdefault(_chave_cabecalho_export(nome), i)
    for alias in aliases:
        _verificar_cancelamento()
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
        # MANUTENÇÃO AT E AUT. REGIONAIS COMPARTILHAM A MESMA TABELA.
        # MAPEAMENTO POR NOME: ID->A, STATUS->B, QTD ATENDIDA->C, OBS->D.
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
        _verificar_cancelamento()
        indice = _indice_campo_export(cabecalhos, aliases)
        indices[nome] = indice
        if indice < 0:
            faltantes.append(nome)
    if faltantes:
        raise ValueError(
            "COLUNAS NÃO ENCONTRADAS EM VALIDAR: " + ", ".join(faltantes)
            + " | CABEÇALHOS DISPONÍVEIS: " + " ; ".join(texto_seguro(c) for c in cabecalhos)
        )

    # O mapeamento é feito pelo NOME da coluna, então a posição dela no SHRPNT não importa
    # (QTD ATENDIDA, por exemplo, pode ter sido acrescentada no fim da tabela).
    # STATUS pode se repetir (STATUS original e validação CN52N); _indice_campo_export
    # mantém a primeira ocorrência. Só bloqueia se dois campos caírem na mesma coluna.
    ordem = [indices[nome] for nome, _ in campos]
    if len(set(ordem)) != len(ordem):
        detalhe = ", ".join(f"{nome}={indices[nome]}:{cabecalhos[indices[nome]]}" for nome, _ in campos)
        raise ValueError("DOIS CAMPOS DO DESTINO APONTAM PARA A MESMA COLUNA DE VALIDAR: " + detalhe)

    if not isinstance(indices_visiveis, list):
        raise ValueError("A LISTA DE LINHAS VISÍVEIS NÃO FOI INFORMADA.")

    saida = []
    vistos = set()
    referencias = []
    for item in indices_visiveis:
        _verificar_cancelamento()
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
    """Prioriza exatamente o arquivo apontado pelo VBA; usa OneDrive detectado como fallback."""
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
        _verificar_cancelamento()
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

def _normalizar_caminho_windows(caminho):
    return os.path.normcase(os.path.abspath(str(caminho))).rstrip("\\/")


def _mesmo_arquivo_onedrive(full_name, caminho_local):
    """Compara o FullName do Excel com o caminho local.

    Numa pasta sincronizada do OneDrive o Excel devolve a URL do SharePoint
    (https://.../LOGÍSTICA/AUTOMACAO/ARQUIVO.xlsx) em vez de C:\\... Nesse caso
    vale como o mesmo arquivo se a URL terminar com a mesma pasta/arquivo.
    """
    texto = str(full_name or "")
    if _normalizar_caminho_windows(texto) == _normalizar_caminho_windows(caminho_local):
        return True
    if not texto.lower().startswith(("http://", "https://")):
        return False
    from urllib.parse import unquote
    url = normalizar_texto(unquote(texto).replace("\\", "/"))
    relativo = normalizar_texto("/".join(("LOGÍSTICA", "AUTOMACAO", ARQUIVO_ATUALIZAR)))
    return url.endswith("/" + relativo)


def _endereco_celula(linha, coluna):
    """Endereço A1 montado em Python. Evita Range.Address(False, False) via COM,
    que no pywin32 late-binding devolve texto e falha com 'str' object is not callable."""
    letras = ""
    while coluna > 0:
        _verificar_cancelamento()
        coluna, resto = divmod(coluna - 1, 26)
        letras = chr(65 + resto) + letras
    return f"{letras}{linha}"


def _normalizar_valor_verificacao(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


VERSAO_ATUALIZACAO_ONEDRIVE = "2026-11-29-NOMES-03"


def _pastas_log_atualizacao():
    """Diretório único de logs do projeto."""
    pasta_projeto = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pastas = [os.path.join(pasta_projeto, "log")]
    saida, vistos = [], set()
    for pasta in pastas:
        _verificar_cancelamento()
        chave = os.path.normcase(os.path.abspath(pasta))
        if chave not in vistos:
            vistos.add(chave)
            saida.append(pasta)
    return saida


def _registrar_atualizacao(caminho, mensagem):
    """Registra os diagnósticos na pasta log do projeto."""
    erros = []
    linha = f"\n[{datetime.now():%d/%m/%Y %H:%M:%S}] {caminho} | {mensagem}\n"
    for pasta_log in _pastas_log_atualizacao():
        _verificar_cancelamento()
        try:
            os.makedirs(pasta_log, exist_ok=True)
            arquivo_log = os.path.join(pasta_log, "atualizar_onedrive.log")
            with open(arquivo_log, "a", encoding="utf-8", buffering=1) as log:
                log.write(linha)
                log.flush()
            return os.path.abspath(arquivo_log)
        except Exception as erro:
            erros.append(f"{pasta_log}: {type(erro).__name__}: {erro}")
    raise OSError("NÃO FOI POSSÍVEL CRIAR atualizar_onedrive.log. " + " | ".join(erros))


def _log_seguro(caminho, mensagem):
    try:
        return _registrar_atualizacao(caminho, mensagem), ""
    except Exception as erro:
        return "", f"{type(erro).__name__}: {erro}"


# Cria o arquivo assim que o módulo é carregado. Se ele não existir após
# iniciar o Equatorial BI, a instância ativa não carregou esta versão do módulo.
_LOG_BOOT, _LOG_BOOT_ERRO = _log_seguro(
    "STARTUP",
    f"MODULO_SHRPNT_CARREGADO | BUILD={VERSAO_ATUALIZACAO_ONEDRIVE} | ARQUIVO={os.path.abspath(__file__)}",
)


def gravar_matriz_onedrive(caminho, aba, tabela_nome, matriz):
    """Grava por endereço explícito dentro da Tabela e valida a leitura de volta."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    excel = None
    workbook = None
    workbook_proprio = False
    excel_proprio = False
    flags_originais = {}
    try:
        try:
            excel_ativo = win32com.client.GetActiveObject("Excel.Application")
        except Exception:
            excel_ativo = None

        if excel_ativo is not None:
            for wb_aberto in excel_ativo.Workbooks:
                _verificar_cancelamento()
                try:
                    if _mesmo_arquivo_onedrive(wb_aberto.FullName, caminho):
                        excel = excel_ativo
                        workbook = wb_aberto
                        break
                except Exception:
                    continue

        if workbook is None:
            excel = win32com.client.DispatchEx("Excel.Application")
            excel_proprio = True
            excel.Visible = False
            excel.DisplayAlerts = False
            excel.ScreenUpdating = False
            excel.EnableEvents = False
            workbook = excel.Workbooks.Open(
                Filename=caminho, UpdateLinks=0, ReadOnly=False,
                AddToMru=False, Notify=False, IgnoreReadOnlyRecommended=True,
            )
            workbook_proprio = True
        else:
            for nome_flag in ("DisplayAlerts", "ScreenUpdating", "EnableEvents"):
                _verificar_cancelamento()
                try:
                    flags_originais[nome_flag] = getattr(excel, nome_flag)
                    setattr(excel, nome_flag, False)
                except Exception:
                    pass

        if bool(workbook.ReadOnly):
            raise RuntimeError("O ARQUIVO ESTÁ ABERTO COMO SOMENTE LEITURA OU BLOQUEADO POR OUTRA INSTÂNCIA DO EXCEL.")

        if not _mesmo_arquivo_onedrive(workbook.FullName, caminho):
            raise RuntimeError(
                "O EXCEL ABRIU UM ARQUIVO DIFERENTE DO CAMINHO DO VBA. "
                f"SOLICITADO: {caminho}; ABERTO: {workbook.FullName}"
            )

        planilha = workbook.Worksheets(aba)
        try:
            tabela = planilha.ListObjects.Item(tabela_nome)
        except Exception as erro:
            raise RuntimeError(f"TABELA '{tabela_nome}' NÃO ENCONTRADA NA ABA '{aba}'.") from erro

        cab_destino = tabela.HeaderRowRange.Value2
        if not isinstance(cab_destino[0], (tuple, list)):
            cab_destino = (cab_destino,)
        cab_destino = [str(v or "").strip() for v in cab_destino[0]]
        esperados = (
            ["ID", "STATUS", "QTD ATENDIDA", "DOC ATENDIMENTO", "OBS."]
            if aba == "ATUALIZAR" else
            ["ID", "STATUS", "QTD ATENDIDA", "OBS."]
        )
        if [_chave_cabecalho_export(v) for v in cab_destino] != [_chave_cabecalho_export(v) for v in esperados]:
            raise RuntimeError(
                f"CABEÇALHOS DA TABELA '{tabela_nome}' NÃO CORRESPONDEM AO MAPEAMENTO. "
                f"ENCONTRADO: {cab_destino}; ESPERADO: {esperados}."
            )

        if not matriz or not isinstance(matriz, list):
            raise RuntimeError("A MATRIZ DE ATUALIZAÇÃO ESTÁ VAZIA OU INVÁLIDA.")
        qtd_colunas = len(esperados)
        if any(not isinstance(linha, (list, tuple)) or len(linha) != qtd_colunas for linha in matriz):
            raise RuntimeError(f"MATRIZ INVÁLIDA: A TABELA EXIGE {qtd_colunas} COLUNAS EM TODAS AS LINHAS.")

        # Preserva os filtros existentes, limpando apenas o critério ativo.
        try:
            if bool(planilha.FilterMode):
                planilha.ShowAllData()
        except Exception:
            pass
        try:
            tabela.AutoFilter.ShowAllData()
        except Exception:
            pass

        linha_cabecalho = int(tabela.HeaderRowRange.Row)
        primeira_linha = linha_cabecalho + 1
        primeira_coluna = int(tabela.Range.Column)
        ultima_coluna = primeira_coluna + qtd_colunas - 1
        ultima_linha_dados = primeira_linha + len(matriz) - 1
        ultima_linha_tabela = int(tabela.Range.Row + tabela.Range.Rows.Count - 1)

        # Se o volume exceder o tamanho atual da Tabela, expande o ListObject.
        if ultima_linha_dados > ultima_linha_tabela:
            tabela.Resize(planilha.Range(
                planilha.Cells(linha_cabecalho, primeira_coluna),
                planilha.Cells(ultima_linha_dados, ultima_coluna),
            ))
            ultima_linha_tabela = ultima_linha_dados

        # Replica a macro: limpa valores antigos na área A2:D(última linha usada),
        # mas mantém o ListObject, a formatação, o cabeçalho e os filtros.
        ultima_linha_usada = primeira_linha - 1
        for coluna in range(primeira_coluna, ultima_coluna + 1):
            _verificar_cancelamento()
            ultima = int(planilha.Cells(planilha.Rows.Count, coluna).End(XL_UP).Row)
            ultima_linha_usada = max(ultima_linha_usada, min(ultima, ultima_linha_tabela))
        ultima_linha_limpar = max(ultima_linha_usada, ultima_linha_dados)
        if ultima_linha_limpar >= primeira_linha:
            planilha.Range(
                planilha.Cells(primeira_linha, primeira_coluna),
                planilha.Cells(ultima_linha_limpar, ultima_coluna),
            ).ClearContents()

        # Escrita em bloco por endereço explícito (A2:Dn ou A2:En), sem depender
        # de DataBodyRange.Cells, que pode retornar uma referência deslocada em tabelas longas.
        valores = tuple(tuple(valor for valor in linha) for linha in matriz)
        destino = planilha.Range(
            planilha.Cells(primeira_linha, primeira_coluna),
            planilha.Cells(ultima_linha_dados, ultima_coluna),
        )
        destino.Value2 = valores

        # Confere célula por célula no mesmo intervalo absoluto antes de salvar.
        leitura = destino.Value2
        if len(valores) == 1 and not isinstance(leitura[0], (tuple, list)):
            leitura = (leitura,)
        divergencias = []
        for i, esperado in enumerate(valores):
            _verificar_cancelamento()
            obtido = leitura[i]
            if not isinstance(obtido, (tuple, list)):
                obtido = (obtido,)
            for j, valor_esperado in enumerate(esperado):
                _verificar_cancelamento()
                if _normalizar_valor_verificacao(obtido[j]) != _normalizar_valor_verificacao(valor_esperado):
                    divergencias.append(_endereco_celula(primeira_linha + i, primeira_coluna + j))
                    if len(divergencias) >= 8:
                        break
            if len(divergencias) >= 8:
                break
        if divergencias:
            raise RuntimeError("A CONFERÊNCIA PÓS-GRAVAÇÃO ENCONTROU DIFERENÇAS: " + ", ".join(divergencias))

        workbook.Save()
        if not bool(workbook.Saved):
            raise RuntimeError("O EXCEL NÃO CONFIRMOU O SALVAMENTO DO ARQUIVO.")

        intervalo = f"{_endereco_celula(primeira_linha, primeira_coluna)}:{_endereco_celula(ultima_linha_dados, ultima_coluna)}"
        _registrar_atualizacao(
            caminho,
            f"OK | ABA={aba} | TABELA={tabela_nome} | INTERVALO={intervalo} | REGISTROS={len(valores)} "
            f"| COLUNAS={qtd_colunas} | CONFERENCIA=OK | SALVO=SIM | PRIMEIRA_LINHA={matriz[0]!r}",
        )
        return {
            "tabela": tabela_nome,
            "registros": len(valores),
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
        if workbook_proprio and workbook is not None:
            try:
                workbook.Close(SaveChanges=False)
            except Exception:
                pass
        if excel_proprio and excel is not None:
            try:
                excel.Quit()
            except Exception:
                pass
        elif excel is not None:
            for nome_flag, valor in flags_originais.items():
                try:
                    setattr(excel, nome_flag, valor)
                except Exception:
                    pass
        pythoncom.CoUninitialize()

@bp_shrpnt.route('/diagnostico_onedrive', methods=['GET'])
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
        "log": log_path or _LOG_BOOT,
        "erro_log": log_error or _LOG_BOOT_ERRO,
    })


@bp_shrpnt.route('/atualizar_onedrive', methods=['POST'])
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

        log_path2, erro2 = _log_seguro(
            "REQUISICAO",
            f"AREA={area!r} | TOTAL_LINHAS_ESTADO={len(linhas)} | CABECALHOS={cabecalhos!r} | "
            f"INDICES_VISIVEIS={indices_enviados!r} | BUILD={VERSAO_ATUALIZACAO_ONEDRIVE}",
        )
        log_path = log_path2 or log_path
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
            log_path2, erro2 = _log_seguro(
                "MATRIZ",
                f"AREA={area} | ABA={exportacao['aba']} | TABELA={exportacao['tabela']} | "
                f"CAMPOS={exportacao['campos']} | INDICES_ORIGEM={exportacao['indices_origem']} | "
                f"TOTAL={len(exportacao['linhas'])} | PRIMEIRAS_3_LINHAS={exportacao['linhas'][:3]!r}",
            )
            log_path = log_path2 or log_path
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
            log_path3, erro3 = _log_seguro(
                "CONCLUSAO",
                f"OK | ABA={exportacao['aba']} | TABELA={exportacao['tabela']} | "
                f"INTERVALO={gravacao['intervalo']} | REGISTROS={len(exportacao['linhas'])} | "
                f"AMOSTRA={exportacao['linhas'][:3]!r} | SALVO={gravacao['salvo']} | CONFERIDO={gravacao['conferido']}",
            )
            log_path = log_path3 or log_path
            log_error = log_error or erro3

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
        log_path2, erro2 = _log_seguro("ERRO", mensagem + "\n" + traceback.format_exc())
        log_path = log_path2 or log_path
        log_error = log_error or erro2
        return jsonify({
            "erro": f"FALHA AO ATUALIZAR O ARQUIVO DO ONEDRIVE: {mensagem}",
            "build": VERSAO_ATUALIZACAO_ONEDRIVE,
            "modulo": os.path.abspath(__file__),
            "log": log_path,
            "erro_log": log_error,
        }), 500

