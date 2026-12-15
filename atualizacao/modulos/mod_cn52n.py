# -*- coding: utf-8 -*-
import os
import re
import sys
import time
import subprocess
from threading import Lock

import openpyxl
from flask import Blueprint, jsonify

from .estado import ESTADO, texto_seguro, normalizar_texto, formatar_valor

bp_cn52n = Blueprint('bp_cn52n', __name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_PY = os.path.join(BASE_DIR, "py")
PASTA_TXT = os.path.join(BASE_DIR, "txt")
PASTA_LOG = os.path.join(BASE_DIR, "log")
NOME_SCRIPT = "cn52n.py"
NOME_TXT = "pep.txt"
NOME_TEMP = "TEMP.xlsx"
TEMPO_LIMITE = 300
INTERVALO_ESTABILIDADE = 1
LEITURAS_ESTAVEIS = 3

CABECALHOS_VALIDACAO = (
    "STATUS", "DIAG. REDE", "D/C", "TIPO MOV.",
    "PERMITIDO MOV.", "QTD. RESERVA", "RECEBEDOR", "PT. DESCARGA", "DEPÓSITO"
)
CABECALHOS_VALIDACAO_ANTERIOR = CABECALHOS_VALIDACAO[:-1]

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


def localizar_python():
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidatos = (
        os.path.join(local_app, r"Programs\Python\Python314\python.exe"),
        r"C:\Python314\python.exe",
        r"C:\Program Files\Python314\python.exe",
        sys.executable,
    )
    for caminho in candidatos:
        if caminho and os.path.isfile(caminho):
            return caminho
    raise FileNotFoundError("PYTHON 3.14 NÃO ENCONTRADO.")


def coletar_peps():
    dados = ESTADO["shrpnt"]
    indices = _indices_shrpnt(dados.get("cabecalhos", []))
    unicos = {}
    for linha in dados.get("linhas", []):
        pep = _valor(linha, indices["pep"])
        if pep:
            unicos.setdefault(pep.casefold(), pep)
    return list(unicos.values())


def _diretorios_temp(pasta_downloads, pasta_script):
    """Locais mais prováveis para o download do Edge/SAP Fiori."""
    usuario = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidatos = [
        os.environ.get("CN52N_DOWNLOAD_DIR", ""),
        pasta_downloads,
        os.path.join(usuario, "OneDrive", "Downloads"),
        pasta_script,
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "edge"),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "edge", "Downloads"),
        os.path.join(usuario, "Desktop"),
        os.path.join(local_app, "Temp") if local_app else "",
    ]
    saida, vistos = [], set()
    for caminho in candidatos:
        if not caminho or not os.path.isdir(caminho):
            continue
        normalizado = os.path.normcase(os.path.abspath(caminho))
        if normalizado not in vistos:
            vistos.add(normalizado)
            saida.append(os.path.abspath(caminho))
    return saida


def _arquivos_temp_nos_diretorios(diretorios):
    encontrados = []
    padrao = re.compile(r"^TEMP(?: \(\d+\))?\.xlsx$", re.IGNORECASE)
    for raiz in diretorios:
        profundidade_maxima = 2 if os.path.basename(raiz).lower() == "downloads" else 0
        for atual, pastas, arquivos in os.walk(raiz):
            nivel = 0 if atual == raiz else os.path.relpath(atual, raiz).count(os.sep) + 1
            if nivel >= profundidade_maxima:
                pastas[:] = []
            else:
                pastas[:] = [p for p in pastas if p not in {
                    "node_modules", ".git", "__pycache__", "Cache", "Code Cache"
                }]
            for nome in arquivos:
                if padrao.match(nome):
                    encontrados.append(os.path.join(atual, nome))
    return encontrados


def _snapshot_temp(diretorios):
    snapshot = {}
    for caminho in _arquivos_temp_nos_diretorios(diretorios):
        try:
            st = os.stat(caminho)
            snapshot[os.path.normcase(os.path.abspath(caminho))] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snapshot


def _buscar_temp_novo(diretorios, snapshot, inicio_execucao):
    candidatos = []
    for caminho in _arquivos_temp_nos_diretorios(diretorios):
        try:
            st = os.stat(caminho)
        except OSError:
            continue
        chave = os.path.normcase(os.path.abspath(caminho))
        assinatura = (st.st_mtime_ns, st.st_size)
        if snapshot.get(chave) == assinatura or st.st_mtime < inicio_execucao - 2:
            continue
        if st.st_size > 0:
            candidatos.append((st.st_mtime_ns, caminho))
    return max(candidatos, default=(0, ""))[1]


def _ler_log(caminho):
    try:
        with open(caminho, "r", encoding="utf-8", errors="replace") as arquivo:
            return arquivo.read().strip()
    except OSError:
        return ""


def _aguardar_arquivo(diretorios, processo, log_path, snapshot, inicio_execucao):
    inicio = time.monotonic()
    caminho_atual = ""
    tamanho_anterior = -1
    leituras_estaveis = 0

    while time.monotonic() - inicio < TEMPO_LIMITE:
        encontrado = _buscar_temp_novo(diretorios, snapshot, inicio_execucao)
        if encontrado:
            try:
                tamanho_atual = os.path.getsize(encontrado)
            except OSError:
                tamanho_atual = 0

            if encontrado != caminho_atual or tamanho_atual != tamanho_anterior:
                caminho_atual = encontrado
                tamanho_anterior = tamanho_atual
                leituras_estaveis = 0
            elif tamanho_atual > 0:
                leituras_estaveis += 1

            if leituras_estaveis >= LEITURAS_ESTAVEIS:
                try:
                    with open(encontrado, "rb"):
                        return encontrado
                except OSError:
                    leituras_estaveis = 0

        codigo = processo.poll()
        if codigo is not None and codigo != 0 and not encontrado:
            detalhe = _ler_log(log_path)
            complemento = f" DETALHE: {detalhe[-700:]}" if detalhe else ""
            raise RuntimeError(f"CN52N.PY FINALIZOU COM CÓDIGO {codigo}.{complemento}")

        # CÓDIGO 0 NÃO SIGNIFICA QUE O DOWNLOAD JÁ TERMINOU.
        time.sleep(INTERVALO_ESTABILIDADE)

    if processo.poll() is None:
        processo.terminate()
        try:
            processo.wait(timeout=5)
        except subprocess.TimeoutExpired:
            processo.kill()

    detalhe = _ler_log(log_path)
    codigo = processo.poll()
    locais = ", ".join(diretorios)
    complemento = f" LOG: {detalhe[-700:]}" if detalhe else ""
    raise TimeoutError(
        f"TEMP.XLSX NÃO FOI LOCALIZADO OU NÃO ESTABILIZOU EM {TEMPO_LIMITE} SEGUNDOS. "
        f"CÓDIGO DO CN52N.PY: {codigo}. LOCAIS VERIFICADOS: {locais}.{complemento}"
    )


def _ler_temp(arquivo):
    workbook = openpyxl.load_workbook(arquivo, data_only=True, read_only=True)
    try:
        planilha = workbook.worksheets[0]
        dados = [list(linha) for linha in planilha.iter_rows(values_only=True)]
    finally:
        workbook.close()

    while dados and not any(valor is not None for valor in dados[-1]):
        dados.pop()
    if not dados or not any(valor is not None for valor in dados[0]):
        raise ValueError("TEMP.XLSX NÃO POSSUI DADOS.")

    cabecalhos = [texto_seguro(valor) for valor in dados[0]]
    indices = _indices_temp(cabecalhos)
    linhas, chaves, valores_validacao = [], [], []

    for linha in dados[1:]:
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
            for campo in ("status", "diagrama", "dc", "tipo_mov", "permitido", "qtd_reserva", "recebedor", "ponto", "deposito")
        ]

        chaves.append(chave)
        valores_validacao.append(valores)
        linhas.append([chave] + [formatar_valor(valor) for valor in linha])

    return ["CHAVE"] + cabecalhos, linhas, chaves, valores_validacao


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
    status, diagrama, dc, tipo_mov, permitido, qtd_reserva, recebedor, ponto, deposito = resultado

    # LINHAS SEM CORRESPONDÊNCIA NA CN52N NÃO PODEM SER CONTADAS COMO VÁLIDAS.
    if all(normalizar_texto(valor) in ("", "ND") for valor in resultado[:8]):
        return [False] * 9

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

    # TODOS OS NOVE CRITÉRIOS POSSUEM RESULTADO BOOLEANO:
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
    ]


def _remover_bloco_validacao(cabecalhos, linhas):
    """Remove blocos de validação de execuções anteriores, onde estiverem."""
    padroes = (CABECALHOS_VALIDACAO, CABECALHOS_VALIDACAO_ANTERIOR)
    cabecalhos = list(cabecalhos)
    linhas = [list(linha) for linha in linhas]

    removidos = set()
    for padrao in padroes:
        tamanho = len(padrao)
        inicio = 0
        while inicio <= len(cabecalhos) - tamanho:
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
        indices_correspondentes = indices_por_chave.get(chave, [])
        if not indices_correspondentes:
            continue

        resultado = list(valores[:len(CABECALHOS_VALIDACAO)])
        resultado.extend([""] * (len(CABECALHOS_VALIDACAO) - len(resultado)))
        for indice in indices_correspondentes:
            resultados[indice] = resultado.copy()
            linhas_correspondentes.add(indice)

    validacoes = []
    linhas_saida = []
    for indice, linha in enumerate(linhas_originais):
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
    if not _EXECUCAO_LOCK.acquire(blocking=False):
        return jsonify({"erro": "A EXTRAÇÃO CN52N JÁ ESTÁ EM EXECUÇÃO."}), 409

    processo = None
    arquivo_estavel = False
    arquivo_log = ""
    arquivo_temp = ""

    try:
        if not ESTADO["shrpnt"].get("linhas"):
            return jsonify({"erro": "SELECIONE A ÁREA E PREENCHA AS LINHAS ANTES DE EXECUTAR A CN52N."}), 400

        try:
            peps = coletar_peps()
        except ValueError as erro:
            return jsonify({"erro": str(erro)}), 400
        if not peps:
            return jsonify({"erro": "NENHUM PEP ENCONTRADO NA COLUNA 'PEP' DA PÁGINA VALIDAR."}), 400

        if not os.path.isdir(PASTA_PY):
            return jsonify({"erro": f"PASTA NÃO ENCONTRADA: {PASTA_PY}"}), 404
        os.makedirs(PASTA_TXT, exist_ok=True)
        os.makedirs(PASTA_LOG, exist_ok=True)

        arquivo_script = os.path.join(PASTA_PY, NOME_SCRIPT)
        arquivo_txt = os.path.join(PASTA_TXT, NOME_TXT)
        pasta_downloads = os.path.join(
            os.environ.get("USERPROFILE") or os.path.expanduser("~"), "Downloads"
        )
        arquivo_log = os.path.join(PASTA_LOG, "cn52n_web.log")
        diretorios_temp = _diretorios_temp(pasta_downloads, PASTA_PY)

        if not os.path.isfile(arquivo_script):
            return jsonify({"erro": f"CN52N.PY NÃO ENCONTRADO: {arquivo_script}"}), 404
        if not diretorios_temp:
            return jsonify({"erro": "NENHUMA PASTA DE DOWNLOAD VÁLIDA FOI ENCONTRADA."}), 404

        for caminho in (arquivo_txt,):
            if os.path.exists(caminho):
                try:
                    os.remove(caminho)
                except OSError:
                    return jsonify({"erro": f"NÃO FOI POSSÍVEL EXCLUIR {os.path.basename(caminho)}. FECHE O ARQUIVO E TENTE NOVAMENTE."}), 400

        # O SNAPSHOT IDENTIFICA O DOWNLOAD NOVO SEM APAGAR OUTROS TEMP.XLSX DO USUÁRIO.
        snapshot_temp = _snapshot_temp(diretorios_temp)
        inicio_execucao = time.time()

        with open(arquivo_txt, "w", encoding="utf-8", newline="") as arquivo:
            arquivo.write("\r\n".join(peps))

        python = localizar_python()
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        with open(arquivo_log, "w", encoding="utf-8", errors="replace") as log:
            log.write("PASTAS DE DOWNLOAD VERIFICADAS: " + " | ".join(diretorios_temp) + "\n")
            log.flush()
            processo = subprocess.Popen(
                [python, arquivo_script],
                cwd=PASTA_PY,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=creation_flags,
            )
            arquivo_temp = _aguardar_arquivo(
                diretorios_temp, processo, arquivo_log, snapshot_temp, inicio_execucao
            )
            arquivo_estavel = True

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

    except subprocess.TimeoutExpired:
        return jsonify({"erro": "O PROCESSO CN52N EXCEDEU O TEMPO LIMITE."}), 500
    except Exception as erro:
        detalhe = _ler_log(arquivo_log) if arquivo_log else ""
        mensagem = str(erro)
        if detalhe and "DETALHE:" not in mensagem:
            mensagem += f"\n{detalhe[-700:]}"
        return jsonify({"erro": f"ERRO NA AUTOMAÇÃO CN52N: {mensagem}"}), 500
    finally:
        if processo is not None and processo.poll() is None and not arquivo_estavel:
            try:
                processo.terminate()
            except OSError:
                pass
        _EXECUCAO_LOCK.release()


@bp_cn52n.route('/dados_cn52n', methods=['GET'])
def obter_cn52n():
    return jsonify(ESTADO["cn52n"])
