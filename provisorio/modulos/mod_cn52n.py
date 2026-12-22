# -*- coding: utf-8 -*-
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
import os
import re
from threading import Lock

import openpyxl
from flask import Blueprint, jsonify, request

from .estado import ESTADO, texto_seguro, normalizar_texto, formatar_valor

bp_cn52n = Blueprint('bp_cn52n', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_LOG = os.path.join(BASE_DIR, "log")

CABECALHOS_VALIDACAO = (
    "STATUS", "DIAG. REDE", "D/C", "TIPO MOV.",
    "PERMITIDO MOV.", "QTD. RESERVA", "RECEBEDOR", "PT. DESCARGA", "DEPÓSITO", "LOTE"
)
CABECALHOS_VALIDACAO_ANTERIOR = CABECALHOS_VALIDACAO[:-2]

# CAMPOS DO TEMP.XLSX USADOS NA CHAVE E NA VALIDAÇÃO.
CAMPOS_TEMP = {
    "reserva": ("Reserva",),
    "item": ("Item",),
    "material": ("Material",),
    "status": ("Status",),
    "diagrama": ("Diagrama de rede",),
    "dc": ("Cód.débito/crédito", "Cod. débito/crédito", "Código débito/crédito"),
    "tipo_mov": ("Tipo de movimento",),
    "permitido": ("Permitido movimento",),
    "qtd_reserva": ("Qtd.em falta", "Qtd. em falta", "Quantidade em falta"),
    "recebedor": ("Recebedor mercadoria",),
    "ponto": ("Ponto de descarga",),
    "deposito": ("Depósito", "Deposito"),
    "lote": ("Lote", "LOTE", "Lote de avaliação"),
}

# CAMPOS DO SHRPNT. A BUSCA PELO CABEÇALHO EVITA DESLOCAMENTO DE COLUNAS
# QUANDO O ID SEQUENCIAL É REMOVIDO NA IMPORTAÇÃO DO SHAREPOINT.
CAMPOS_SHRPNT = {
    "pep": ("PEP", "Elemento PEP"),
    "centro_wms": ("CENTRO WMS",),
    "material": ("Material",),
    "qtd_solicitada": ("Qtd solicitada", "Qtd. solicitada", "Qtd. necessária", "Qtd necessária", "Quantidade solicitada", "Quantidade necessária"),
    "reserva": ("Reserva",),
    "item_reserva": ("Item reserva", "Item da reserva"),
}

DESTINOS_VALIDOS = (
    "CD07-1_CEL ENGENHARIA", "CD07-2_TC ENGENHARIA", "CD07-3_HOT LINE",
    "CD07-4_SIPROENGE", "CD07-5_BRISOL", "CD07-6_ENERGY SYSTEN",
    "CD07-7_ENERWATT", "CD07-8_ARP SERVICOS", "CD07-9_ILM ENGENHARIA",
    "CD07-10_EG ENGENHARIA", "CD07-11_CONSTRUPERJ", "CD07-12_BSBLUX",
    "CD07-13_ENGELUZ", "CD07-14_GUERRERO", "CD07-15_BET ENGENHARIA",
    "CD07-16_SOMAR SERVICOS", "CD07-17_VITISA", "CD07-18_ENGESP",
    "CD07-19_TECMON", "CD07-20_COMAR CONSTRUCOES", "CD07-21_MBA CONSTRUTORA",
    "CD07-22_NORTE SUL", "CD07-23_PROLUX ENGENHARIA", "CD07-24_EQUATEC",
    "CD07-25_MJR ENERGIA", "CD07-26_OHMTECH_ENERGIA", "CD07-27_LIGHTSUL",
    "CD07-28_MARCOMIX", "CD07-29_CESBE_ENGENHARIA"
)

_EXECUCAO_LOCK = Lock()


def _cabecalho_normalizado(valor):
    return re.sub(r"[^A-Z0-9]", "", normalizar_texto(valor))


def _localizar_coluna(cabecalhos, aliases, contexto):
    mapa = {_cabecalho_normalizado(nome): idx for idx, nome in enumerate(cabecalhos)}
    for alias in aliases:
        _verificar_cancelamento()
        indice = mapa.get(_cabecalho_normalizado(alias))
        if indice is not None:
            return indice
    nomes = " / ".join(aliases)
    raise ValueError(f"COLUNA {nomes.upper()} NÃO ENCONTRADA EM {contexto}.")


def _indices_shrpnt(cabecalhos):
    return {
        nome: _localizar_coluna(cabecalhos, aliases, "VALIDAR")
        for nome, aliases in CAMPOS_SHRPNT.items()
    }


def _indices_temp(cabecalhos):
    return {
        nome: _localizar_coluna(cabecalhos, aliases, "TEMP.XLSX")
        for nome, aliases in CAMPOS_TEMP.items()
    }


def _valor(linha, indice):
    if indice < 0 or indice >= len(linha):
        return ""
    return texto_seguro(linha[indice])


def _parte_chave(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    texto = texto_seguro(valor)
    if re.fullmatch(r"\d+\.0+", texto):
        texto = texto.split(".", 1)[0]
    return texto.casefold()


def _montar_chave(item, reserva, material):
    partes = (_parte_chave(item), _parte_chave(reserva), _parte_chave(material))
    return "_".join(partes) if all(partes) else ""


def coletar_peps():
    dados = ESTADO["shrpnt"]
    indices = _indices_shrpnt(dados.get("cabecalhos", []))
    unicos = {}
    for linha in dados.get("linhas", []):
        _verificar_cancelamento()
        pep = _valor(linha, indices["pep"])
        if pep:
            unicos.setdefault(pep.casefold(), pep)
    return list(unicos.values())


def _ler_log(caminho):
    try:
        with open(caminho, "r", encoding="utf-8", errors="replace") as arquivo:
            return arquivo.read().strip()
    except OSError:
        return ""


def _registrar_cn52n_web(mensagem):
    try:
        os.makedirs(PASTA_LOG, exist_ok=True)
        caminho = os.path.join(PASTA_LOG, "cn52n_web.log")
        with open(caminho, "a", encoding="utf-8", errors="replace") as arquivo:
            arquivo.write(str(mensagem).rstrip() + "\n")
            arquivo.flush()
    except OSError:
        pass


def _ler_temp(arquivo):
    workbook = openpyxl.load_workbook(arquivo, data_only=True, read_only=True)
    try:
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        header = next(rows, None)
        if not header or not any(v is not None for v in header):
            raise ValueError("TEMP.XLSX NÃO POSSUI DADOS.")
        cabecalhos = [texto_seguro(valor) for valor in header]
        indices = _indices_temp(cabecalhos)
        linhas, chaves, valores_validacao = [], [], []

        for linha in rows:
            _verificar_cancelamento()
            linha = list(linha)
            if not any(valor is not None and texto_seguro(valor) != "" for valor in linha):
                continue
            linha = linha + [None] * max(0, len(cabecalhos) - len(linha))
            linha = linha[:len(cabecalhos)]

            chave = _montar_chave(
                _valor(linha, indices["item"]),
                _valor(linha, indices["reserva"]),
                _valor(linha, indices["material"]),
            )
            valores = [
                _valor(linha, indices[campo])
                for campo in ("status", "diagrama", "dc", "tipo_mov", "permitido", "qtd_reserva", "recebedor", "ponto", "deposito", "lote")
            ]

            chaves.append(chave)
            valores_validacao.append(valores)
            linhas.append([chave] + [formatar_valor(valor) for valor in linha])

        return ["CHAVE"] + cabecalhos, linhas, chaves, valores_validacao
    finally:
        workbook.close()


def _valor_numerico(valor):
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = texto_seguro(valor).replace(" ", "")
    if not texto:
        return 0.0
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".") if texto.rfind(",") > texto.rfind(".") else texto.replace(",", "")
    elif "," in texto:
        texto = texto.replace(",", ".")
    match = re.search(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", texto)
    try:
        return float(match.group(0)) if match else 0.0
    except (TypeError, ValueError):
        return 0.0


def _preencher_itens_reserva_ausentes(cabecalhos_temp, linhas_temp):
    """Preenche ITEM RESERVA no SHRPNT usando MATERIAL_RESERVA, sem alterar o TEMP físico."""
    dados_shrpnt = ESTADO["shrpnt"]
    cabecalhos_shrpnt = dados_shrpnt.get("cabecalhos", [])
    linhas_shrpnt = dados_shrpnt.get("linhas", [])
    indices_shrpnt = _indices_shrpnt(cabecalhos_shrpnt)
    indices_temp = _indices_temp(cabecalhos_temp[1:])

    # Para cada MATERIAL_RESERVA, guarda a linha elegível com maior QTD. EM FALTA.
    melhores = {}
    for linha in linhas_temp:
        _verificar_cancelamento()
        material = _valor(linha, indices_temp["material"] + 1)
        reserva = _valor(linha, indices_temp["reserva"] + 1)
        item = _valor(linha, indices_temp["item"] + 1)
        permitido = _valor(linha, indices_temp["permitido"] + 1)
        tipo_mov = _valor(linha, indices_temp["tipo_mov"] + 1)

        if not item or normalizar_texto(permitido) != "X" or normalizar_texto(tipo_mov) != "281":
            continue

        partes = (_parte_chave(material), _parte_chave(reserva))
        if not all(partes):
            continue
        chave = "_".join(partes)
        quantidade = _valor_numerico(_valor(linha, indices_temp["qtd_reserva"] + 1))
        atual = melhores.get(chave)

        # O operador > preserva a primeira ocorrência quando há empate.
        if atual is None or quantidade > atual[0]:
            melhores[chave] = (quantidade, item)

    preenchidos = 0
    for linha in linhas_shrpnt:
        _verificar_cancelamento()
        if _valor(linha, indices_shrpnt["item_reserva"]):
            continue

        material = _valor(linha, indices_shrpnt["material"])
        reserva = _valor(linha, indices_shrpnt["reserva"])
        partes = (_parte_chave(material), _parte_chave(reserva))
        if not all(partes):
            continue

        encontrado = melhores.get("_".join(partes))
        if encontrado:
            indice_item = indices_shrpnt["item_reserva"]
            if len(linha) <= indice_item:
                linha.extend([""] * (indice_item + 1 - len(linha)))
            linha[indice_item] = encontrado[1]
            preenchidos += 1

    return preenchidos


def _validar_condicional(area, linha, resultado, indice_qtd_solicitada):
    status, diagrama, dc, tipo_mov, permitido, qtd_reserva, recebedor, ponto, deposito, lote = resultado

    # LINHAS SEM CORRESPONDÊNCIA NA CN52N NÃO PODEM SER CONTADAS COMO VÁLIDAS.
    if all(normalizar_texto(valor) in ("", "ND") for valor in resultado):
        return [False] * 10

    area_norm = normalizar_texto(area)
    recebedor_norm = normalizar_texto(recebedor)
    ponto_norm = normalizar_texto(ponto)
    deposito_norm = normalizar_texto(deposito)
    centro_wms = _valor(linha, _indices_shrpnt(ESTADO["shrpnt"].get("cabecalhos", []))["centro_wms"])
    centro_norm = normalizar_texto(centro_wms)
    esperado_recebedor = {
        "SUBESTACAO": "EQTL/EXP AT",
        "LD": "EQTL/EXP AT",
        "AUT. AT": "EQTL/AUT",
        "AUTOMACAO AT": "EQTL/AUT",
        "MANUTENCAO AT": "EQTL/MAN AT",
        "AUT. REGIONAIS": "EQTL/GO",
    }.get(area_norm, "")

    # TODOS OS DEZ CRITÉRIOS POSSUEM RESULTADO BOOLEANO:
    # TRUE = VERDE / ATENDE; FALSE = VERMELHO / DIVERGÊNCIA.
    status_valido = "LIB" in normalizar_texto(status)
    diagrama_norm = normalizar_texto(diagrama)
    diagrama_valido = bool(diagrama_norm) and diagrama_norm != "ND"
    dc_valido = normalizar_texto(dc) == "H"
    tipo_valido = texto_seguro(tipo_mov) == "281"
    permitido_valido = normalizar_texto(permitido) == "X"
    quantidade_solicitada = _valor(linha, indice_qtd_solicitada)
    quantidade_valida = _valor_numerico(qtd_reserva) >= _valor_numerico(quantidade_solicitada)
    recebedor_valido = bool(esperado_recebedor) and recebedor_norm == normalizar_texto(esperado_recebedor)
    if area_norm in ("MANUTENCAO AT", "AUT. REGIONAIS"):
        ponto_valido = bool(centro_norm) and centro_norm in ponto_norm
    else:
        ponto_valido = any(normalizar_texto(destino) in ponto_norm for destino in DESTINOS_VALIDOS)

    pep = _valor(linha, _indices_shrpnt(ESTADO["shrpnt"].get("cabecalhos", []))["pep"])
    deposito_esperado = (
        "CD07" if area_norm in ("SUBESTACAO", "LD", "AUTOMACAO AT", "AUT. AT")
        else ("CD01" if texto_seguro(pep).strip().upper().startswith("GO") else "CD03")
    )
    deposito_valido = deposito_norm == deposito_esperado

    # LOTE: INVEST para SUBESTAÇÃO/LD/AUTOMAÇÃO AT; nas demais áreas,
    # a regra depende do prefixo do PEP (GO = INVEST; demais = DESPESA).
    pep_norm = texto_seguro(pep).strip().upper()
    if area_norm in ("SUBESTACAO", "LD", "AUTOMACAO AT"):
        lote_esperado = "INVEST"
    elif area_norm in ("MANUTENCAO AT", "AUT. REGIONAIS"):
        lote_esperado = "INVEST" if pep_norm.startswith("GO") else "DESPESA"
    else:
        lote_esperado = ""
    lote_valido = bool(lote_esperado) and normalizar_texto(lote) == lote_esperado

    return [
        status_valido,
        diagrama_valido,
        dc_valido,
        tipo_valido,
        permitido_valido,
        quantidade_valida,
        recebedor_valido,
        ponto_valido,
        deposito_valido,
        lote_valido,
    ]


def _remover_bloco_validacao(cabecalhos, linhas):
    """Remove blocos de validação de execuções anteriores, onde estiverem."""
    padroes = (CABECALHOS_VALIDACAO, CABECALHOS_VALIDACAO[:-1], CABECALHOS_VALIDACAO_ANTERIOR)
    cabecalhos = list(cabecalhos)
    linhas = [list(linha) for linha in linhas]

    removidos = set()
    for padrao in padroes:
        _verificar_cancelamento()
        tamanho = len(padrao)
        inicio = 0
        while inicio <= len(cabecalhos) - tamanho:
            _verificar_cancelamento()
            trecho = tuple(cabecalhos[inicio:inicio + tamanho])
            if trecho == padrao:
                removidos.update(range(inicio, inicio + tamanho))
                inicio += tamanho
            else:
                inicio += 1

    if removidos:
        cabecalhos = [valor for idx, valor in enumerate(cabecalhos) if idx not in removidos]
        linhas = [
            [valor for idx, valor in enumerate(linha) if idx not in removidos]
            for linha in linhas
        ]

    # REMOVE APENAS COLUNAS SEM CABEÇALHO E SEM DADOS.
    vazias = {
        idx for idx, nome in enumerate(cabecalhos)
        if not texto_seguro(nome) and all(
            idx >= len(linha) or not texto_seguro(linha[idx])
            for linha in linhas
        )
    }
    if vazias:
        cabecalhos = [valor for idx, valor in enumerate(cabecalhos) if idx not in vazias]
        linhas = [
            [valor for idx, valor in enumerate(linha) if idx not in vazias]
            for linha in linhas
        ]

    return cabecalhos, linhas


def validar_cn52n(chaves_cn52n, valores_cn52n):
    dados_shrpnt = ESTADO["shrpnt"]
    area = dados_shrpnt.get("area", "")
    cabecalhos_originais, linhas_originais = _remover_bloco_validacao(
        dados_shrpnt.get("cabecalhos", []),
        dados_shrpnt.get("linhas", [])
    )

    # A GRADE WEB NÃO PRECISA DE PREENCHIMENTO ATÉ A LETRA W.
    # AS COLUNAS DE VALIDAÇÃO ENTRAM DIRETAMENTE APÓS O ÚLTIMO CAMPO REAL.
    inicio_bloco = len(cabecalhos_originais)
    indices = _indices_shrpnt(cabecalhos_originais)

    # UMA MESMA CHAVE PODE APARECER EM MAIS DE UMA LINHA DA VALIDAR.
    # EX.: DUAS SOLICITAÇÕES DISTINTAS PARA O MESMO ITEM DE RESERVA.
    # NESTE CASO, TODAS AS LINHAS DEVEM RECEBER OS DADOS DA CN52N;
    # A QTD. RESERVA SERÁ COMPARADA INDIVIDUALMENTE COM A QTD. SOLICITADA.
    indices_por_chave = {}
    for indice, linha in enumerate(linhas_originais):
        _verificar_cancelamento()
        chave = _montar_chave(
            _valor(linha, indices["item_reserva"]),
            _valor(linha, indices["reserva"]),
            _valor(linha, indices["material"]),
        )
        if chave:
            indices_por_chave.setdefault(chave, []).append(indice)

    resultados = [["ND"] * len(CABECALHOS_VALIDACAO) for _ in linhas_originais]
    linhas_correspondentes = set()
    for chave, valores in zip(chaves_cn52n, valores_cn52n):
        _verificar_cancelamento()
        indices_correspondentes = indices_por_chave.get(chave, [])
        if not indices_correspondentes:
            continue

        resultado = list(valores[:len(CABECALHOS_VALIDACAO)])
        resultado.extend([""] * (len(CABECALHOS_VALIDACAO) - len(resultado)))
        for indice in indices_correspondentes:
            _verificar_cancelamento()
            resultados[indice] = resultado.copy()
            linhas_correspondentes.add(indice)

    validacoes = []
    linhas_saida = []
    for indice, linha in enumerate(linhas_originais):
        _verificar_cancelamento()
        resultado = resultados[indice]
        validacoes.append(
            _validar_condicional(area, linha, resultado, indices["qtd_solicitada"])
        )
        linhas_saida.append(
            linha[:inicio_bloco]
            + [formatar_valor(valor) for valor in resultado]
        )

    cabecalhos_saida = cabecalhos_originais + list(CABECALHOS_VALIDACAO)
    dados_shrpnt.update({
        "cabecalhos": cabecalhos_saida,
        "linhas": linhas_saida,
        "validacoes": validacoes,
        "validacao_inicio": inicio_bloco,
        "correspondencias_cn52n": len(linhas_correspondentes),
    })
    return cabecalhos_saida, linhas_saida, validacoes, inicio_bloco, len(linhas_correspondentes)


@bp_cn52n.route('/cn52n_fiori', methods=['POST'])
def cn52n_fiori():
    """Executa a CN52N diretamente no Edge Playwright que pertence ao servidor.

    Não cria subprocessos, não abre outro cliente CDP e não depende de arquivos
    temporários para sinalizar o início do fluxo. Isso mantém o acionamento e a
    navegação dentro da mesma sessão Playwright usada pelo painel e pela MB52.
    """
    if not _EXECUCAO_LOCK.acquire(blocking=False):
        return jsonify({"erro": "A EXTRAÇÃO CN52N JÁ ESTÁ EM EXECUÇÃO."}), 409

    arquivo_log = os.path.join(PASTA_LOG, "cn52n_web.log")
    arquivo_detalhe = os.path.join(PASTA_LOG, "cn52n.log")
    arquivo_temp = ""

    try:
        os.makedirs(PASTA_LOG, exist_ok=True)
        for caminho in (arquivo_log, arquivo_detalhe):
            _verificar_cancelamento()
            try:
                with open(caminho, "w", encoding="utf-8") as log:
                    log.write("CN52N: SOLICITAÇÃO RECEBIDA PELO PAINEL.\n")
            except OSError:
                pass
        _registrar_cn52n_web("CN52N: BOTÃO ACIONADO; VALIDANDO OS DADOS DA PÁGINA VALIDAR.")

        if not ESTADO["shrpnt"].get("linhas"):
            mensagem = "SELECIONE A ÁREA E PREENCHA AS LINHAS ANTES DE EXECUTAR A CN52N."
            _registrar_cn52n_web("CN52N NÃO INICIADA: " + mensagem)
            return jsonify({"erro": mensagem}), 400

        try:
            peps = coletar_peps()
        except ValueError as erro:
            _registrar_cn52n_web("CN52N NÃO INICIADA: " + str(erro))
            return jsonify({"erro": str(erro)}), 400
        if not peps:
            mensagem = "NENHUM PEP ENCONTRADO NA COLUNA 'PEP' DA PÁGINA VALIDAR."
            _registrar_cn52n_web("CN52N NÃO INICIADA: " + mensagem)
            return jsonify({"erro": mensagem}), 400
        _registrar_cn52n_web(f"CN52N: {len(peps)} PEP(S) PRONTO(S). SOLICITANDO ABA AO PLAYWRIGHT.")

        from .playwright_edge import executar_no_edge
        from .cn52n_playwright import executar_cn52n_playwright

        # Executa na thread proprietária do Playwright. Não há Popen, segundo
        # processo Python, reconexão CDP nem inicialização independente do Edge.
        _registrar_cn52n_web("CN52N: CHAMANDO GERENCIADOR COMPARTILHADO DO EDGE C:\\EDGE.")
        arquivo_temp = executar_no_edge(
            lambda browser, context: executar_cn52n_playwright(context, peps),
            timeout=420,
        )
        _registrar_cn52n_web(f"CN52N: FLUXO PLAYWRIGHT RETORNOU: {arquivo_temp}")

        if not arquivo_temp or not os.path.isfile(arquivo_temp):
            raise RuntimeError(
                "A CN52N terminou sem gerar TEMP.xlsx. Consulte log/cn52n.log e "
                "log/cn52n_web.log."
            )

        cabecalhos_cn52n, linhas_cn52n, chaves_cn52n, valores_cn52n = _ler_temp(arquivo_temp)
        if not linhas_cn52n:
            raise ValueError("TEMP.XLSX NÃO POSSUI LINHAS DE DADOS.")

        ESTADO["cn52n"] = {
            "cabecalhos": cabecalhos_cn52n,
            "linhas": linhas_cn52n,
        }

        itens_reserva_preenchidos = _preencher_itens_reserva_ausentes(
            cabecalhos_cn52n, linhas_cn52n
        )
        cabecalhos_shrpnt, linhas_shrpnt, validacoes, validacao_inicio, correspondencias = validar_cn52n(
            chaves_cn52n, valores_cn52n
        )

        try:
            os.remove(arquivo_temp)
        except OSError:
            pass

        if (request.get_json(silent=True) or {}).get("resumo_apenas"):
            return jsonify({"total": len(linhas_cn52n), "correspondencias": correspondencias})
        return jsonify({
            "cabecalhos": cabecalhos_cn52n,
            "linhas": linhas_cn52n,
            "total": len(linhas_cn52n),
            "peps": len(peps),
            "correspondencias": correspondencias,
            "itens_reserva_preenchidos": itens_reserva_preenchidos,
            "shrpnt": {
                "cabecalhos": cabecalhos_shrpnt,
                "linhas": linhas_shrpnt,
                "parciais": ESTADO["shrpnt"].get("parciais", []),
                "validacoes": validacoes,
                "validacao_inicio": validacao_inicio,
                "correspondencias": correspondencias,
                "itens_reserva_preenchidos": itens_reserva_preenchidos,
            },
        })

    except Exception as erro:
        _registrar_cn52n_web(f"CN52N: ERRO NO ENDPOINT: {type(erro).__name__}: {erro}")
        detalhe = _ler_log(arquivo_detalhe) or _ler_log(arquivo_log)
        mensagem = f"{type(erro).__name__}: {erro}"
        if detalhe:
            mensagem += "\n\nLOG CN52N:\n" + detalhe[-3500:]
        return jsonify({"erro": f"ERRO NA AUTOMAÇÃO CN52N: {mensagem}"}), 500
    finally:
        _EXECUCAO_LOCK.release()


@bp_cn52n.route('/dados_cn52n', methods=['GET'])
def obter_cn52n():
    return jsonify(ESTADO["cn52n"])
