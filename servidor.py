# -*- coding: utf-8 -*-
"""Servidor Flask do SOLICITAÇÃO DE MATERIAIS V2 (um único usuário por computador)."""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

# As dependências são instaladas pelo instalar_dependencias.bat.
# Não executar pip automaticamente durante a abertura: pythonw + pip pode abrir
# uma janela de console preta no Windows. Em caso de instalação incompleta,
# exibir uma mensagem gráfica e encerrar de forma limpa.
try:
    from flask import Flask, jsonify, request, send_from_directory
    from flask_cors import CORS
except ImportError as erro_importacao:
    mensagem = (
        "FALTAM DEPENDÊNCIAS DO PROJETO: " + str(erro_importacao) +
        "\n\nExecute instalar_dependencias.bat e abra o painel novamente."
    )
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, mensagem, "EQUATORIAL BI - INSTALAÇÃO NECESSÁRIA", 0x10)
        except Exception:
            pass
    raise SystemExit(mensagem)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

try:
    from api.ajustes import bp_ajustes
    from api.atendimento import VERSAO_ATENDIMENTO, bp_atendimento, configurar_sessao
    from api.atualizacao import bp_atualizacao
    from api.cn52n import bp_cn52n
    from api.mb52 import bp_mb52
    from api.saldo import bp_saldo
    from api.shrpnt import bp_shrpnt
    from core.config import SERVER_PORT_RANGE, get
    from core.log import configurar_logging, get_logger
    from core.tasks import cancelar_tarefa, encerrar_tarefas_ativas, processar_finalizador
except Exception as erro_importacao:
    mensagem = (
        "FALHA AO CARREGAR OS MÓDULOS DO PROJETO: " + f"{type(erro_importacao).__name__}: {erro_importacao}" +
        "\n\nExecute instalar_dependencias.bat e abra o painel novamente."
    )
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, mensagem, "EQUATORIAL BI - ERRO AO INICIAR", 0x10)
        except Exception:
            pass
    raise SystemExit(mensagem)

configurar_logging()
log = get_logger(__name__)

PASTA_TEMPLATES = os.path.join(BASE_DIR, "templates")
PASTA_STATIC = os.path.join(BASE_DIR, "static")

app = Flask(__name__, template_folder=PASTA_TEMPLATES, static_folder=PASTA_STATIC)
app.register_blueprint(bp_atendimento)
configurar_sessao(app)
app.config["TEMPLATES_AUTO_RELOAD"] = True


def _origens_cors():
    origens = get("server.cors_origins", ["*"]) or ["*"]
    resultado = []
    for origem in origens:
        texto = str(origem).strip()
        if not texto:
            continue
        if texto == "*":
            return "*"
        # Converte curingas de porta ("http://127.0.0.1:*") em expressão regular.
        resultado.append("^" + re.escape(texto).replace(r"\*", r"\d*") + "$")
    return resultado or "*"


CORS(app, resources={r"/*": {"origins": _origens_cors()}})

# Registra cada aba/bloco como um módulo independente
app.register_blueprint(bp_shrpnt)
app.register_blueprint(bp_mb52)
app.register_blueprint(bp_saldo)
app.register_blueprint(bp_cn52n)
app.register_blueprint(bp_atualizacao)
app.register_blueprint(bp_ajustes)


# =============================================================================
# ROTAS BÁSICAS
# =============================================================================

@app.route("/favicon.ico")
def favicon():
    resp = send_from_directory(PASTA_TEMPLATES, "solicitar.ico", mimetype="image/vnd.microsoft.icon")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/")
def home():
    resp = send_from_directory(PASTA_TEMPLATES, "index.html")
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return resp


# =============================================================================
# TAREFAS ASSÍNCRONAS (polling do front-end)
# =============================================================================

@app.route("/task/<task_id>", methods=["GET"])
def consultar_tarefa(task_id):
    task = processar_finalizador(task_id)
    if task is None:
        return jsonify({"erro": "TAREFA NÃO ENCONTRADA."}), 404
    return jsonify(task.to_dict())


@app.route("/task/<task_id>/cancelar", methods=["POST"])
def cancelar_tarefa_endpoint(task_id):
    if not cancelar_tarefa(task_id):
        return jsonify({"ok": False, "erro": "NÃO FOI POSSÍVEL CANCELAR A TAREFA."}), 400
    return jsonify({"ok": True, "task_id": task_id})


# =============================================================================
# INTEGRAÇÃO COM O EDGE DEDICADO (C:\EDGE)
# =============================================================================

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
    """Remove somente abas vazias duplicadas; nunca fecha abas SAP/automação."""
    # Enquanto uma automação roda, a aba recém-criada pode estar em about:blank
    # por alguns instantes; fechá-la causaria "A aba foi fechada durante a autenticação".
    try:
        from core.tasks import tem_tarefa_ativa
        if tem_tarefa_ativa():
            return
    except Exception:
        return
    for outra in list(context.pages):
        try:
            if outra is not pagina_principal and not outra.is_closed() and _aba_edge_vazia(outra):
                outra.close()
        except Exception:
            pass


@app.route("/__local/focar-painel", methods=["POST"])
def focar_painel_existente():
    """Pede à instância proprietária para trazer o painel já aberto para frente."""
    try:
        from automation.edge_service import executar_no_edge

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
            # literalmente about:blank (por exemplo, chrome://newtab). Reutilizamos
            # a primeira página existente em vez de criar uma segunda.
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


# =============================================================================
# DETECÇÃO DE INSTÂNCIA, PORTA E ABERTURA DO PAINEL
# =============================================================================

def _registrar_tela_cheia(mensagem):
    try:
        caminho = os.path.join(BASE_DIR, "log", "fullscreen_startup.log")
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        with open(caminho, "a", encoding="utf-8") as arquivo:
            arquivo.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} - {mensagem}\n")
    except Exception:
        pass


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
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.08)
        return sock.connect_ex(("127.0.0.1", porta)) == 0


def localizar_instancia_deste_projeto(inicial=5001, final=5050):
    """Localiza instância deste projeto sem aguardar timeout HTTP em portas fechadas."""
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


def abrir_navegador(porta=None):
    """Abre/reutiliza o painel na sessão C:\\EDGE dedicada."""
    if porta is None:
        porta = app.config.get("PORTA_SERVIDOR", SERVER_PORT_RANGE[0])
    url = f"http://127.0.0.1:{porta}"
    try:
        from automation.edge_service import PERFIL_EDGE, executar_no_edge

        def abrir_painel(browser, context):
            from automation.edge_service import EDGE_PLAYWRIGHT
            # Um Edge já iniciado por outro sistema/projeto não aceita a
            # abertura/navegação de abas por esta conexão (a aba fica presa em
            # about:blank). Falha rápido e explícito em vez de travar o painel.
            if EDGE_PLAYWRIGHT.status().get("modo") != "PROPRIETARIO":
                raise RuntimeError(
                    "O Edge dedicado em C:\\EDGE já está aberto por outro sistema ou por uma execução anterior. "
                    "Feche essa janela do Edge (sem apagar C:\\EDGE) e abra o "
                    "SOLICITAÇÃO DE MATERIAIS novamente."
                )
            paginas = [pagina for pagina in context.pages if not pagina.is_closed()]
            page = next((pagina for pagina in paginas if pagina.url.rstrip("/") == url.rstrip("/")), None)
            if page is None:
                page = next((pagina for pagina in paginas if _aba_edge_vazia(pagina)), None)
            # Se o perfil restaurou uma tela SAP, não a substitui: cria somente
            # a aba do painel.
            criada = False
            if page is None:
                page = context.new_page()
                criada = True
            try:
                if page.url.rstrip("/") != url.rstrip("/"):
                    ultimo_erro = None
                    for _tentativa in range(1, 4):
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
            except Exception:
                if criada:
                    try:
                        page.close()
                    except Exception:
                        pass
                raise

        endereco = executar_no_edge(abrir_painel, timeout=30)
        _registrar_tela_cheia(
            f"PAINEL ABERTO/REUTILIZADO. PERFIL={PERFIL_EDGE}. URL={endereco}."
        )
        return True
    except Exception as erro:
        _registrar_tela_cheia(
            f"FALHA AO INICIAR/ANEXAR EDGE PLAYWRIGHT {PERFIL_EDGE}: {type(erro).__name__}: {erro}"
        )
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(
                    0,
                    str(erro) + "\n\nNão apague a pasta C:\\EDGE.",
                    "SOLICITAÇÃO DE MATERIAIS - EDGE",
                    0x10,
                )
            except Exception:
                pass
        return False


def _painel_aberto(porta_cdp, porta_painel):
    conexao = HTTPConnection("127.0.0.1", porta_cdp, timeout=2)
    try:
        conexao.request("GET", "/json/list")
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise ValueError("Lista de abas indisponível")
        abas = json.loads(resposta.read())
        if not isinstance(abas, list):
            raise ValueError("Resposta inesperada do Edge")
        for aba in abas:
            if aba.get("type") != "page":
                continue
            url = urlsplit(aba.get("url", ""))
            if (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost")
                    and url.port == porta_painel and url.path in ("", "/")):
                return True
        return False
    finally:
        conexao.close()


def _supervisionar_painel(servidor, edge, perfil_em_uso, registrar, intervalo=1, tolerancia=5):
    """Encerra o servidor quando o painel fecha, sem matar automações já iniciadas."""
    ausente_desde = None
    desconectado_desde = None
    aviso_operacao_ativa = False

    def operacao_ativa():
        try:
            from core.tasks import tem_tarefa_ativa
            return tem_tarefa_ativa()
        except Exception:
            # Em caso de falha ao consultar tarefas, prioriza manter o servidor
            # ativo; não encerra processos de automação por uma dúvida de estado.
            return True

    while True:
        time.sleep(intervalo)
        porta_cdp = edge.status().get("porta_cdp")
        if not porta_cdp:
            continue
        try:
            aberto = _painel_aberto(porta_cdp, servidor.server_port)
            desconectado_desde = None
        except (OSError, ValueError, EOFError, HTTPException):
            ausente_desde = None
            agora = time.monotonic()
            if desconectado_desde is None:
                desconectado_desde = agora
            elif agora - desconectado_desde >= tolerancia:
                if operacao_ativa():
                    if not aviso_operacao_ativa:
                        registrar("PAINEL/EDGE NÃO DETECTADO, MAS HÁ AUTOMAÇÃO EM EXECUÇÃO. Mantendo o servidor até a tarefa terminar.")
                        aviso_operacao_ativa = True
                    desconectado_desde = agora
                elif not perfil_em_uso():
                    break
                else:
                    desconectado_desde = agora
            continue

        if aberto:
            ausente_desde = None
            aviso_operacao_ativa = False
        elif ausente_desde is None:
            ausente_desde = time.monotonic()
        elif time.monotonic() - ausente_desde >= tolerancia:
            if operacao_ativa():
                if not aviso_operacao_ativa:
                    registrar("PAINEL FECHADO/INDISPONÍVEL, MAS HÁ AUTOMAÇÃO EM EXECUÇÃO. Mantendo o servidor até a tarefa terminar.")
                    aviso_operacao_ativa = True
            else:
                break

    registrar(f"PAINEL FECHADO NA PORTA {servidor.server_port}. Todas as automações foram concluídas; encerrando servidor.")
    servidor.shutdown()


def servir(app_flask, porta, abrir, registrar):
    from werkzeug.serving import WSGIRequestHandler, make_server
    from automation.edge_service import EDGE_PLAYWRIGHT, _processo_edge_usa_perfil_wrapper

    class RequisicaoLocal(WSGIRequestHandler):
        # Limita a espera de conexões antecipadas que nunca enviam uma requisição.
        timeout = 15

    app_flask.config["PORTA_SERVIDOR"] = porta
    servidor = make_server("127.0.0.1", porta, app_flask, threaded=True, request_handler=RequisicaoLocal)
    # server_close aguarda as requisições já iniciadas, inclusive automações em curso.
    servidor.daemon_threads = False
    servidor.block_on_close = True

    def iniciar():
        if not abrir():
            registrar("Painel não abriu. Encerrando o servidor desta execução.")
            servidor.shutdown()
            return
        estado = EDGE_PLAYWRIGHT.status()
        registrar(f"EDGE: {estado.get('modo')} | {estado.get('sandbox', 'sandbox não verificado')}")
        _supervisionar_painel(servidor, EDGE_PLAYWRIGHT, _processo_edge_usa_perfil_wrapper, registrar)

    threading.Thread(target=iniciar, name="MonitorPainel", daemon=True).start()
    try:
        servidor.serve_forever(poll_interval=0.25)
    finally:
        # Ao fechar o painel (ou encerrar o servidor), mata também os fluxos
        # Python/Playwright que estiverem em andamento antes de fechar o Edge.
        encerrar_tarefas_ativas("Painel fechado; processo em execução encerrado.")
        servidor.server_close()
        EDGE_PLAYWRIGHT.encerrar()
        registrar(f"Servidor local encerrado na porta {porta}.")


def main():
    try:
        # Antes de escolher uma porta livre, procura qualquer instância desta
        # mesma pasta. Isso evita criar servidores/Edges paralelos em 5002, 5003...
        # quando uma execução anterior ainda está ativa em 5001.
        inicio_verificacao = time.monotonic()
        inicial, final = int(SERVER_PORT_RANGE[0]), int(SERVER_PORT_RANGE[1])
        existente = localizar_instancia_deste_projeto(inicial, final)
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
                        "SOLICITAÇÃO DE MATERIAIS - JÁ EM EXECUÇÃO",
                        0x30,
                    )
                except Exception:
                    pass
            return 0

        porta_servidor = selecionar_porta_servidor(inicial, final)
        _registrar_tela_cheia(
            f"BUILD={VERSAO_ATENDIMENTO} | RAIZ={BASE_DIR} | "
            f"PYTHON={sys.executable} | PORTA={porta_servidor}"
        )
        print(f"SERVIDOR EQUATORIAL BI NA PORTA {porta_servidor}")
        print("INTERFACE EM ./templates/index.html")
        _registrar_tela_cheia("PAINEL: SERVIDOR FLASK INICIANDO; EDGE SERÁ CONECTADO EM SEGUNDO PLANO.")
        servir(app, porta_servidor, lambda: abrir_navegador(porta_servidor), _registrar_tela_cheia)
        return 0
    except Exception as erro_fatal:
        _registrar_tela_cheia(f"ERRO AO INICIAR SERVIDOR: {type(erro_fatal).__name__}: {erro_fatal}")
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, str(erro_fatal), "EQUATORIAL BI - ERRO AO INICIAR", 0x10)
            except Exception:
                pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
