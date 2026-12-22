import os
import sys
import subprocess
import time
import json
import csv
from urllib.request import urlopen

# As dependências são instaladas pelo instalar_dependencias.bat.
# Não executar pip automaticamente durante a abertura: pythonw + pip pode abrir
# uma janela de console preta no Windows. Em caso de instalação incompleta,
# exibir uma mensagem gráfica e encerrar de forma limpa.
try:
    import pythoncom
    import win32com.client
    import openpyxl
    from flask import Flask, request, jsonify, send_from_directory
    from flask_cors import CORS
except ImportError as erro_importacao:
    mensagem = (
        "FALTAM DEPENDÊNCIAS DO PROJETO: " + str(erro_importacao) +
        "\n\nExecute instalar_dependencias.bat e abra o painel novamente."
    )
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, mensagem, "EQUATORIAL BI — INSTALAÇÃO NECESSÁRIA", 0x10)
        except Exception:
            pass
    raise SystemExit(mensagem)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(BASE_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
PASTA_PY = os.path.join(BASE_DIR, "py")
if PASTA_PY not in sys.path:
    sys.path.insert(0, PASTA_PY)

from zps0001 import atualizar_arquivo as atualizar_arquivo_ajustes, executar_zps0001 as executar_importacao_zps0001

os.environ["SOLICITACAO_EDGE_PROFILE"] = r"C:\EDGE"

PASTA_MODULOS = os.path.join(BASE_DIR, "modulos")
PASTA_TEMPLATES = os.path.join(BASE_DIR, "templates")
os.makedirs(PASTA_MODULOS, exist_ok=True)
os.makedirs(PASTA_TEMPLATES, exist_ok=True)

from modulos.mod_shrpnt import bp_shrpnt
from modulos.mod_mb52 import bp_mb52
from modulos.mod_saldo import bp_saldo
from modulos.mod_cn52n import bp_cn52n
from modulos.mod_zmm import bp_zmm
from modulos.mod_base import bp_base
from modulos.mod_atualizacao import bp_atualizacao

from modulos.mod_atendimento import bp_atendimento, configurar_sessao, VERSAO_ATENDIMENTO

app = Flask(__name__, template_folder=PASTA_TEMPLATES, static_folder=os.path.join(BASE_DIR, "static"))
app.register_blueprint(bp_atendimento)
configurar_sessao(app)
app.config["TEMPLATES_AUTO_RELOAD"] = True
CORS(app)

# Registra cada aba/bloco como um módulo independente
app.register_blueprint(bp_shrpnt)
app.register_blueprint(bp_mb52)
app.register_blueprint(bp_saldo)
app.register_blueprint(bp_cn52n)
app.register_blueprint(bp_zmm)
app.register_blueprint(bp_base)
app.register_blueprint(bp_atualizacao)

from modulos.estado import ESTADO, normalizar_texto

from functools import lru_cache

PASTA_DADOS = os.path.join(BASE_DIR, "dados")
ARQUIVO_MATERIAIS = os.path.join(PASTA_DADOS, "materiais.csv")
AREA_PARA_COLUNA = {
    "SUBESTAÇÃO": "SUBESTACAO",
    "LD": "LINHAS",
    "AUTOMAÇÃO AT": "AUTOMACAO",
    "MANUTENÇÃO AT": "MANUTENÇÃO",
    "AUT. REGIONAIS": "AUTOMAÇÃO",
}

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
        from modulos.mod_cn52n import _validar_condicional, _indices_shrpnt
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
        "ZMM": "zmm", "AJUSTES": "ajustes_reserva", "BASE": "base"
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


@app.route('/ajustes_reserva/config', methods=['GET'])
def obter_config_ajustes_reserva():
    caminho = os.path.join(BASE_DIR, "json", "ajustes.json")
    try:
        with open(caminho, "r", encoding="utf-8") as arquivo:
            return jsonify(json.load(arquivo))
    except (OSError, ValueError) as erro:
        return jsonify({'erro': f'Não foi possível carregar json/ajustes.json: {erro}'}), 500


@app.route('/ajustes_reserva/aplicar', methods=['POST'])
def aplicar_padrao_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    estado = ESTADO.get('ajustes_reserva', {})
    linhas = estado.get('linhas', [])
    if not linhas:
        return jsonify({'erro': 'Não há linhas em AJUSTES RESERVA.'}), 400
    coluna = str(dados.get('coluna', '')).strip().upper()
    mapa = {'RECEBEDOR': 8, 'PT DESCARGA': 9, 'DEPOSITO': 6, 'LOTE': 7, 'DT NECESSIDADE': 10, 'DT. NECESSIDADE': 10, 'DATA NECESSIDADE': 10, 'DATA DA NECESSIDADE': 10}
    if coluna not in mapa:
        return jsonify({'erro': 'Coluna não permitida.'}), 400
    valor = str(dados.get('valor', '') or '').strip()
    if len(valor) > 500:
        return jsonify({'erro': 'Valor acima do limite.'}), 400
    for linha in linhas:
        while len(linha) < 11: linha.append('')
        linha[mapa[coluna]] = valor
    return jsonify({'ok': True, 'total': len(linhas)})


@app.route('/ajustes_reserva/quantidade', methods=['POST'])
def ajustar_quantidade_reserva():
    dados = request.get_json(silent=True) or {}
    estado = ESTADO.get('ajustes_reserva', {})
    linhas = estado.get('linhas', [])
    ativo = bool(dados.get('ativo'))
    if ativo:
        for linha in linhas:
            while len(linha) < 11: linha.append('')
            linha[5] = linha[2] if len(linha) > 2 else ''
    estado['qtd_reserva_ativa'] = ativo
    return jsonify({'ok': True, 'total': len(linhas), 'ativo': ativo})


@app.route('/ajustes_reserva/substituir', methods=['POST'])
def substituir_ajustes_reserva():
    """Recebe as linhas com divergências de VALIDAR para preparar a tabela AJUSTES RESERVA."""
    dados = request.get_json(silent=True) or {}
    linhas = dados.get('linhas')
    if not isinstance(linhas, list) or len(linhas) > 50000:
        return jsonify({'erro': 'LISTA DE LINHAS INVÁLIDA OU ACIMA DO LIMITE.'}), 400
    cabecalhos = ['MATERIAL', 'DESCRICAO', 'QTD SOLICITADA', 'RESERVA', 'ITEM RESERVA', 'QTD RESERVA', 'DEPOSITO', 'LOTE', 'RECEBEDOR', 'PT DESCARGA', 'DT NECESSIDADE']
    validacoes_recebidas = dados.get('validacoes', [])
    if not isinstance(validacoes_recebidas, list) or (validacoes_recebidas and len(validacoes_recebidas) != len(linhas)):
        return jsonify({'erro': 'VALIDAÇÕES DE AJUSTES INVÁLIDAS.'}), 400
    preparadas = []
    validacoes_ajustes = []
    for indice, linha in enumerate(linhas):
        if not isinstance(linha, list) or len(linha) not in (10, 11):
            return jsonify({'erro': 'CADA REGISTRO DEVE CONTER MATERIAL, DESCRICAO, QTD SOLICITADA, RESERVA, ITEM RESERVA, QTD RESERVA, DEPOSITO, LOTE, RECEBEDOR E PT DESCARGA.'}), 400
        valores = [str(valor).strip() if valor is not None else "" for valor in linha]
        preparadas.append(valores if len(valores) == 11 else valores + [''])
        origem = validacoes_recebidas[indice] if validacoes_recebidas else []
        # As marcações chegam na ordem das colunas de AJUSTES, desde MATERIAL.
        if not isinstance(origem, list):
            return jsonify({'erro': 'VALIDAÇÕES DE LINHA INVÁLIDAS.'}), 400
        validacoes_ajustes.append([v if isinstance(v, bool) else None for v in origem[:len(cabecalhos)]])
    ESTADO['ajustes_reserva'] = {
        'cabecalhos': cabecalhos,
        'linhas': preparadas,
        'validacoes': validacoes_ajustes,
        'validacao_inicio': 0,
        'qtd_reserva_ativa': False,
    }
    return jsonify({'ok': True, 'total': len(preparadas)})




@app.route('/ajustes_reserva/ajustar', methods=['POST'])
def executar_ajuste_reserva():
    """Aciona py/zps0001.py e atualiza dados/ajustes.xlsx sem abrir o Excel."""
    estado = ESTADO.get('ajustes_reserva', {})
    linhas_origem = estado.get('linhas', [])
    if not linhas_origem:
        return jsonify({'erro': 'NÃO HÁ LINHAS EM AJUSTES RESERVA PARA EXPORTAR.'}), 400

    # Ordem exigida pelo modelo ajustes.xlsx: A:H.
    indices = (3, 4, 5, 6, 7, 8, 9, 10)
    dados = []
    for linha in linhas_origem:
        valores = list(linha or [])
        registro = [
            valores[indice] if indice < len(valores) and valores[indice] is not None else ''
            for indice in indices
        ]
        # Linhas adicionadas, mas ainda totalmente vazias, não entram no Excel.
        if any(str(valor).strip() for valor in registro):
            dados.append(registro)
    if not dados:
        return jsonify({'erro': 'NÃO HÁ DADOS PREENCHIDOS NAS COLUNAS DE AJUSTE.'}), 400

    try:
        # Primeiro salva e fecha o XLSX local. Só depois inicia a importação SAP.
        resultado = atualizar_arquivo_ajustes(dados)
    except Exception as erro:
        return jsonify({
            'erro': f'FALHA AO ATUALIZAR dados/ajustes.xlsx: {type(erro).__name__}: {erro}'
        }), 500

    try:
        resultado_sap = executar_importacao_zps0001(resultado['arquivo'])
    except Exception as erro:
        return jsonify({
            'erro': (
                'O ARQUIVO dados/ajustes.xlsx FOI SALVO, MAS A IMPORTAÇÃO NO SAP '
                f'ZPS0001 NÃO FOI CONCLUÍDA: {type(erro).__name__}: {erro}. '
                'Consulte log/zps0001.log.'
            ),
            'planilha_salva': True,
            'arquivo': 'dados/ajustes.xlsx',
        }), 500

    return jsonify({
        'ok': True,
        'total': resultado['total'],
        'arquivo': 'dados/ajustes.xlsx',
        'filtros_limpos': resultado['filtros_limpos'],
        'sap': resultado_sap,
        'mensagem': 'AJUSTES.XLSX SALVO E COMANDO CARREGAR ARQUIVO ACIONADO NO SAP ZPS0001.',
    })


@app.route('/ajustes_reserva/adicionar-linha', methods=['POST'])
def adicionar_linha_ajustes_reserva():
    estado = ESTADO.setdefault('ajustes_reserva', {})
    cabecalhos = estado.setdefault('cabecalhos', [
        'MATERIAL', 'DESCRICAO', 'QTD SOLICITADA', 'RESERVA',
        'ITEM RESERVA', 'QTD RESERVA', 'DEPOSITO', 'LOTE',
        'RECEBEDOR', 'PT DESCARGA', 'DT NECESSIDADE',
    ])
    linhas = estado.setdefault('linhas', [])
    validacoes = estado.setdefault('validacoes', [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    if len(validacoes) > len(linhas):
        del validacoes[len(linhas):]
    linha = [''] * len(cabecalhos)
    linhas.append(linha)
    validacoes.append([])
    return jsonify({'ok': True, 'linha': len(linhas) - 1, 'total': len(linhas)})


@app.route('/ajustes_reserva/excluir-linha', methods=['POST'])
def excluir_linha_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    try:
        indice = int(dados.get('linha'))
    except (TypeError, ValueError):
        return jsonify({'erro': 'ÍNDICE DE LINHA INVÁLIDO.'}), 400

    estado = ESTADO.get('ajustes_reserva', {})
    linhas = estado.get('linhas', [])
    if indice < 0 or indice >= len(linhas):
        return jsonify({'erro': 'LINHA NÃO ENCONTRADA.'}), 404

    validacoes = estado.setdefault('validacoes', [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    linhas.pop(indice)
    validacoes.pop(indice)
    return jsonify({'ok': True, 'excluidas': 1, 'total': len(linhas)})


@app.route('/ajustes_reserva/excluir-linhas', methods=['POST'])
def excluir_linhas_ajustes_reserva():
    dados = request.get_json(silent=True) or {}
    indices = dados.get('linhas')
    if not isinstance(indices, list) or not indices:
        return jsonify({'erro': 'NENHUMA LINHA FOI INFORMADA PARA EXCLUSÃO.'}), 400

    estado = ESTADO.get('ajustes_reserva', {})
    linhas = estado.get('linhas', [])
    validacoes = estado.setdefault('validacoes', [])
    while len(validacoes) < len(linhas):
        validacoes.append([])
    if len(validacoes) > len(linhas):
        del validacoes[len(linhas):]
    try:
        indices_unicos = sorted({int(indice) for indice in indices}, reverse=True)
    except (TypeError, ValueError):
        return jsonify({'erro': 'LISTA DE ÍNDICES INVÁLIDA.'}), 400

    if any(indice < 0 or indice >= len(linhas) for indice in indices_unicos):
        return jsonify({'erro': 'UMA OU MAIS LINHAS NÃO FORAM ENCONTRADAS.'}), 404

    for indice in indices_unicos:
        linhas.pop(indice)
        if indice < len(validacoes):
            validacoes.pop(indice)
    return jsonify({'ok': True, 'excluidas': len(indices_unicos), 'total': len(linhas)})


@app.route('/editar_celula', methods=['POST'])
def editar_celula():
    """Atualiza uma célula e recalcula a cor das validações SHRPNT."""
    dados = request.get_json(silent=True) or {}
    modulo = str(dados.get('modulo', '')).strip().upper()
    chave, estado = _resolver_estado_edicao(modulo)
    if not chave:
        return jsonify({'erro': 'MÓDULO INVÁLIDO.'}), 400
    try:
        linha, coluna, valor = _validar_alteracao(estado, dados)
    except IndexError as erro:
        return jsonify({'erro': str(erro)}), 404
    except OverflowError as erro:
        return jsonify({'erro': str(erro)}), 413
    except ValueError as erro:
        return jsonify({'erro': str(erro)}), 400
    cabecalhos_edicao = estado.get('cabecalhos', [])
    nome_coluna_edicao = normalizar_texto(cabecalhos_edicao[coluna]) if coluna < len(cabecalhos_edicao) else ''
    if modulo == 'SHRPNT' and nome_coluna_edicao == 'STATUS':
        if normalizar_texto(valor) not in ('ENCAMINHAR', 'SEM SALDO', 'ANALISAR'):
            return jsonify({'erro': 'STATUS PERMITIDO: ENCAMINHAR, SEM SALDO OU ANALISAR.'}), 400
    if modulo == 'SHRPNT' and estado.get('manual'):
        cab = estado.get('cabecalhos', [])
        controladas = {'CENTRO WMS', 'EMPREITEIRA', 'REGIONAL/ PARCEIRA'}
        nome_coluna = str(cab[coluna]).strip().upper() if coluna < len(cab) else ''
        if nome_coluna in controladas:
            return jsonify({'erro': 'ESTA COLUNA É CONTROLADA PELO CADASTRO. USE O DROPDOWN.'}), 400
        if nome_coluna == 'VALIDOU?' and valor.upper() not in ('SIM', 'NÃO', 'NAO'):
            return jsonify({'erro': 'SELECIONE SIM OU NÃO NO MENU VALIDOU?'}), 400
        if nome_coluna == 'VALIDOU?' and valor.upper() == 'NAO':
            valor = 'NÃO'
    estado['linhas'][linha][coluna] = valor
    if modulo == 'SHRPNT' and estado.get('manual'):
        cab = estado.get('cabecalhos', [])
        nome_coluna = str(cab[coluna]).strip().upper() if coluna < len(cab) else ''
        if nome_coluna == 'MATERIAL':
            _preencher_material(estado, linha)
    altera_fator_saldo = modulo == 'SHRPNT' and _coluna_afeta_calculo_saldo(nome_coluna_edicao)
    validacoes = _recalcular_validacoes_edicao(
        modulo, estado, invalidar_saldo=altera_fator_saldo
    )
    return jsonify({'ok': True, 'modulo': modulo, 'linha': linha, 'coluna': coluna, 'valor': valor, 'validacoes': validacoes})


@app.route('/editar_celulas', methods=['POST'])
def editar_celulas():
    """Aplica um lote de alterações como colagem de intervalo do Excel."""
    dados = request.get_json(silent=True) or {}
    modulo = str(dados.get('modulo', '')).strip().upper()
    chave, estado = _resolver_estado_edicao(modulo)
    if not chave:
        return jsonify({'erro': 'MÓDULO INVÁLIDO.'}), 400
    alteracoes = dados.get('alteracoes')
    if not isinstance(alteracoes, list) or not alteracoes:
        return jsonify({'erro': 'NENHUMA CÉLULA FOI INFORMADA.'}), 400
    if len(alteracoes) > 50000:
        return jsonify({'erro': 'LIMITE DE 50.000 CÉLULAS POR COLAGEM EXCEDIDO.'}), 413

    # Validação em massa: altera exclusivamente VALIDOU? nas linhas existentes.
    # Não recalcula saldo, cadastro ou CN52N, pois seus dados não mudaram.
    if dados.get('validar_visiveis') is True:
        cab = estado.get('cabecalhos', [])
        coluna = next((i for i, c in enumerate(cab) if ''.join(ch for ch in normalizar_texto(c) if ch.isalnum()) == 'VALIDOU'), -1)
        if modulo != 'SHRPNT' or coluna < 0:
            return jsonify({'erro': 'COLUNA VALIDOU? NÃO DISPONÍVEL.'}), 400
        linhas = estado.get('linhas', [])
        indices = set()
        for item in alteracoes:
            if not isinstance(item, dict):
                return jsonify({'erro': 'ALTERAÇÃO INVÁLIDA.'}), 400
            i = item.get('linha')
            if type(i) is not int or not 0 <= i < len(linhas) or item.get('coluna') != coluna or item.get('valor') != 'SIM' or coluna >= len(linhas[i]):
                return jsonify({'erro': 'ALTERAÇÃO INVÁLIDA.'}), 400
            indices.add(i)
        resultado = []
        for i in sorted(indices):
            if normalizar_texto(linhas[i][coluna]) != 'SIM':
                linhas[i][coluna] = 'SIM'
                resultado.append({'linha': i, 'coluna': coluna, 'valor': 'SIM'})
        return jsonify({'ok': True, 'total': len(resultado), 'alteracoes': resultado})

    # A GRADE MANUAL PODE RECEBER MAIS LINHAS DO QUE AS QUE JÁ EXISTEM.
    # A COLAGEM CRIA AS LINHAS NECESSÁRIAS ANTES DE APLICAR O LOTE.
    preparadas = []
    linhas_originais = len(estado.get('linhas', []))
    try:
        indices_linha = []
        for item in alteracoes:
            if not isinstance(item, dict):
                raise ValueError('FORMATO DE CÉLULA INVÁLIDO.')
            try:
                linha = int(item.get('linha'))
                coluna = int(item.get('coluna'))
            except (TypeError, ValueError):
                raise ValueError('ÍNDICE DE LINHA OU COLUNA INVÁLIDO.')
            if linha < 0 or coluna < 0 or coluna >= len(estado.get('cabecalhos', [])):
                raise ValueError('ÍNDICE DE LINHA OU COLUNA INVÁLIDO.')
            valor = item.get('valor', '')
            if isinstance(valor, (dict, list)) or len(str(valor or '')) > 10000:
                raise ValueError('VALOR DE CÉLULA INVÁLIDO OU EXCEDE O LIMITE PERMITIDO.')
            indices_linha.append(linha)

        maior_linha = max(indices_linha, default=-1)
        if maior_linha >= linhas_originais:
            if modulo != 'SHRPNT' or not estado.get('manual'):
                raise IndexError('LINHA NÃO ENCONTRADA.')
            if maior_linha >= 10000:
                raise OverflowError('LIMITE DE 10.000 LINHAS POR COLAGEM EXCEDIDO.')
            cabecalhos = estado.get('cabecalhos', [])
            while len(estado['linhas']) <= maior_linha:
                nova = [''] * len(cabecalhos)
                idx_validou = next((i for i,c in enumerate(cabecalhos) if ''.join(ch for ch in str(c).upper() if ch.isalnum()) == 'VALIDOU'), -1)
                if idx_validou >= 0:
                    nova[idx_validou] = 'NÃO'
                estado['linhas'].append(nova)
                estado.setdefault('parciais', []).append(False)
                estado.setdefault('validacoes', []).append([])
                estado.setdefault('chaves', []).append(f'MANUAL:{len(estado["linhas"])}')

        cabecalhos_lote = estado.get('cabecalhos', [])
        indice_status_lote = next((i for i, nome in enumerate(cabecalhos_lote) if normalizar_texto(nome) == 'STATUS'), -1)
        for item in alteracoes:
            linha_previa, coluna_previa, valor_previo = _validar_alteracao(estado, item)
            if modulo == 'SHRPNT' and coluna_previa == indice_status_lote:
                if normalizar_texto(valor_previo) not in ('ENCAMINHAR', 'SEM SALDO', 'ANALISAR'):
                    raise ValueError('STATUS PERMITIDO: ENCAMINHAR, SEM SALDO OU ANALISAR.')
            preparadas.append((linha_previa, coluna_previa, valor_previo))
    except IndexError as erro:
        return jsonify({'erro': str(erro)}), 404
    except OverflowError as erro:
        return jsonify({'erro': str(erro)}), 413
    except ValueError as erro:
        return jsonify({'erro': str(erro)}), 400

    for linha, coluna, valor in preparadas:
        estado['linhas'][linha][coluna] = valor
    if modulo == 'SHRPNT' and estado.get('manual'):
        cabecalhos = estado.get('cabecalhos', [])
        idx_material = next((i for i,c in enumerate(cabecalhos) if str(c).strip().upper() == 'MATERIAL'), -1)
        linhas_material = {l for l, c, _ in preparadas if c == idx_material} if idx_material >= 0 else set()
        for linha_idx in linhas_material:
            _preencher_material(estado, linha_idx)
        for linha_idx in range(linhas_originais, len(estado.get('linhas', []))):
            _preencher_area_linha(estado, linha_idx)
        try:
            from modulos.mod_shrpnt import carregar_cadastros
            cab = estado.get('cabecalhos', [])
            area = estado.get('area', '')
            idx_centro = next((i for i,c in enumerate(cab) if str(c).strip().upper() == 'CENTRO WMS'), -1)
            idx_emp = next((i for i,c in enumerate(cab) if str(c).strip().upper() == 'EMPREITEIRA'), -1)
            idx_reg = next((i for i,c in enumerate(cab) if str(c).strip().upper() == 'REGIONAL/ PARCEIRA'), -1)
            if idx_centro >= 0 and (idx_emp >= 0 or idx_reg >= 0):
                cadastro = carregar_cadastros()
                tipo, idx_nome, campo = ('empreiteiras', idx_emp, 'empreiteira') if idx_emp >= 0 else ('regionais_parceiras', idx_reg, 'regional_parceira')
                normalizar = lambda valor: ' '.join(str(valor or '').replace('\\xa0', ' ').split()).casefold()
                area_key = normalizar(area)
                mapa = {
                    normalizar(x.get(campo)): x.get('centro_wms', '')
                    for x in cadastro[tipo]
                    if any(normalizar(a) == area_key for a in x.get('areas', []))
                }
                for row in estado['linhas']:
                    nome = str(row[idx_nome] or '').replace('\\xa0', ' ').strip()
                    chave = normalizar(nome)
                    if chave and chave not in mapa:
                        return jsonify({'erro': f'OPÇÃO DE CADASTRO NÃO PERMITIDA PARA {area}: {nome}'}), 400
                    row[idx_centro] = mapa.get(chave, '')
        except (OSError, ValueError, KeyError) as erro:
            return jsonify({'erro': f'FALHA AO VALIDAR CADASTRO JSON: {erro}'}), 500
    lote_altera_fator_saldo = (
        modulo == 'SHRPNT' and any(
            _coluna_afeta_calculo_saldo(cabecalhos_lote[coluna])
            for _, coluna, _ in preparadas
        )
    )
    validacoes = _recalcular_validacoes_edicao(
        modulo, estado, invalidar_saldo=lote_altera_fator_saldo
    )
    return jsonify({
        'ok': True,
        'modulo': modulo,
        'total': len(preparadas),
        'alteracoes': [{'linha': l, 'coluna': c, 'valor': v} for l, c, v in preparadas],
        'validacoes': validacoes
    })

@app.route('/img/<path:filename>')
def imagem_raiz(filename):
    pasta_imagens = os.path.join(BASE_DIR, "img")
    return send_from_directory(pasta_imagens, filename)

@app.route('/favicon.ico')
def favicon():
    resp = send_from_directory(PASTA_TEMPLATES, "solicitar.ico", mimetype="image/vnd.microsoft.icon")
    resp.headers['Cache-Control'] = 'public, max-age=86400'
    return resp


@app.route('/')
def home():
    resp = send_from_directory(PASTA_TEMPLATES, "index.html")
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp

@app.route('/__local/focar-painel', methods=['POST'])
def focar_painel_existente():
    """Pede à instância proprietária para trazer o painel já aberto para frente."""
    try:
        from modulos.playwright_edge import executar_no_edge

        endereco = f"http://{request.host}"

        def focar(browser, context):
            pagina = next(
                (p for p in context.pages if not p.is_closed() and p.url.rstrip("/") == endereco.rstrip("/")),
                None,
            )
            paginas_abertas = [p for p in context.pages if not p.is_closed()]
            if pagina is None:
                pagina = next((p for p in paginas_abertas if _aba_edge_vazia(p)), None)
            # launch_persistent_context pode devolver uma página inicial que não é
            # literalmente about:blank (por exemplo, chrome://newtab). Igual ao ATD,
            # reutilizamos a primeira página existente em vez de criar uma segunda.
            if pagina is None:
                pagina = paginas_abertas[0] if paginas_abertas else context.new_page()
            if pagina.url.rstrip("/") != endereco.rstrip("/"):
                pagina.goto(endereco, wait_until="domcontentloaded", timeout=45000)
            _fechar_abas_vazias_extras(context, pagina)
            pagina.bring_to_front()
            return pagina.url

        url = executar_no_edge(focar, timeout=30)
        return jsonify({"ok": True, "url": url})
    except Exception as erro:
        return jsonify({"ok": False, "erro": f"{type(erro).__name__}: {erro}"}), 500

def servidor_equatorial_ja_ativo(porta=5001):
    """Detecta esta aplicação pela rota de versão e pela raiz real do projeto."""
    try:
        with urlopen(f"http://127.0.0.1:{porta}/versao_atendimento", timeout=0.35) as resposta:
            dados = json.load(resposta)
        raiz_remota = os.path.normcase(os.path.realpath(str(dados.get("raiz", ""))))
        raiz_local = os.path.normcase(os.path.realpath(BASE_DIR))
        return bool(raiz_remota and raiz_remota == raiz_local)
    except Exception:
        return False


def servidor_agenda_atualizado(porta=5001):
    try:
        with urlopen(f"http://127.0.0.1:{porta}/versao_atendimento", timeout=0.35) as resposta:
            dados = json.load(resposta)
        raiz_remota = os.path.normcase(os.path.realpath(str(dados.get("raiz", ""))))
        raiz_local = os.path.normcase(os.path.realpath(BASE_DIR))
        return dados.get("versao") == VERSAO_ATENDIMENTO and raiz_remota == raiz_local
    except Exception:
        return False


def porta_local_ocupada(porta=5001):
    """Verifica a porta sem matar o processo que a estiver utilizando."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.08)
        return sock.connect_ex(("127.0.0.1", porta)) == 0


def localizar_instancia_deste_projeto(inicial=5001, final=5050):
    """Localiza instância deste projeto sem aguardar timeout HTTP em portas fechadas.

    A versão anterior consultava /versao_atendimento em 50 portas com timeout de
    0,7 s cada, podendo atrasar o painel em até 35 segundos. Agora faz primeiro
    uma conexão TCP muito curta e só consulta HTTP nas portas realmente abertas.
    """
    import socket
    raiz_local = os.path.normcase(os.path.realpath(BASE_DIR))
    for porta in range(int(inicial), int(final) + 1):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(0.025)
            if sock.connect_ex(("127.0.0.1", porta)) != 0:
                continue
        except OSError:
            continue
        finally:
            try:
                sock.close()
            except Exception:
                pass
        try:
            with urlopen(f"http://127.0.0.1:{porta}/versao_atendimento", timeout=0.20) as resposta:
                dados = json.load(resposta)
            raiz_remota = os.path.normcase(os.path.realpath(str(dados.get("raiz", ""))))
            if raiz_remota == raiz_local:
                return porta, str(dados.get("versao", "desconhecida"))
        except Exception:
            continue
    return None


def focar_instancia_existente(porta):
    """Foca o painel existente sem iniciar outro navegador/perfil."""
    from urllib.request import Request, urlopen
    requisicao = Request(
        f"http://127.0.0.1:{porta}/__local/focar-painel",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(requisicao, timeout=35) as resposta:
        resposta.read()


def selecionar_porta_servidor(inicial=5001, final=5050):
    """Escolhe uma porta livre; só reutiliza uma instância que tenha a API da agenda."""
    for porta in range(int(inicial), int(final) + 1):
        if not porta_local_ocupada(porta):
            return porta
        if servidor_equatorial_ja_ativo(porta):
            if servidor_agenda_atualizado(porta):
                return porta
            _registrar_tela_cheia(
                f"INSTÂNCIA ANTIGA DETECTADA NA PORTA {porta}; NÃO SERÁ REUTILIZADA."
            )
    raise RuntimeError(
        f"NENHUMA PORTA LIVRE ENTRE {inicial} E {final}. "
        "FECHE OUTRO APLICATIVO QUE ESTEJA UTILIZANDO ESSAS PORTAS."
    )


def _registrar_tela_cheia(mensagem):
    try:
        caminho = os.path.join(BASE_DIR, "log", "fullscreen_startup.log")
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {mensagem}\n")
    except Exception:
        pass


def _aba_edge_vazia(pagina):
    """Identifica páginas internas/vazias criadas automaticamente pelo Edge."""
    try:
        url = (pagina.url or "").strip().lower()
        if url in ("", "about:blank", "about:blank#blocked", "data:,",
                   "edge://newtab", "edge://newtab/", "chrome://newtab", "chrome://newtab/",
                   "edge://welcome", "edge://welcome/", "edge://new-tab-page/",
                   "chrome://new-tab-page/"):
            return True
        if url.startswith(("edge://newtab/", "edge://welcome/", "chrome://newtab/",
                           "edge://new-tab-page/", "chrome://new-tab-page/",
                           "chrome-search://local-ntp/")):
            return True
        if "ntp.msn.com/edge/ntp" in url:
            return True
        return False
    except Exception:
        return False


def _fechar_abas_vazias_extras(context, pagina_principal):
    """Remove somente abas vazias duplicadas; nunca fecha abas SAP/usuário."""
    for outra in list(context.pages):
        try:
            if outra is not pagina_principal and not outra.is_closed() and _aba_edge_vazia(outra):
                outra.close()
        except Exception:
            pass


def abrir_navegador():
    """Abre/reutiliza o painel na sessão C:\\EDGE sem pausas artificiais."""
    url = f"http://127.0.0.1:{PORTA_SERVIDOR}"
    try:
        from modulos.playwright_edge import executar_no_edge, PERFIL_EDGE

        def abrir_painel(browser, context):
            paginas = [pagina for pagina in context.pages if not pagina.is_closed()]
            page = next((pagina for pagina in paginas if pagina.url.rstrip("/") == url.rstrip("/")), None)
            if page is None:
                page = next((pagina for pagina in paginas if _aba_edge_vazia(pagina)), None)
            # Se o perfil restaurou uma tela SAP, não a substitui: cria somente
            # a aba do painel, sem esperar vários segundos nem duplicar newtab.
            if page is None:
                page = context.new_page()
            if page.url.rstrip("/") != url.rstrip("/"):
                ultimo_erro = None
                for tentativa in range(1, 8):
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=5000)
                        ultimo_erro = None
                        break
                    except Exception as erro_navegacao:
                        ultimo_erro = erro_navegacao
                        time.sleep(0.15)
                if ultimo_erro is not None:
                    raise RuntimeError(f"O servidor local não respondeu em {url}: {ultimo_erro}") from ultimo_erro
            _fechar_abas_vazias_extras(context, page)
            page.bring_to_front()
            return page.url

        endereco = executar_no_edge(abrir_painel, timeout=30)
        _registrar_tela_cheia(
            f"PAINEL ABERTO/REUTILIZADO. PERFIL={PERFIL_EDGE}. URL={endereco}. "
            "INICIALIZAÇÃO SEM ESPERA FIXA."
        )
        return True
    except Exception as erro:
        _registrar_tela_cheia(
            f"FALHA AO INICIAR/ANEXAR EDGE PLAYWRIGHT C:\\EDGE: {type(erro).__name__}: {erro}"
        )
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    str(erro) + "\n\nSe C:\\EDGE já estiver aberto, o projeto tentará conectar à sessão ativa. "
                    "Não apague a pasta C:\\EDGE.",
                    "SOLICITAÇÃO DE MATERIAIS — EDGE",
                    0x10,
                )
            except Exception:
                pass


@app.route('/shrpnt/enviar', methods=['POST'])
def enviar_shrpnt_sharepoint():
    """Executa py/shrpnt.py com as linhas visíveis enviadas pela interface."""
    dados = request.get_json(silent=True) or {}
    linhas = dados.get('linhas')
    if not isinstance(linhas, list) or not linhas:
        return jsonify({'erro': 'NÃO HÁ LINHAS VISÍVEIS PARA ENVIAR.'}), 400
    largura = len(linhas[0]) if isinstance(linhas[0], list) else 0
    if len(linhas) > 5000 or not 1 <= largura <= 50 or any(not isinstance(linha, list) or len(linha) != largura for linha in linhas):
        return jsonify({'erro': 'DADOS INVÁLIDOS. AS LINHAS PRECISAM TER A MESMA QUANTIDADE DE COLUNAS.'}), 400

    pasta_atd = os.path.join(BASE_DIR, 'atd')
    os.makedirs(pasta_atd, exist_ok=True)
    caminho_dados = os.path.join(pasta_atd, f'shrpnt_envio_{os.getpid()}_{time.time_ns()}.json')
    try:
        with open(caminho_dados, 'w', encoding='utf-8') as arquivo:
            json.dump({'linhas': linhas}, arquivo, ensure_ascii=False)
        resultado = executar_subprocesso(
            [sys.executable, os.path.join(BASE_DIR, 'py', 'shrpnt.py'), caminho_dados],
            cwd=BASE_DIR, text=True, encoding='utf-8', errors='replace',
            timeout=360, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        )
        if resultado.returncode:
            try:
                with open(os.path.join(BASE_DIR, 'log', 'shrpnt.log'), 'r', encoding='utf-8') as log_file:
                    detalhe = log_file.read()[-5000:]
            except Exception:
                detalhe = resultado.stderr or resultado.stdout or 'Verifique log/shrpnt.log.'
            return jsonify({'erro': 'FALHA NO ENVIO AO SHAREPOINT. ' + detalhe}), 500
        return jsonify({'sucesso': True, 'total': len(linhas), 'mensagem': 'ENVIO CONCLUÍDO.'})
    except subprocess.TimeoutExpired:
        return jsonify({'erro': 'TEMPO LIMITE EXCEDIDO. VERIFIQUE log/shrpnt.log E O ESTADO DO SHAREPOINT.'}), 504
    except Exception as erro:
        return jsonify({'erro': f'FALHA AO INICIAR shrpnt.py: {type(erro).__name__}: {erro}'}), 500
    finally:
        try:
            if os.path.exists(caminho_dados):
                os.remove(caminho_dados)
        except OSError:
            pass

from modulos.gerenciador_processos import configurar_cancelamento, executar_subprocesso
configurar_cancelamento(app)

if __name__ == '__main__':
    try:
        # Antes de escolher uma porta livre, procura qualquer instância desta
        # mesma pasta. Isso evita criar servidores/Edges paralelos em 5002, 5003...
        # quando uma execução anterior ainda está ativa em 5001.
        inicio_verificacao = time.monotonic()
        existente = localizar_instancia_deste_projeto(5001, 5050)
        _registrar_tela_cheia(
            f"VERIFICAÇÃO DE INSTÂNCIA CONCLUÍDA EM {(time.monotonic() - inicio_verificacao):.3f}s."
        )
        if existente:
            porta_existente, versao_existente = existente
            _registrar_tela_cheia(
                f"INSTÂNCIA DO MESMO PROJETO JÁ ATIVA NA PORTA {porta_existente}; "
                f"VERSÃO ATIVA={versao_existente}; VERSÃO LOCAL={VERSAO_ATENDIMENTO}. "
                "NENHUM NOVO EDGE SERÁ INICIADO."
            )
            try:
                focar_instancia_existente(porta_existente)
            except Exception as erro:
                _registrar_tela_cheia(
                    f"NÃO FOI POSSÍVEL FOCAR A INSTÂNCIA EXISTENTE: {type(erro).__name__}: {erro}"
                )
            if versao_existente != VERSAO_ATENDIMENTO and os.name == "nt":
                try:
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(
                        0,
                        "O SOLICITAÇÃO DE MATERIAIS já está aberto em uma versão anterior.\n\n"
                        "A janela existente foi reutilizada para evitar abrir um segundo Edge. "
                        "Para carregar esta atualização, feche a aplicação anterior e execute solicitar.vbs novamente.",
                        "SOLICITAÇÃO DE MATERIAIS — JÁ EM EXECUÇÃO",
                        0x30,
                    )
                except Exception:
                    pass
        else:
            PORTA_SERVIDOR = selecionar_porta_servidor(5001, 5050)
            _registrar_tela_cheia(
                f"BUILD={VERSAO_ATENDIMENTO} | RAIZ={BASE_DIR} | "
                f"PYTHON={sys.executable} | PORTA={PORTA_SERVIDOR}"
            )
            print(f"SERVIDOR EQUATORIAL BI NA PORTA {PORTA_SERVIDOR}")
            print("INTERFACE EM ./templates/index.html")
            _registrar_tela_cheia("PAINEL: SERVIDOR FLASK INICIANDO; EDGE SERÁ CONECTADO EM SEGUNDO PLANO.")
            from modulos.ciclo_painel import servir
            servir(app, PORTA_SERVIDOR, abrir_navegador, _registrar_tela_cheia)
    except Exception as erro_fatal:
        _registrar_tela_cheia(f"ERRO AO INICIAR SERVIDOR: {type(erro_fatal).__name__}: {erro_fatal}")
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, str(erro_fatal), "EQUATORIAL BI — ERRO AO INICIAR", 0x10)
            except Exception:
                pass
