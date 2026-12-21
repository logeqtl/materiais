import os
import sys
import subprocess
import time
import json
import csv
from urllib.parse import quote
from urllib.request import Request, urlopen
from threading import Timer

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
from modulos.base_materiais import iniciar_monitoramento_base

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
    # Compatibilidade com instalações anteriores, que mantinham o CSV na raiz.
    # Quando a nova base em /dados chegar, ela passa a ter prioridade.
    arquivo_materiais = ARQUIVO_MATERIAIS
    if not os.path.isfile(arquivo_materiais):
        arquivo_legado = os.path.join(BASE_DIR, "materiais.csv")
        if os.path.isfile(arquivo_legado):
            arquivo_materiais = arquivo_legado

    with open(arquivo_materiais, "r", encoding="utf-8-sig", newline="") as arquivo:
        leitor = csv.DictReader(arquivo, delimiter=";")
        for item in leitor:
            codigo = str(item.get("MATERIAL", "")).strip()
            if codigo:
                catalogo[codigo] = {
                    "descricao": str(item.get("DESCRICAO", "") or "").strip(),
                    "unidade": str(item.get("UNID", item.get("UNID.", "")) or "").strip(),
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
            resultado = list(linha[inicio:inicio + 9])
            resultado.extend([None] * max(0, 9 - len(resultado)))
            validacoes.append(_validar_condicional(area, linha, resultado, indices["qtd_solicitada"]))
        estado["validacoes"] = validacoes
        return validacoes
    except Exception:
        # EDIÇÃO DE DADOS NÃO DEVE SER PERDIDA SE A RECALCULAÇÃO DE COR FALHAR.
        return estado.get("validacoes")


def _resolver_estado_edicao(modulo):
    mapa = {
        "SHRPNT": "shrpnt", "MB52": "mb52", "CN52N": "cn52n",
        "ZMM": "zmm", "BASE": "base"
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
    coluna_sem_impacto_saldo = ''.join(ch for ch in nome_coluna_edicao if ch.isalnum()) in ('STATUS', 'VALIDOU')
    validacoes = _recalcular_validacoes_edicao(
        modulo, estado, invalidar_saldo=not (modulo == 'SHRPNT' and coluna_sem_impacto_saldo)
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
    colunas_sem_impacto_saldo = {
        i for i, nome in enumerate(cabecalhos_lote)
        if ''.join(ch for ch in normalizar_texto(nome) if ch.isalnum()) in ('STATUS', 'VALIDOU')
    }
    lote_somente_campos_sem_impacto = (
        modulo == 'SHRPNT' and bool(preparadas)
        and all(coluna in colunas_sem_impacto_saldo for _, coluna, _ in preparadas)
    )
    validacoes = _recalcular_validacoes_edicao(
        modulo, estado, invalidar_saldo=not lote_somente_campos_sem_impacto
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

def servidor_equatorial_ja_ativo(porta=5001):
    """Detecta uma instância ativa do Equatorial BI na porta configurada."""
    try:
        with urlopen(f"http://127.0.0.1:{porta}/", timeout=1.5) as resposta:
            conteudo = resposta.read(8192).decode("utf-8", errors="ignore").lower()
        return "equatorial bi" in conteudo
    except Exception:
        return False


def servidor_agenda_atualizado(porta=5001):
    try:
        with urlopen(f"http://127.0.0.1:{porta}/versao_atendimento", timeout=2) as resposta:
            dados = json.load(resposta)
        return dados.get("versao") == VERSAO_ATENDIMENTO and dados.get("raiz") == os.path.normcase(BASE_DIR)
    except Exception:
        return False


def porta_local_ocupada(porta=5001):
    """Verifica a porta sem matar o processo que a estiver utilizando."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", porta)) == 0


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


def localizar_navegador():
    """Localiza Edge primeiro e Chrome como alternativa."""
    caminhos = [
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("PROGRAMFILES", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("PROGRAMFILES", ""), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
    ]

    for caminho in caminhos:
        if caminho and os.path.isfile(caminho):
            return caminho
    return None


def _registrar_tela_cheia(mensagem):
    try:
        caminho = os.path.join(BASE_DIR, "log", "fullscreen_startup.log")
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, "a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {mensagem}\n")
    except Exception:
        pass


def listar_janelas_equatorial():
    """Retorna as janelas visíveis do Edge/Chrome que exibem o Equatorial BI."""
    if os.name != "nt":
        return []

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    encontrados = []
    ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.EnumWindows.argtypes = [ENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    def enumerar(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        titulo = ctypes.create_unicode_buffer(512)
        classe = ctypes.create_unicode_buffer(128)
        user32.GetWindowTextW(hwnd, titulo, len(titulo))
        user32.GetClassNameW(hwnd, classe, len(classe))
        if "equatorial bi" in titulo.value.casefold() and classe.value.startswith("Chrome_WidgetWin"):
            encontrados.append(hwnd)
        return True

    callback = ENUMPROC(enumerar)
    user32.EnumWindows(callback, 0)
    return encontrados


def localizar_janela_equatorial(timeout=25, janelas_anteriores=None):
    """Aguarda a nova janela do Equatorial BI aparecer no Edge/Chrome."""
    if os.name != "nt":
        return None
    anteriores = set(janelas_anteriores or [])
    limite = time.monotonic() + timeout
    ultima_lista = []

    while time.monotonic() < limite:
        ultima_lista = listar_janelas_equatorial()
        novas = [hwnd for hwnd in ultima_lista if hwnd not in anteriores]
        if novas:
            return novas[-1]
        time.sleep(0.25)

    # Se o navegador reutilizou uma janela existente, usa a janela já aberta.
    return ultima_lista[-1] if ultima_lista else None


def edge_debug_ativo(porta=9222):
    """Retorna os dados CDP do Edge compartilhado, se estiver ativo."""
    try:
        with urlopen(f"http://127.0.0.1:{porta}/json/version", timeout=1.5) as resposta:
            dados = json.loads(resposta.read().decode("utf-8", errors="replace"))
        navegador = str(dados.get("Browser", ""))
        return dados if dados.get("webSocketDebuggerUrl") and "Edg/" in navegador else None
    except Exception:
        return None


def edge_em_execucao():
    """Detecta Edge aberto sem CDP; não tenta anexar depuração retroativamente."""
    try:
        resultado = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq msedge.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        return "msedge.exe" in (resultado.stdout or "").lower()
    except Exception:
        return False


def abrir_aba_edge_compartilhado(url, porta=9222):
    """Abre uma ABA REAL na sessão Edge autenticada, já navegando para a URL."""
    # O CDP lê a URL até o primeiro '&'. Por isso, codifica-se a URL inteira
    # e acrescenta-se &for_tab para criar uma aba (não um frame about:blank).
    destino = quote(url, safe="")
    requisicao = Request(
        f"http://127.0.0.1:{porta}/json/new?{destino}&for_tab",
        data=b"",
        method="PUT",
    )
    with urlopen(requisicao, timeout=12) as resposta:
        alvo = json.loads(resposta.read().decode("utf-8", errors="replace"))
    if not alvo.get("id"):
        raise RuntimeError("EDGE NÃO RETORNOU O IDENTIFICADOR DA NOVA ABA.")
    return alvo


def _janela_ja_esta_em_tela_cheia(hwnd):
    """Evita enviar F11 novamente quando a janela já está em tela cheia."""
    if os.name != "nt" or not hwnd:
        return False
    import ctypes
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    rect = RECT()
    user32 = ctypes.windll.user32
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    largura = user32.GetSystemMetrics(0)
    altura = user32.GetSystemMetrics(1)
    return (rect.left <= 0 and rect.top <= 0 and
            rect.right >= largura - 2 and rect.bottom >= altura - 2)


def ativar_tela_cheia_f11(hwnd):
    """Ativa a janela e envia F11 somente se ela ainda não estiver em tela cheia."""
    if os.name != "nt" or not hwnd:
        return False

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    user32.AttachThreadInput.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]

    VK_F11 = 0x7A
    KEYEVENTF_KEYUP = 0x0002
    foreground = user32.GetForegroundWindow()
    foreground_tid = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    target_tid = user32.GetWindowThreadProcessId(hwnd, None)
    current_tid = kernel32.GetCurrentThreadId()
    anexados = []

    try:
        for tid in {foreground_tid, target_tid}:
            if tid and tid != current_tid and user32.AttachThreadInput(current_tid, tid, True):
                anexados.append(tid)

        user32.ShowWindow(hwnd, 3)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
        time.sleep(0.5)

        if _janela_ja_esta_em_tela_cheia(hwnd):
            _registrar_tela_cheia("JANELA JÁ ESTAVA EM TELA CHEIA; F11 NÃO FOI ALTERNADO.")
            return True

        user32.keybd_event(VK_F11, 0, 0, 0)
        time.sleep(0.12)
        user32.keybd_event(VK_F11, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.35)
        _registrar_tela_cheia("F11 ENVIADO PARA A JANELA DO EQUATORIAL BI.")
        return True
    finally:
        for tid in reversed(anexados):
            user32.AttachThreadInput(current_tid, tid, False)


def _perfil_edge_em_uso(perfil):
    """Detecta travas de perfil Chromium sem encerrar nenhum processo/janela."""
    return any(
        os.path.lexists(os.path.join(perfil, nome))
        for nome in ("SingletonLock", "SingletonCookie", "SingletonSocket")
    )


def selecionar_perfil_edge():
    """Escolhe um perfil livre para o Edge do Equatorial BI sem tocar no Edge pessoal."""
    base = os.path.join(BASE_DIR, "edge")
    candidatos = [
        base,
        base + "_EQTL",
        base + "_EQTL_2",
        base + "_EQTL_3",
        base + "_EQTL_4",
    ]
    for perfil in candidatos:
        if not _perfil_edge_em_uso(perfil):
            os.makedirs(perfil, exist_ok=True)
            return perfil
    # Último recurso: perfil adicional. Nunca tenta fechar uma sessão já aberta.
    perfil = base + "_EQTL_" + time.strftime("%Y%m%d_%H%M%S")
    os.makedirs(perfil, exist_ok=True)
    return perfil


def abrir_navegador():
    """Reutiliza CDP 9222 ou abre Edge dedicado sem fechar outras janelas Edge."""
    url = f"http://127.0.0.1:{PORTA_SERVIDOR}"
    porta = 9222
    navegador = localizar_navegador()

    try:
        if not navegador or "msedge.exe" not in navegador.lower():
            raise FileNotFoundError("MICROSOFT EDGE NÃO ENCONTRADO. A SESSÃO COMPARTILHADA EXIGE EDGE.")

        janelas_antes = listar_janelas_equatorial()
        debug = edge_debug_ativo(porta)

        if debug:
            _registrar_tela_cheia("EDGE CDP 9222 JÁ ATIVO. REUTILIZANDO A SESSÃO EXISTENTE.")
            abrir_aba_edge_compartilhado(url, porta)
        else:
            # IMPORTANTE: uma janela Edge comum não aceita CDP retroativamente.
            # Em vez de fechá-la, inicia-se uma SEGUNDA instância com perfil próprio.
            # Assim, janelas pessoais e demais aplicações permanecem intactas.
            perfil = selecionar_perfil_edge()
            _registrar_tela_cheia(
                f"EDGE SEM CDP DETECTADO. INICIANDO PERFIL DEDICADO: {perfil}. "
                "NENHUMA JANELA EXISTENTE SERÁ ENCERRADA."
            )
            # O servidor é iniciado pelo pythonw.exe com a janela oculta. Sem
            # STARTUPINFO explícito, alguns ambientes Windows propagam esse estado
            # para o processo GUI do Edge, causando uma janela preta/minimizada.
            # Aqui o Edge recebe explicitamente SW_SHOWNORMAL.
            inicio_edge = subprocess.STARTUPINFO()
            inicio_edge.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            inicio_edge.wShowWindow = 1  # SW_SHOWNORMAL
            subprocess.Popen(
                [
                    navegador,
                    f"--remote-debugging-port={porta}",
                    f"--user-data-dir={perfil}",
                    "--remote-allow-origins=*",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--new-window",
                    url,
                ],
                cwd=BASE_DIR,
                startupinfo=inicio_edge,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                close_fds=True,
            )
            _registrar_tela_cheia("EDGE INICIADO COM STARTUPINFO SW_SHOWNORMAL; SEM HERDAR ESTADO OCULTO DO PYTHONW.")

            limite = time.monotonic() + 25
            while time.monotonic() < limite:
                if edge_debug_ativo(porta):
                    break
                time.sleep(0.25)

            if not edge_debug_ativo(porta):
                raise RuntimeError(
                    "O EDGE DEDICADO NÃO DISPONIBILIZOU A PORTA 9222. "
                    "NENHUMA JANELA FOI FECHADA. VERIFIQUE SE A PORTA 9222 JÁ ESTÁ EM USO "
                    "OU SE O PERFIL DEDICADO ESTÁ BLOQUEADO."
                )
            _registrar_tela_cheia("EDGE DEDICADO ABERTO COM CDP 9222. OUTRAS JANELAS FORAM PRESERVADAS.")
            # O Edge recém-iniciado já recebeu a URL do aplicativo na linha de comando.

        hwnd = localizar_janela_equatorial(timeout=30, janelas_anteriores=janelas_antes)
        if hwnd:
            _registrar_tela_cheia("NAVEGADOR ABERTO EM JANELA NORMAL. TELA CHEIA FICA SOB CONTROLE DO USUÁRIO.")
        else:
            _registrar_tela_cheia("EQUATORIAL BI ABERTO. TELA CHEIA FICA SOB CONTROLE DO USUÁRIO.")
    except Exception as erro:
        _registrar_tela_cheia(f"FALHA AO ABRIR EDGE COMPARTILHADO: {type(erro).__name__}: {erro}")
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0, str(erro), "EQUATORIAL BI — FALHA AO ABRIR EDGE", 0x10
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
        resultado = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, 'py', 'shrpnt.py'), caminho_dados],
            cwd=BASE_DIR, capture_output=True, text=True, encoding='utf-8', errors='replace',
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

if __name__ == '__main__':
    try:
        iniciar_monitoramento_base(_carregar_materiais.cache_clear)
        # USA UMA PORTA NOVA PARA NÃO REUTILIZAR UMA INSTÂNCIA LEGADA NA 5000.
        # SE A PORTA ESTIVER OCUPADA POR UM SERVIDOR ANTIGO, PROCURA A PRÓXIMA LIVRE.
        PORTA_SERVIDOR = selecionar_porta_servidor(5001, 5050)
        _registrar_tela_cheia(
            f"BUILD={VERSAO_ATENDIMENTO} | RAIZ={BASE_DIR} | "
            f"PYTHON={sys.executable} | PORTA={PORTA_SERVIDOR}"
        )
        print(f"SERVIDOR EQUATORIAL BI NA PORTA {PORTA_SERVIDOR}")
        print("INTERFACE EM ./templates/index.html")

        if servidor_equatorial_ja_ativo(PORTA_SERVIDOR) and servidor_agenda_atualizado(PORTA_SERVIDOR):
            _registrar_tela_cheia("SERVIDOR EQUATORIAL BI ATUALIZADO JÁ ATIVO; REUTILIZANDO A INSTÂNCIA.")
            Timer(0.5, abrir_navegador).start()
        else:
            Timer(1.5, abrir_navegador).start()
            app.run(host='127.0.0.1', port=PORTA_SERVIDOR, debug=False)
    except Exception as erro_fatal:
        _registrar_tela_cheia(f"ERRO AO INICIAR SERVIDOR: {type(erro_fatal).__name__}: {erro_fatal}")
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, str(erro_fatal), "EQUATORIAL BI — ERRO AO INICIAR", 0x10)
            except Exception:
                pass
