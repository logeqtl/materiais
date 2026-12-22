"""Supervisiona apenas o painel desta instância na sessão Edge dedicada."""
import json
import threading
import time
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit


def painel_aberto(porta_cdp, porta_painel):
    conexao = HTTPConnection("127.0.0.1", porta_cdp, timeout=2)
    try:
        conexao.request("GET", "/json/list")
        resposta = conexao.getresponse()
        if resposta.status != 200:
            raise ValueError("Lista de abas indisponível")
        abas = json.load(resposta)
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


def supervisionar(servidor, edge, perfil_em_uso, registrar, intervalo=1, tolerancia=5):
    """Executado após abrir o painel. Não inicia nem fecha outros servidores."""
    ausente_desde = None
    desconectado_desde = None
    while True:
        time.sleep(intervalo)
        porta = edge.status().get("porta_cdp")
        if not porta:
            continue
        try:
            aberto = painel_aberto(porta, servidor.server_port)
            desconectado_desde = None
        except (OSError, ValueError, EOFError, HTTPException):
            # Uma falha de comunicação isolada não significa que o Edge fechou.
            ausente_desde = None
            agora = time.monotonic()
            if desconectado_desde is None:
                desconectado_desde = agora
            elif agora - desconectado_desde >= tolerancia:
                if not perfil_em_uso():
                    break
                desconectado_desde = agora
            continue
        if aberto:
            ausente_desde = None
        elif ausente_desde is None:
            ausente_desde = time.monotonic()
        elif time.monotonic() - ausente_desde >= tolerancia:
            break
    registrar(f"PAINEL FECHADO NA PORTA {servidor.server_port}. Aguardando operações em curso.")
    servidor.shutdown()


def servir(app, porta, abrir, registrar):
    from werkzeug.serving import make_server, WSGIRequestHandler
    from .playwright_edge import EDGE_PLAYWRIGHT, _processo_edge_usa_perfil

    class RequisicaoLocal(WSGIRequestHandler):
        # Limita a espera de conexões antecipadas que nunca enviam uma requisição.
        timeout = 15

    servidor = make_server("127.0.0.1", porta, app, threaded=True, request_handler=RequisicaoLocal)
    # server_close aguarda as requisições já iniciadas, inclusive o envio ao SharePoint.
    servidor.daemon_threads = False
    servidor.block_on_close = True

    def iniciar():
        if not abrir():
            registrar("Painel não abriu. Encerrando o servidor desta execução.")
            servidor.shutdown()
            return
        estado = EDGE_PLAYWRIGHT.status()
        registrar(f"EDGE: {estado.get('modo')} | {estado.get('sandbox', 'sandbox não verificado')}")
        supervisionar(servidor, EDGE_PLAYWRIGHT, _processo_edge_usa_perfil, registrar)

    threading.Thread(target=iniciar, name="MonitorPainel", daemon=True).start()
    try:
        servidor.serve_forever(poll_interval=0.25)
    finally:
        servidor.server_close()
        EDGE_PLAYWRIGHT.encerrar()
        registrar(f"Servidor local encerrado na porta {porta}.")
