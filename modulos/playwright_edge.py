# -*- coding: utf-8 -*-
"""Gerencia/conecta ao único Microsoft Edge persistente em C:\\EDGE.

Se outro projeto já iniciou o Edge com depuração remota, conecta-se à sessão
existente por CDP. Só inicia um novo processo persistente quando o perfil está
livre. Clientes conectados nunca fecham o Edge que pertence a outro processo.
"""
from __future__ import annotations

from .gerenciador_processos import atual, verificar, Cancelado
import atexit
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

PERFIL_EDGE = Path(os.environ.get("SOLICITACAO_EDGE_PROFILE", r"C:\EDGE"))
DEVTOOLS_FILE = PERFIL_EDGE / "DevToolsActivePort"


def focar_aba_automacao(page):
    """Ativa a aba SAP/SharePoint para permitir login interativo do usuário.

    O painel permanece em outra aba. A ativação é repetida após a navegação,
    pois o SSO corporativo pode redirecionar a página durante o carregamento.
    """
    try:
        if page is None or page.is_closed():
            return False
        page.bring_to_front()
        try:
            estado = page.evaluate("""() => {
                try { window.focus(); } catch (_) {}
                return {visibility: document.visibilityState, focused: document.hasFocus()};
            }""")
        except Exception:
            estado = None
        return estado or True
    except Exception:
        return False


def manter_painel_em_primeiro_plano(context):
    """Mantém o painel local visível enquanto o fluxo SAP roda em outra aba."""
    for pagina in list(context.pages):
        try:
            if pagina.is_closed():
                continue
            url = pagina.url or ""
            # O painel é servido localmente na raiz; abas SAP e about:blank não entram.
            from urllib.parse import urlsplit
            partes = urlsplit(url)
            if (partes.scheme in ("http", "https")
                    and partes.hostname in ("127.0.0.1", "localhost")
                    and partes.path in ("", "/")):
                pagina.bring_to_front()
                return True
        except Exception:
            continue
    return False


class _Tarefa:
    def __init__(self, callback=None, encerrar=False):
        self.callback = callback
        self.operacao = atual.get()
        self.encerrar = encerrar
        self.evento = threading.Event()
        self.resultado = None
        self.erro = None


def _ler_endpoint_devtools():
    """Lê a porta e o WebSocket publicados pelo Edge persistente."""
    try:
        linhas = DEVTOOLS_FILE.read_text(encoding="utf-8").splitlines()
        porta = int(linhas[0].strip())
        if not 1 <= porta <= 65535:
            return None
        caminho = linhas[1].strip() if len(linhas) > 1 else ""
        if caminho.startswith("ws://") or caminho.startswith("wss://"):
            endpoint = caminho
        elif caminho.startswith("/"):
            endpoint = f"ws://127.0.0.1:{porta}{caminho}"
        else:
            endpoint = f"http://127.0.0.1:{porta}"
        return porta, endpoint
    except (OSError, ValueError, IndexError):
        return None


def _processo_edge_usa_perfil():
    """Detecta Edge já aberto com C:\\EDGE, inclusive no Windows sem SingletonLock."""
    if os.name != "nt":
        return False
    script = r"""
$needles = @('--user-data-dir=C:\EDGE', '--user-data-dir="C:\EDGE"', '--user-data-dir C:\EDGE', '--user-data-dir "C:\EDGE"')
$p = Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" -ErrorAction SilentlyContinue |
  Where-Object {
    $cmd = $_.CommandLine
    if (-not $cmd) { return $false }
    foreach ($needle in $needles) {
      if ($cmd.IndexOf($needle, [StringComparison]::OrdinalIgnoreCase) -ge 0) { return $true }
    }
    return $false
  } |
  Select-Object -First 1 -ExpandProperty ProcessId
if ($p) { [Console]::Write([string]$p) }
"""
    try:
        resultado = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=2.5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return bool((resultado.stdout or "").strip())
    except Exception:
        return False


class ServicoEdgePlaywright:
    def __init__(self):
        self._fila = queue.Queue()
        self._thread = None
        self._lock = threading.Lock()
        self._estado = {
            "status": "NAO_INICIADO",
            "detalhe": "O Edge dedicado será conectado/iniciado quando o painel abrir.",
            "perfil": str(PERFIL_EDGE),
            "versao": None,
            "porta_cdp": None,
            "modo": None,
        }

    def status(self):
        with self._lock:
            return dict(self._estado)

    def _atualizar(self, **dados):
        with self._lock:
            self._estado.update(dados)

    def _conectar_edge_existente(self, playwright):
        """Anexa via WebSocket ao Edge já dono do perfil, se o endpoint estiver ativo."""
        endpoint_lido = _ler_endpoint_devtools()
        if not endpoint_lido:
            return None
        porta, endpoint = endpoint_lido
        tentativas = [endpoint]
        # Alguns builds do Edge aceitam melhor a URL HTTP do que o WebSocket extraído.
        if endpoint.startswith("ws://"):
            tentativas.append(f"http://127.0.0.1:{porta}")
        ultimo_erro = None
        for endereco in tentativas:
            browser = None
            try:
                browser = playwright.chromium.connect_over_cdp(endereco, timeout=2500)
                contextos = browser.contexts
                if not contextos:
                    raise RuntimeError("A sessão Edge ativa não disponibilizou o contexto principal.")
                context = contextos[0]
                paginas = [p for p in context.pages if not p.is_closed()]
                self._atualizar(
                    status="CONECTADO",
                    detalhe=f"Conectado à sessão Edge existente em {PERFIL_EDGE}; nenhuma nova janela foi iniciada.",
                    perfil=str(PERFIL_EDGE), versao=browser.version, porta_cdp=porta,
                    abas=len(paginas), modo="CONECTADO_A_SESSAO_EXISTENTE",
                )
                return browser, context, porta, True
            except Exception as erro:
                ultimo_erro = erro
                # Não chamar browser.close(): pode encerrar uma sessão pertencente a outro projeto.
                browser = None
        if ultimo_erro:
            self._atualizar(
                status="CDP_INDISPONIVEL",
                detalhe=f"DevToolsActivePort existe, mas a sessão não aceitou CDP: {ultimo_erro}",
            )
        return None

    def _iniciar_edge(self, playwright):
        self._atualizar(
            status="INICIANDO", detalhe=f"Verificando sessão Edge em {PERFIL_EDGE}...",
            perfil=str(PERFIL_EDGE), modo=None,
        )
        PERFIL_EDGE.mkdir(parents=True, exist_ok=True)

        # Primeiro reutiliza a sessão compartilhada. Isso evita que o Edge encaminhe
        # a nova solicitação ao processo existente e encerre o processo filho criado
        # por launch_persistent_context (erro visto como exitCode=0).
        existente = self._conectar_edge_existente(playwright)
        if existente:
            return existente

        # No Windows, a exclusividade do perfil é mantida por mutex/processo e nem
        # sempre por arquivos Singleton*. Não tentar abrir outro Edge se já há dono.
        if _processo_edge_usa_perfil():
            raise RuntimeError(
                f"O perfil {PERFIL_EDGE} já está aberto, mas não foi possível conectar pela depuração remota. "
                "Feche somente a janela dedicada que usa C:\\EDGE e inicie-a pelo projeto proprietário. "
                "Não apague a pasta C:\\EDGE."
            )

        travas = [PERFIL_EDGE / nome for nome in ("SingletonLock", "SingletonCookie", "SingletonSocket")]
        ativas = [str(caminho) for caminho in travas if os.path.lexists(caminho)]
        if ativas:
            raise RuntimeError(
                f"O perfil {PERFIL_EDGE} parece estar em uso (marcador de bloqueio encontrado). "
                "Feche a janela dedicada do Edge e tente novamente; não apague C:\\EDGE."
            )

        try:
            DEVTOOLS_FILE.unlink(missing_ok=True)
        except OSError:
            pass

        self._atualizar(status="INICIANDO", detalhe=f"Abrindo Edge dedicado em {PERFIL_EDGE}...")
        context = None
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(PERFIL_EDGE),
                channel="msedge",
                chromium_sandbox=True,
                ignore_default_args=["--no-sandbox"],
                headless=False,
                no_viewport=True,
                accept_downloads=True,
                args=[
                    "--start-maximized", "--no-first-run", "--no-default-browser-check",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                    "--remote-debugging-port=0",
                ],
                timeout=12000,
            )

            # O endpoint precisa existir para que os fluxos em processos separados
            # possam reutilizar a mesma sessão. Não esperar 20 segundos sem feedback.
            limite = time.monotonic() + 6.0
            endpoint = None
            while time.monotonic() < limite:
                endpoint = _ler_endpoint_devtools()
                if endpoint:
                    break
                time.sleep(0.08)
            if endpoint is None:
                raise RuntimeError(
                    "O Edge abriu, mas não publicou DevToolsActivePort em até 6 segundos. "
                    "A sessão não pode ser compartilhada com os fluxos do painel."
                )

            browser = context.browser
            if browser is None:
                raise RuntimeError("O Playwright não obteve o controle do Edge dedicado.")
            if not [p for p in context.pages if not p.is_closed()]:
                context.new_page()

            self._atualizar(
                status="CONECTADO",
                detalhe=f"Edge iniciado pelo projeto em {PERFIL_EDGE}; sessão persistente ativa.",
                perfil=str(PERFIL_EDGE), versao=browser.version, porta_cdp=endpoint[0],
                abas=len(context.pages), modo="PROPRIETARIO",
            )
            return browser, context, endpoint[0], False
        except Exception as erro:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            texto = str(erro).lower()
            if any(t in texto for t in ("user data directory is already in use", "profile in use", "singleton", "process did exit")):
                raise RuntimeError(
                    f"O perfil {PERFIL_EDGE} já está sendo utilizado por outra janela Edge. "
                    "O painel não iniciará um segundo navegador com o mesmo perfil. "
                    "Feche a janela dedicada existente ou abra o projeto que já é dono dela."
                ) from erro
            raise RuntimeError(
                f"Não foi possível iniciar o Edge dedicado em {PERFIL_EDGE}: {type(erro).__name__}: {erro}"
            ) from erro

    def _trabalhador(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = None
            context = None
            conectado_a_terceiro = False
            while True:
                tarefa = self._fila.get()
                if tarefa is None:
                    break
                if tarefa.encerrar:
                    # Só fecha o contexto se este processo foi quem iniciou o Edge.
                    # Se apenas anexou ao navegador de outro projeto, desconecta sem fechá-lo.
                    if context is not None and not conectado_a_terceiro:
                        try:
                            context.close()
                        except Exception:
                            pass
                    tarefa.evento.set()
                    break
                token = atual.set(tarefa.operacao)
                try:
                    verificar()
                    if context is None or browser is None or not browser.is_connected():
                        browser, context, _, conectado_a_terceiro = self._iniciar_edge(playwright)
                        # Registra apenas o sinalizador, sem salvar argumentos privados.
                        try:
                            sessao = browser.new_browser_cdp_session()
                            try:
                                args = sessao.send("Browser.getBrowserCommandLine")["arguments"]
                                aviso = "--no-sandbox presente" if "--no-sandbox" in args else "--no-sandbox ausente"
                            finally:
                                sessao.detach()
                        except Exception:
                            aviso = "sandbox não verificado"
                        self._atualizar(sandbox=aviso)
                    verificar()
                    tarefa.resultado = tarefa.callback(browser, context)
                    verificar()
                    self._atualizar(
                        status="CONECTADO",
                        detalhe=f"Edge ativo em {PERFIL_EDGE}.",
                        versao=browser.version,
                        abas=len(context.pages),
                        modo="CONECTADO_A_SESSAO_EXISTENTE" if conectado_a_terceiro else "PROPRIETARIO",
                    )
                except Cancelado as erro:
                    tarefa.erro = erro
                except Exception as erro:
                    tarefa.erro = erro
                    try:
                        if context is not None and (context.browser is None or not context.browser.is_connected()):
                            context = None
                            browser = None
                            conectado_a_terceiro = False
                    except Exception:
                        context = None
                        browser = None
                        conectado_a_terceiro = False
                    self._atualizar(status="ERRO", detalhe=f"{type(erro).__name__}: {erro}")
                finally:
                    atual.reset(token)
                    tarefa.evento.set()

    def executar(self, callback, timeout=90):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._trabalhador,
                    name="SolicitacaoMateriais-Playwright-Edge",
                    daemon=True,
                )
                self._thread.start()
        tarefa = _Tarefa(callback=callback)
        self._fila.put(tarefa)
        if not tarefa.evento.wait(timeout):
            if tarefa.operacao is not None:
                tarefa.operacao.set()
                tarefa.evento.wait()
            raise TimeoutError(f"A operação no Edge excedeu {timeout} segundos.")
        if tarefa.erro:
            raise tarefa.erro
        return tarefa.resultado

    def encerrar(self, timeout=8):
        thread = self._thread
        if thread is None or not thread.is_alive():
            return
        tarefa = _Tarefa(encerrar=True)
        self._fila.put(tarefa)
        tarefa.evento.wait(timeout)
        thread.join(timeout=max(0.1, timeout))
        self._atualizar(status="ENCERRADO", detalhe="Cliente Playwright encerrado.")


EDGE_PLAYWRIGHT = ServicoEdgePlaywright()
atexit.register(EDGE_PLAYWRIGHT.encerrar)


def executar_no_edge(callback, timeout=90):
    """Executa callback(browser, context) na única thread deste cliente Playwright."""
    return EDGE_PLAYWRIGHT.executar(callback, timeout=timeout)
