# -*- coding: utf-8 -*-
"""Piloto MB52 em Playwright usando o Edge dedicado persistente em C:\\EDGE."""
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
import os
import time
import zipfile
import ctypes
from ctypes import wintypes
from openpyxl import load_workbook
from pathlib import Path
from .playwright_edge import executar_no_edge, focar_aba_automacao

BASE_DIR = Path(__file__).resolve().parent.parent
PASTA_LOG = BASE_DIR / "log"
ARQUIVO_LOG = PASTA_LOG / "mb52_playwright.log"

# Deep-link exato solicitado: a navegação principal permanece no Fiori Launchpad.
# O fluxo NÃO faz page.goto() para a URL interna do WebGUI.
ROTA_MB52 = "Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=MB52"
URL_MB52 = (
    "https://fiori-prds4.sap.equatorialenergia.com.br:44383"
    "/sap/bc/ui2/flp?sap-client=300&sap-language=PT"
    "#Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=MB52"
)

ID_MATERIAL = "M0:46:::1:34"
ID_SELECAO = "M0:46:::1:78"
ID_ELIMINAR = "M1:48::btn[16]"
ID_TRANSFERIR = "M1:48::btn[8]"
ID_CENTRO = "M0:46:::2:34"
ID_DEPOSITO = "M0:46:::3:34"
ID_SELECAO_MULTIPLA_DEPOSITO = "M0:46:::3:78"
ID_UPLOAD_CLIPBOARD = "M1:48::btn[24]"
ID_LOTE = "M0:46:::4:34"
ID_OPCAO = "M0:46:::23:2-buttonin"
ID_LAYOUT = "M0:46:::24:34"
ID_EXECUTAR = "M0:50::btn[8]"
ID_SAIR = "M0:55::btn[15]"
ID_PLANILHA = "M0:48::btn[43]"
ID_NOME_EXPORTACAO = "M1:46:1::1:17"
ID_EXPORTAR = "M1:48::btn[20]"
ID_NOME_ARQUIVO = "popupDialogInputField"
ID_OK_EXPORTACAO = "UpDownDialogChoose"


def _log(linhas, mensagem):
    linha = f"{time.strftime('%H:%M:%S')} - {mensagem}"
    linhas.append(linha)
    try:
        PASTA_LOG.mkdir(parents=True, exist_ok=True)
        with ARQUIVO_LOG.open("a", encoding="utf-8", buffering=1) as arquivo:
            arquivo.write(linha + "\n")
            arquivo.flush()
    except OSError:
        pass


def _downloads():
    _verificar_cancelamento()
    pasta = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads"
    if not pasta.is_dir():
        raise FileNotFoundError(f"PASTA DOWNLOADS NÃO ENCONTRADA: {pasta}")
    return pasta


def _arquivo_saida():
    """Retorna sempre o nome contratual TEMP.xlsx, sem nomes alternativos."""
    _verificar_cancelamento()
    destino = _downloads() / "TEMP.xlsx"
    if destino.exists():
        try:
            destino.unlink()
        except OSError as exc:
            raise RuntimeError(
                f"NÃO FOI POSSÍVEL SUBSTITUIR {destino}. "
                "Feche TEMP.xlsx caso esteja aberto e execute novamente."
            ) from exc
    return destino


def _seletor_id(elemento_id):
    # CSS.escape não é necessário porque usamos string CSS com aspas.
    _verificar_cancelamento()
    return f'[id="{elemento_id}"]'


def _profundidade_frame(frame):
    _verificar_cancelamento()
    nivel = 0
    atual = frame
    while atual is not None:
        _verificar_cancelamento()
        try:
            atual = atual.parent_frame
        except Exception:
            break
        if atual is not None:
            nivel += 1
    return nivel


def _pontuar_frame_mb52(frame):
    """Pontua apenas documentos com MATERIAL ou SELEÇÃO da MB52."""
    _verificar_cancelamento()
    nome = (getattr(frame, "name", "") or "").lower()
    url = (getattr(frame, "url", "") or "").lower()
    try:
        # O fluxo Selenium original considerava a tela encontrada quando
        # QUALQUER UM destes dois IDs existia no documento atual.
        base_presentes = 0
        base_visiveis = 0
        for elemento_id in (ID_MATERIAL, ID_SELECAO):
            _verificar_cancelamento()
            locator = frame.locator(_seletor_id(elemento_id))
            if locator.count():
                base_presentes += 1
                try:
                    if locator.filter(visible=True).count():
                        base_visiveis += 1
                except Exception:
                    pass
        if base_presentes == 0:
            return None

        contexto_presentes = 0
        contexto_visiveis = 0
        for elemento_id in (ID_CENTRO, ID_DEPOSITO, ID_LOTE, ID_LAYOUT):
            _verificar_cancelamento()
            locator = frame.locator(_seletor_id(elemento_id))
            if locator.count():
                contexto_presentes += 1
                try:
                    if locator.filter(visible=True).count():
                        contexto_visiveis += 1
                except Exception:
                    pass

        pontuacao = (base_presentes * 100 + base_visiveis * 150
                     + contexto_presentes * 10 + contexto_visiveis * 20
                     + _profundidade_frame(frame) * 2)
        if "application-shell-startgui-iframe" in nome:
            pontuacao += 10000
        if "/sap/bc/gui/sap/its/webgui" in url:
            pontuacao += 8000
        if "webgui" in nome:
            pontuacao += 1000
        return pontuacao, base_presentes, base_visiveis
    except Exception:
        return None


def _localizar_frame_mb52(page):
    """Replica a busca recursiva do Selenium, privilegiando o iframe WebGUI da MB52.

    O Selenium original procurava a presença de MATERIAL OU SELEÇÃO em cada
    documento/frame; não exigia que ambos estivessem visíveis simultaneamente.
    No Playwright, page.frames inclui também todos os iframes aninhados. O frame
    WebGUI atual recebe prioridade para evitar IDs duplicados em frames antigos.
    """
    _verificar_cancelamento()
    candidatos = []
    try:
        frames = list(page.frames)
    except Exception:
        return None

    for ordem, frame in enumerate(frames):
        _verificar_cancelamento()
        try:
            if getattr(frame, "is_detached", lambda: False)():
                continue
        except Exception:
            continue
        pontuacao = _pontuar_frame_mb52(frame)
        if pontuacao is None:
            continue
        score, presentes, visiveis = pontuacao
        candidatos.append((score, -ordem, frame, presentes, visiveis))

    if not candidatos:
        return None
    candidatos.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidatos[0][2]


def _aguardar_frame_mb52(page, linhas, timeout=150):
    """Aguarda SSO e a abertura da MB52 pelo deep-link exato do Fiori.

    A navegação principal é sempre URL_MB52 (Shell-startGUI). Não usamos
    navegação interna do Shell nem page.goto() para a URL WebGUI.
    Se, depois do SSO e da inicialização do Shell, o Fiori continuar na Página
    inicial, reaplicamos o deep-link Fiori em duas tentativas rápidas. Cada
    tentativa usa somente a URL Shell-startGUI, sem navegar para WebGUI.
    """
    _verificar_cancelamento()
    _log(linhas, f"AGUARDANDO AUTENTICAÇÃO E INICIALIZAÇÃO DO FIORI/MB52: {URL_MB52}")
    inicio = time.monotonic()
    autenticacao_registrada = False
    login_focado = False
    ultima_url = None
    ultimo_status = inicio
    shell_pronto_desde = None
    recarregamento_automatico_feito = False
    hash_alvo = "#" + ROTA_MB52
    ultimo_estado_shell = None

    while time.monotonic() - inicio < timeout:
        _verificar_cancelamento()
        if page.is_closed():
            raise RuntimeError("A ABA DA MB52 FOI FECHADA DURANTE A AUTENTICAÇÃO.")

        url_atual = page.url or ""

        # Os controles sempre têm prioridade: não atualiza se a MB52 já abriu.
        frame = _localizar_frame_mb52(page)
        if frame is not None:
            _log(linhas, f"CONTROLES DA MB52 LOCALIZADOS NO FRAME: {frame.name or '(sem nome)'}")
            return frame

        esta_no_fiori = "/sap/bc/ui2/flp" in url_atual.lower()
        if not esta_no_fiori:
            shell_pronto_desde = None
            if url_atual != ultima_url:
                _log(linhas, f"AGUARDANDO SSO/REDIRECIONAMENTO. URL={url_atual[:240]}")
                ultima_url = url_atual

            # A aba só é focalizada durante o SSO para permitir selecionar a conta.
            url_lower = url_atual.lower()
            if (not login_focado and
                    ("login.microsoftonline.com" in url_lower or "/saml2" in url_lower)):
                estado_foco = focar_aba_automacao(page)
                _log(linhas, f"ABA SAP ATIVADA PARA AUTENTICAÇÃO MICROSOFT: {estado_foco}")
                login_focado = True
            autenticacao_registrada = True
        else:
            if autenticacao_registrada:
                _log(linhas, "SSO CONCLUÍDO; FIORI RETOMADO.")
                autenticacao_registrada = False

            try:
                estado_fiori = page.evaluate(r"""(hashAlvo) => {
                    const hashAtual = window.location.hash || '';
                    let hashAplicado = false;
                    if (hashAtual.toUpperCase() !== hashAlvo.toUpperCase()) {
                        window.location.hash = hashAlvo;
                        hashAplicado = true;
                    }
                    const shellPronto = !!(
                        window.sap && window.sap.ushell && window.sap.ushell.Container
                    );
                    return {
                        shellPronto,
                        hash: window.location.hash || '',
                        hashAplicado
                    };
                }""", hash_alvo)

                shell_pronto = bool(estado_fiori.get("shellPronto"))
                hash_atual = str(estado_fiori.get("hash") or "")
                hash_correto = hash_atual.upper() == hash_alvo.upper()

                if estado_fiori.get("hashAplicado"):
                    _log(linhas, f"DEEP-LINK FIORI MB52 REAPLICADO: {page.url}")
                    shell_pronto_desde = None

                if shell_pronto and hash_correto:
                    ultimo_estado_shell = "PRONTO_COM_HASH_MB52"
                    agora = time.monotonic()
                    if shell_pronto_desde is None:
                        shell_pronto_desde = agora
                        _log(
                            linhas,
                            "SHELL FIORI PRONTO COM O DEEP-LINK MB52 EXATO. "
                            "SE OS CAMPOS NÃO APARECEREM EM 0,65 SEGUNDO, O DEEP-LINK SERÁ TENTADO DUAS VEZES."
                        )
                    elif (not recarregamento_automatico_feito
                          and agora - shell_pronto_desde >= 0.65):
                        recarregamento_automatico_feito = True
                        _log(
                            linhas,
                            "FIORI ESTÁ PRONTO, MAS A MB52 CONTINUA NA PÁGINA INICIAL. "
                            "REAPLICANDO O DEEP-LINK EXATO DUAS VEZES, EM SEQUÊNCIA RÁPIDA."
                        )
                        for tentativa in (1, 2):
                            _verificar_cancelamento()
                            frame_recuperado = _localizar_frame_mb52(page)
                            if frame_recuperado is not None:
                                _log(linhas, f"MB52 ABRIU NA TENTATIVA {tentativa-1}; NÃO SERÁ FEITA NOVA NAVEGAÇÃO.")
                                return frame_recuperado
                            try:
                                resposta_refresh = page.goto(
                                    URL_MB52, wait_until="commit", timeout=15000
                                )
                                _log(
                                    linhas,
                                    f"TENTATIVA FIORI MB52 {tentativa}/2 CONCLUÍDA. "
                                    f"HTTP={getattr(resposta_refresh, 'status', None)}; URL={page.url}"
                                )
                            except Exception as exc:
                                _log(
                                    linhas,
                                    f"TENTATIVA FIORI MB52 {tentativa}/2 RETORNOU "
                                    f"{type(exc).__name__}: {exc}; MANTENDO A MESMA URL DE DESTINO."
                                )
                            time.sleep(0.18)
                            frame_recuperado = _localizar_frame_mb52(page)
                            if frame_recuperado is not None:
                                _log(linhas, f"CONTROLES MB52 LOCALIZADOS APÓS A TENTATIVA {tentativa}/2.")
                                return frame_recuperado
                else:
                    shell_pronto_desde = None
                    estado_shell = "AGUARDANDO_SHELL" if not shell_pronto else "AGUARDANDO_HASH_EXATO"
                    if estado_shell != ultimo_estado_shell:
                        if estado_shell == "AGUARDANDO_SHELL":
                            _log(linhas, "AGUARDANDO SHELL FIORI; DEEP-LINK MB52 PERMANECE NA URL.")
                        else:
                            _log(linhas, f"AGUARDANDO HASH FIORI EXATO: ATUAL={hash_atual!r}; ALVO={hash_alvo!r}")
                        ultimo_estado_shell = estado_shell
            except Exception as exc:
                shell_pronto_desde = None
                _log(linhas, f"ERRO AO VERIFICAR SHELL/DEEP-LINK MB52: {type(exc).__name__}: {exc}")

        agora = time.monotonic()
        if agora - ultimo_status >= 3:
            try:
                frames_resumo = [
                    f"{f.name or '(sem nome)'}={f.url[:90]}" for f in page.frames[:10]
                ]
            except Exception:
                frames_resumo = []
            try:
                hash_atual = page.evaluate("() => location.hash")
            except Exception:
                hash_atual = "(indisponível)"
            _log(
                linhas,
                f"AGUARDANDO MB52 | {int(agora-inicio)}s | URL={url_atual[:180]} "
                f"| HASH={hash_atual[:160]} | REENTRADA_FIORI_REALIZADA={recarregamento_automatico_feito} "
                f"| FRAMES={frames_resumo}"
            )
            ultimo_status = agora

        time.sleep(0.10)

    _salvar_diagnostico_frames(page, linhas, "TIMEOUT_LOCALIZACAO")
    url_final = page.url or ""
    try:
        hash_final = page.evaluate("() => location.hash")
    except Exception:
        hash_final = "(indisponível)"
    if "/sap/bc/ui2/flp" not in url_final.lower():
        raise TimeoutError(
            "A AUTENTICAÇÃO SAP NÃO RETORNOU AO FIORI NO TEMPO LIMITE. "
            f"URL FINAL: {url_final[:240]}. A ABA FOI MANTIDA ABERTA."
        )
    raise TimeoutError(
        "O FIORI NÃO ABRIU OS CONTROLES DA MB52 PELO DEEP-LINK Shell-startGUI. "
        f"DUAS TENTATIVAS DE DEEP-LINK REALIZADAS: {recarregamento_automatico_feito}. "
        f"HASH FINAL: {hash_final}. Consulte log/mb52_playwright.log e o diagnóstico."
    )


def _locator_visivel(frame, elemento_id):
    _verificar_cancelamento()
    seletor = _seletor_id(elemento_id)
    locator = frame.locator(seletor).filter(visible=True)
    quantidade = locator.count()
    if quantidade != 1:
        raise RuntimeError(
            f"CONTROLE {elemento_id}: esperado exatamente 1 elemento visível no frame "
            f"'{frame.name or '(sem nome)'}', encontrado(s): {quantidade}."
        )
    return locator


def _aguardar(frame, elemento_id, timeout=30, visivel=True):
    _verificar_cancelamento()
    locator = frame.locator(_seletor_id(elemento_id))
    estado = "visible" if visivel else "attached"
    locator.first.wait_for(state=estado, timeout=timeout * 1000)
    if visivel:
        return _locator_visivel(frame, elemento_id)
    if locator.count() != 1:
        raise RuntimeError(f"CONTROLE {elemento_id} AUSENTE OU AMBÍGUO.")
    return locator.first


def _clicar(frame, elemento_id, timeout=30):
    _verificar_cancelamento()
    locator = _aguardar(frame, elemento_id, timeout=timeout)
    try:
        locator.click(timeout=8000)
    except Exception:
        # Mantém o fallback do SAP GUI for HTML apenas para controles customizados.
        locator.evaluate("el => el.click()")


def _aguardar_desaparecer(frame, elemento_id, timeout=15):
    _verificar_cancelamento()
    seletor = _seletor_id(elemento_id)
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            visiveis = frame.locator(seletor).filter(visible=True)
            if visiveis.count() == 0:
                return
        except Exception:
            return
        time.sleep(0.15)
    raise TimeoutError(f"O CONTROLE {elemento_id} CONTINUOU VISÍVEL APÓS {timeout}s.")


def _diagnostico_campo(frame, elemento_id):
    _verificar_cancelamento()
    try:
        locator = frame.locator(_seletor_id(elemento_id)).first
        if locator.count() == 0:
            return {"id": elemento_id, "encontrado": False}
        return locator.evaluate("""el => ({
            encontrado: true,
            tag: el.tagName,
            type: el.getAttribute('type'),
            value: el.value ?? null,
            atributo_value: el.getAttribute('value'),
            title: el.getAttribute('title'),
            aria_label: el.getAttribute('aria-label'),
            disabled: !!el.disabled,
            readOnly: !!el.readOnly,
            visible: !!(el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden'),
            lsdata: el.getAttribute('lsdata'),
            outerHTML: el.outerHTML.slice(0, 1200)
        })""")
    except Exception as exc:
        return {"id": elemento_id, "diagnostico_erro": f"{type(exc).__name__}: {exc}"}


def _salvar_diagnostico_frames(page, linhas, motivo):
    _verificar_cancelamento()
    dados = {"motivo": motivo, "frames": []}
    for indice, frame in enumerate(page.frames):
        _verificar_cancelamento()
        item = {"indice": indice, "nome": frame.name, "url": frame.url, "campos": []}
        try:
            item["inputs_sap_visiveis"] = frame.locator("input[id], button[id], [role=button][id]").evaluate_all("""els => els.filter(el => el.getClientRects().length).slice(0,100).map(el => ({
                id: el.id, tag: el.tagName, type: el.getAttribute('type'), title: el.getAttribute('title'),
                aria: el.getAttribute('aria-label'), value: ('value' in el ? el.value : null),
                lsdata: el.getAttribute('lsdata')
            }))""")
        except Exception as exc:
            item["inputs_sap_erro"] = f"{type(exc).__name__}: {exc}"
        for elemento_id in (ID_MATERIAL, ID_SELECAO, ID_CENTRO, ID_DEPOSITO, ID_SELECAO_MULTIPLA_DEPOSITO, ID_UPLOAD_CLIPBOARD, ID_LOTE, ID_LAYOUT):
            _verificar_cancelamento()
            try:
                if frame.locator(_seletor_id(elemento_id)).count():
                    item["campos"].append(_diagnostico_campo(frame, elemento_id))
            except Exception as exc:
                item["erro"] = f"{type(exc).__name__}: {exc}"
        dados["frames"].append(item)
    try:
        PASTA_LOG.mkdir(parents=True, exist_ok=True)
        caminho = PASTA_LOG / "mb52_playwright_diagnostico.json"
        import json
        caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
        _log(linhas, f"DIAGNÓSTICO DOS FRAMES SALVO: {caminho}")
    except Exception as exc:
        _log(linhas, f"NÃO FOI POSSÍVEL SALVAR DIAGNÓSTICO: {type(exc).__name__}: {exc}")


def _valor_campo_atual(frame, elemento_id):
    """Lê sempre por um locator novo; o SAP pode recriar o input após input/change."""
    _verificar_cancelamento()
    seletor = _seletor_id(elemento_id)
    atual = frame.locator(seletor).filter(visible=True)
    if atual.count() != 1:
        return None
    try:
        return atual.input_value(timeout=1200)
    except Exception:
        return None


def _preencher(frame, elemento_id, valor, timeout=20):
    _verificar_cancelamento()
    esperado = str(valor or "")
    locator = _aguardar(frame, elemento_id, timeout=timeout)

    # Não provocar eventos em campos que já estão vazios. Em especial, o
    # seletor de material da MB52 (ct=CBS) é recriado pelo SAP após fill("").
    try:
        valor_inicial = locator.input_value(timeout=3000)
    except Exception:
        valor_inicial = None
    if valor_inicial is not None and str(valor_inicial).strip() == esperado.strip():
        return

    try:
        locator.fill(esperado, timeout=8000)
    except Exception as exc:
        diagnostico = _diagnostico_campo(frame, elemento_id)
        raise RuntimeError(
            f"NÃO FOI POSSÍVEL DIGITAR NO CAMPO {elemento_id}. "
            f"Detalhe: {type(exc).__name__}: {exc}. Campo: {diagnostico}"
        ) from exc

    # O SAP GUI for HTML pode substituir o elemento depois do fill(). Nunca
    # reutilizar o locator antigo para pressionar TAB ou validar o resultado.
    # Se o input continuar ativo, enviar TAB pelo teclado da página evita que
    # Playwright espere por uma referência DOM que o SAP já descartou.
    try:
        ativo = frame.evaluate(
            "id => !!document.activeElement && document.activeElement.id === id",
            elemento_id,
        )
        if ativo and esperado.strip():
            frame.page.keyboard.press("Tab")
    except Exception:
        # O SAP pode ter recriado o input durante o fill; nesse caso o blur já
        # ocorreu e a confirmação abaixo será feita pelo elemento atual.
        pass

    limite = time.monotonic() + 5
    ultimo_valor = None
    while time.monotonic() < limite:
        _verificar_cancelamento()
        ultimo_valor = _valor_campo_atual(frame, elemento_id)
        if ultimo_valor is not None and str(ultimo_valor).strip() == esperado.strip():
            return
        time.sleep(0.15)

    diagnostico = _diagnostico_campo(frame, elemento_id)
    raise RuntimeError(
        f"O CAMPO {elemento_id} NÃO CONFIRMOU O VALOR {esperado!r}. "
        f"ÚLTIMO VALOR LIDO: {ultimo_valor!r}. DIAGNÓSTICO: {diagnostico}"
    )


def _localizar_em_frames(page, elemento_id):
    """Localiza um controle no frame WebGUI atual; tolera frames antigos duplicados."""
    _verificar_cancelamento()
    frame_principal = _localizar_frame_mb52(page)
    ordem_frames = []
    if frame_principal is not None:
        ordem_frames.append(frame_principal)
    try:
        ordem_frames.extend(frame for frame in page.frames if frame is not frame_principal)
    except Exception:
        pass

    for frame in ordem_frames:
        _verificar_cancelamento()
        try:
            locator = frame.locator(_seletor_id(elemento_id))
            visiveis = locator.filter(visible=True)
            quantidade = visiveis.count()
            if quantidade == 1:
                return frame, visiveis
            if quantidade > 1:
                # IDs duplicados dentro do mesmo documento são resolvidos pelo
                # primeiro controle visível, como find_element(By.ID) no Selenium.
                return frame, visiveis.first
        except Exception:
            continue
    return None, None


def _aguardar_global(page, elemento_id, timeout=30):
    _verificar_cancelamento()
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        _verificar_cancelamento()
        frame, locator = _localizar_em_frames(page, elemento_id)
        if locator is not None:
            return frame, locator
        time.sleep(0.15)
    raise TimeoutError(f"CONTROLE NÃO ENCONTRADO EM NENHUM FRAME: {elemento_id}")


def _clicar_global(page, elemento_id, timeout=30):
    _verificar_cancelamento()
    _, locator = _aguardar_global(page, elemento_id, timeout)
    try:
        locator.click(timeout=8000)
    except Exception:
        locator.evaluate("el => el.click()")


def _preencher_global(page, elemento_id, valor, timeout=20):
    """Preenche como o MI04: Locator.fill + TAB global + leitura do valor atual.

    A cada etapa, relocaliza o controle no frame SAP atual. O GUI for HTML pode
    recriar o iframe/input durante input/change, então não se reutiliza referência
    de Locator/Frame depois do preenchimento.
    """
    _verificar_cancelamento()
    esperado = str(valor or "")
    _, locator = _aguardar_global(page, elemento_id, timeout=timeout)
    try:
        atual = locator.input_value(timeout=1500)
    except Exception:
        atual = None
    if atual is not None and str(atual).strip() == esperado.strip():
        return

    erro_preenchimento = None
    try:
        locator.fill(esperado, timeout=8000)
    except Exception as exc:
        erro_preenchimento = exc

    # O campo pode ser recriado pelo SAP logo após input/change. A tecla TAB é
    # enviada pelo teclado da página, não pelo Locator antigo que pode ter sido
    # detached. Isso reproduz a confirmação do MI04 sem stale-element.
    try:
        frame_atual, _ = _aguardar_global(page, elemento_id, timeout=3)
        ativo = frame_atual.evaluate(
            "id => !!document.activeElement && document.activeElement.id === id",
            elemento_id,
        )
        if ativo:
            page.keyboard.press("Tab")
    except Exception:
        try:
            page.keyboard.press("Tab")
        except Exception:
            pass

    limite = time.monotonic() + 8
    ultimo_valor = None
    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            _, locator_atual = _localizar_em_frames(page, elemento_id)
            if locator_atual is not None:
                ultimo_valor = locator_atual.input_value(timeout=1200)
                if str(ultimo_valor or "").strip() == esperado.strip():
                    return
        except Exception:
            pass
        time.sleep(0.15)

    detalhe = f"; valor lido={ultimo_valor!r}"
    if erro_preenchimento is not None:
        detalhe += f"; erro inicial={type(erro_preenchimento).__name__}: {erro_preenchimento}"
    raise RuntimeError(f"NÃO FOI POSSÍVEL CONFIRMAR O CAMPO {elemento_id}{detalhe}.")


def _valor_campo_global(page, elemento_id, timeout=8):
    _verificar_cancelamento()
    _, locator = _aguardar_global(page, elemento_id, timeout)
    try:
        return locator.input_value(timeout=1500)
    except Exception:
        # O SAP pode recriar o elemento entre a localização e a leitura.
        _, locator_novo = _aguardar_global(page, elemento_id, timeout=3)
        return locator_novo.input_value(timeout=1500)


def _aguardar_desaparecer_global(page, elemento_id, timeout=15):
    """Aguarda o controle sumir, procurando de novo em todos os frames a cada ciclo."""
    _verificar_cancelamento()
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            _, locator = _localizar_em_frames(page, elemento_id)
            if locator is None or locator.count() == 0:
                return
        except Exception:
            # Recriação/desanexação do frame é normal durante atualizações SAP.
            pass
        time.sleep(0.15)
    raise TimeoutError(f"O CONTROLE {elemento_id} CONTINUOU VISÍVEL APÓS {timeout}s.")


def _copiar_para_clipboard(texto):
    """Copia texto Unicode para a área de transferência do Windows (SAP upload)."""
    _verificar_cancelamento()
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    dados = (texto + "\0").encode("utf-16-le")
    memoria = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
    if not memoria:
        raise ctypes.WinError(ctypes.get_last_error())
    ponteiro = kernel32.GlobalLock(memoria)
    if not ponteiro:
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(ponteiro, dados, len(dados))
    kernel32.GlobalUnlock(memoria)

    aberto = False
    limite = time.monotonic() + 3
    while time.monotonic() < limite:
        _verificar_cancelamento()
        if user32.OpenClipboard(None):
            aberto = True
            break
        time.sleep(0.08)
    if not aberto:
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())
        if not user32.SetClipboardData(CF_UNICODETEXT, memoria):
            raise ctypes.WinError(ctypes.get_last_error())
        memoria = None  # O Windows assume a propriedade da memória.
    finally:
        user32.CloseClipboard()
        if memoria:
            kernel32.GlobalFree(memoria)


def _selecionar_depositos(page, linhas):
    """Seleciona CD01, CD03 e CD07, relocalizando cada controle nos frames atuais."""
    _verificar_cancelamento()
    _log(linhas, "ABRINDO SELEÇÃO MÚLTIPLA DE DEPÓSITO...")
    _clicar_global(page, ID_SELECAO_MULTIPLA_DEPOSITO, timeout=20)
    _aguardar_global(page, ID_ELIMINAR, timeout=20)
    _log(linhas, "LIMPANDO SELEÇÃO ANTERIOR DE DEPÓSITOS...")
    _clicar_global(page, ID_ELIMINAR, timeout=20)
    time.sleep(0.25)

    _copiar_para_clipboard("\r\n".join(("CD01", "CD03", "CD07")))
    _log(linhas, "DEPÓSITOS CD01, CD03 E CD07 COPIADOS PARA A ÁREA DE TRANSFERÊNCIA.")
    _clicar_global(page, ID_UPLOAD_CLIPBOARD, timeout=20)
    time.sleep(0.4)
    _log(linhas, "CONFIRMANDO DEPÓSITOS (F8)...")
    _clicar_global(page, ID_TRANSFERIR, timeout=20)
    _aguardar_desaparecer_global(page, ID_TRANSFERIR, timeout=15)
    _aguardar_global(page, ID_CENTRO, timeout=20)
    _log(linhas, "DEPÓSITOS CONFIRMADOS.")


def _aguardar_download(arquivo, linhas, timeout=180):
    _verificar_cancelamento()
    _log(linhas, "AGUARDANDO CONCLUSÃO DO DOWNLOAD...")
    limite = time.monotonic() + timeout
    tamanho_anterior = -1
    estavel = 0
    while time.monotonic() < limite:
        _verificar_cancelamento()
        temporarios = [Path(str(arquivo) + ext) for ext in (".crdownload", ".tmp", ".part")]
        if arquivo.exists() and not any(x.exists() for x in temporarios):
            tamanho = arquivo.stat().st_size
            if tamanho > 0 and tamanho == tamanho_anterior:
                estavel += 1
            else:
                estavel = 0
            tamanho_anterior = tamanho
            if estavel >= 2:
                _log(linhas, f"DOWNLOAD CONCLUÍDO: {arquivo}")
                return
        time.sleep(0.3)
    raise TimeoutError(f"DOWNLOAD NÃO CONCLUÍDO EM {timeout}s: {arquivo}")


def _localizar_controles_mb52(page, linhas, timeout=180):
    _verificar_cancelamento()
    return _aguardar_frame_mb52(page, linhas, timeout=timeout)


def _executar_no_contexto(browser, context, linhas):
    # O painel ATD também roda dentro do perfil C:\EDGE. Portanto, a automação
    # SAP usa uma segunda ABA na MESMA JANELA, sem substituir o painel e sem
    # iniciar outro processo/janela do Edge.
    _verificar_cancelamento()
    paginas_antes = [p for p in context.pages if not p.is_closed()]
    page = context.new_page()
    # A aba SAP deve ficar visível para permitir seleção de conta/login Microsoft
    # na primeira execução. O painel permanece aberto na aba anterior.
    focar_aba_automacao(page)
    _log(
        linhas,
        r"NOVA ABA SAP CRIADA E TRAZIDA PARA PRIMEIRO PLANO NO EDGE C:\EDGE. "
        f"ABAS ANTES={len(paginas_antes)}; ABAS AGORA={len([p for p in context.pages if not p.is_closed()])}."
    )
    arquivo = None
    sucesso = False
    try:
        page.set_default_timeout(15000)
        _log(linhas, f"EDGE CONECTADO: {browser.version}")
        _log(linhas, "ABA SAP MB52 CRIADA; INICIANDO NAVEGAÇÃO DO FIORI.")

        def registrar_navegacao(frame):
            try:
                if frame == page.main_frame:
                    _log(linhas, f"NAVEGAÇÃO PRINCIPAL: {page.url}")
            except Exception:
                pass

        page.on("framenavigated", registrar_navegacao)
        page.on("pageerror", lambda erro: _log(linhas, f"ERRO JAVASCRIPT NO FIORI: {erro}"))
        _log(linhas, f"SOLICITANDO DEEP-LINK DIRETO DA MB52: {URL_MB52}")
        try:
            # Mesmo padrão do fluxo CN52N que já abre corretamente no projeto:
            # o atalho Shell-startGUI acompanha a navegação desde o primeiro request.
            resposta = page.goto(URL_MB52, wait_until="commit", timeout=45000)
            estado_foco = focar_aba_automacao(page)
            _log(linhas, f"NAVEGAÇÃO MB52 INICIADA. HTTP={getattr(resposta, 'status', None)}; URL={page.url}; ABA ATIVA={estado_foco}")
        except Exception as exc:
            # Mesmo com o timeout de navegação SAML, mantenha a tela de autenticação
            # visível para que o usuário possa selecionar a conta corporativa.
            focar_aba_automacao(page)
            raise RuntimeError(
                f"FALHA AO NAVEGAR PARA O FIORI: {type(exc).__name__}: {exc}; URL={page.url}"
            ) from exc
        frame_inicial = _localizar_controles_mb52(page, linhas, timeout=120)
        _log(linhas, f"FRAME INICIAL MB52 IDENTIFICADO: {frame_inicial.name or '(sem nome)'}.")

        # O SAP GUI for HTML substitui campos e, em algumas ações, recria o
        # próprio frame WebGUI. Por isso nenhum Locator/Frame antigo é guardado
        # entre passos: cada controle é localizado novamente em todos os frames,
        # exatamente como o fluxo Selenium original fazia ao voltar a default_content.
        _log(linhas, "PREENCHENDO TELA MB52...")
        material_atual = _valor_campo_global(page, ID_MATERIAL)
        if material_atual and material_atual.strip():
            _log(linhas, "CAMPO MATERIAL POSSUI CONTEÚDO; LIMPANDO...")
            _preencher_global(page, ID_MATERIAL, "")
        else:
            _log(linhas, "CAMPO MATERIAL JÁ ESTÁ VAZIO; SEM INTERAÇÃO DESNECESSÁRIA.")

        _clicar_global(page, ID_SELECAO, timeout=30)
        _aguardar_global(page, ID_ELIMINAR, timeout=30)
        _clicar_global(page, ID_ELIMINAR, timeout=30)
        time.sleep(0.25)
        _log(linhas, "CLICANDO EM TRANSFERIR (F8)...")
        _clicar_global(page, ID_TRANSFERIR, timeout=20)
        _aguardar_desaparecer_global(page, ID_TRANSFERIR, timeout=15)
        _aguardar_global(page, ID_CENTRO, timeout=30)

        _log(linhas, "PREENCHENDO CENTRO...")
        _preencher_global(page, ID_CENTRO, "RCG1")
        _log(linhas, "CENTRO CONFIRMADO. SELECIONANDO DEPÓSITOS DO PROJETO...")
        _selecionar_depositos(page, linhas)
        _log(linhas, "DEPÓSITOS CONFIRMADOS. PREENCHENDO LOTE...")
        _preencher_global(page, ID_LOTE, "")
        _log(linhas, "LOTE CONFIRMADO. SELECIONANDO OPÇÃO DE LAYOUT...")
        _clicar_global(page, ID_OPCAO)
        _preencher_global(page, ID_LAYOUT, "/LOG_AT")

        _log(linhas, "EXECUTANDO CONSULTA (F8)...")
        _clicar_global(page, ID_EXECUTAR, timeout=30)
        _log(linhas, "INICIANDO EXPORTAÇÃO DA MB52...")
        _clicar_global(page, ID_PLANILHA, timeout=120)
        _preencher_global(page, ID_NOME_EXPORTACAO, "TEMP")
        _clicar_global(page, ID_EXPORTAR, timeout=30)

        arquivo = _arquivo_saida()
        _log(linhas, f"NOME DO ARQUIVO DE SAÍDA: {arquivo.name}")
        _, campo_nome = _aguardar_global(page, ID_NOME_ARQUIVO, timeout=30)
        campo_nome.click()
        campo_nome.press("Control+A")
        campo_nome.press("Backspace")
        campo_nome.press_sequentially(arquivo.name, delay=0)
        campo_nome.press("Tab")

        _log(linhas, "CONFIRMANDO EXPORTAÇÃO E CAPTURANDO O DOWNLOAD REAL DO SAP...")
        # O SAP/GUI for HTML pode devolver um nome interno (às vezes um GUID)
        # sem extensão. Capturamos o evento de download do Playwright e salvamos
        # explicitamente como TEMP.xlsx, que é o formato esperado pelo ATD.
        try:
            with page.expect_download(timeout=180000) as download_info:
                try:
                    page.keyboard.press("Control+Enter")
                except Exception:
                    pass
                # Mantém o fallback do fluxo Selenium: se o botão OK continuar
                # visível depois do atalho, confirma-o dentro da mesma captura.
                try:
                    time.sleep(0.5)
                    _, botao_ok = _localizar_em_frames(page, ID_OK_EXPORTACAO)
                    if botao_ok is not None and botao_ok.is_visible():
                        botao_ok.click(timeout=3000)
                except Exception as exc:
                    _log(linhas, f"AVISO AO LOCALIZAR OK DA EXPORTAÇÃO: {type(exc).__name__}: {exc}")
            download = download_info.value
            nome_origem = download.suggested_filename or "(sem nome informado pelo SAP)"
            _log(linhas, f"NOME ORIGINAL INFORMADO PELO SAP: {nome_origem}")
            # O SAP pode enviar um nome interno/GUID no cabeçalho do download.
            # O ATD salva o conteúdo recebido com o nome fixo esperado pelo painel.
            download.save_as(str(arquivo))
            _log(linhas, f"ARQUIVO FINAL SALVO COMO: {arquivo.name}")
            _log(linhas, f"CAMINHO FINAL: {arquivo}")
        except Exception as exc:
            raise RuntimeError(
                "O SAP NÃO ENTREGOU UM EVENTO DE DOWNLOAD AO PLAYWRIGHT. "
                f"Detalhe: {type(exc).__name__}: {exc}"
            ) from exc

        # Não basta confiar na extensão. Verifica se o conteúdo é realmente
        # um pacote XLSX antes de permitir que o painel tente importar o arquivo.
        if not arquivo.is_file() or arquivo.stat().st_size == 0:
            raise RuntimeError(f"O DOWNLOAD FOI CAPTURADO, MAS O ARQUIVO ESTÁ VAZIO: {arquivo}")
        if not zipfile.is_zipfile(arquivo):
            amostra = arquivo.read_bytes()[:160]
            raise RuntimeError(
                "O SAP ENTREGOU UM ARQUIVO, MAS O CONTEÚDO NÃO É XLSX. "
                f"Nome original: {nome_origem!r}; início do conteúdo: {amostra!r}. "
                "O ATD preservou o arquivo para diagnóstico e não o importou."
            )
        with zipfile.ZipFile(arquivo) as pacote:
            nomes = set(pacote.namelist())
            if "[Content_Types].xml" not in nomes or "xl/workbook.xml" not in nomes:
                raise RuntimeError(
                    "O DOWNLOAD É UM ZIP, MAS NÃO CONTÉM A ESTRUTURA DE UMA PLANILHA XLSX. "
                    f"Arquivo preservado em: {arquivo}"
                )
        # Validação funcional adicional: abre a planilha pelo mesmo mecanismo
        # usado pelo endpoint do ATD, antes de devolver o caminho ao painel.
        try:
            workbook = load_workbook(arquivo, read_only=True, data_only=True)
            try:
                if not workbook.sheetnames:
                    raise RuntimeError("A planilha não contém abas.")
                nome_aba = workbook.sheetnames[0]
                _ = workbook[nome_aba].iter_rows(min_row=1, max_row=1, values_only=True).__next__()
            finally:
                workbook.close()
        except Exception as exc:
            raise RuntimeError(
                f"O ARQUIVO FOI SALVO COMO TEMP.xlsx, MAS NÃO PÔDE SER ABERTO COMO PLANILHA: {exc}"
            ) from exc
        if arquivo.name != "TEMP.xlsx":
            raise RuntimeError(f"NOME DE SAÍDA INVÁLIDO: {arquivo.name}; esperado TEMP.xlsx.")
        _log(linhas, "VALIDAÇÃO XLSX CONCLUÍDA: TEMP.xlsx ABERTO COM SUCESSO PELO OPENPYXL.")
        try:
            _clicar_global(page, ID_SAIR, timeout=8)
        except Exception:
            pass
        sucesso = True
        return str(arquivo)
    finally:
        # O Edge e o contexto persistente C:\EDGE pertencem ao ATD e ficam abertos.
        # Somente a aba SAP criada/reutilizada por este fluxo deve ser fechada
        # quando a automação termina com sucesso. Em caso de falha, ela permanece
        # aberta para inspeção e diagnóstico.
        try:
            if sucesso and not page.is_closed():
                try:
                    page.close()
                    _log(linhas, "ABA SAP MB52 FECHADA APOS CONCLUSAO. EDGE C:\\EDGE E ABA DO ATD PERMANECEM ABERTOS.")
                except Exception as exc:
                    _log(linhas, f"AVISO: NAO FOI POSSIVEL FECHAR A ABA SAP MB52: {type(exc).__name__}: {exc}")
            elif not sucesso and not page.is_closed():
                _log(linhas, "FALHA: ABA SAP MANTIDA ABERTA PARA INSPECAO.")
                try:
                    _salvar_diagnostico_frames(page, linhas, "FALHA_NA_AUTOMACAO")
                except Exception:
                    pass
        except Exception:
            pass


def executar_mb52_playwright():
    _verificar_cancelamento()
    linhas = []
    inicio = time.monotonic()
    try:
        PASTA_LOG.mkdir(parents=True, exist_ok=True)
        ARQUIVO_LOG.write_text("", encoding="utf-8")
    except OSError:
        pass
    _log(linhas, "INÍCIO DA AUTOMAÇÃO MB52 - PLAYWRIGHT")
    try:
        arquivo = executar_no_edge(
            lambda browser, context: _executar_no_contexto(browser, context, linhas),
            timeout=420,
        )
        _log(linhas, f"AUTOMAÇÃO CONCLUÍDA EM {time.monotonic() - inicio:.1f}s.")
        return {"arquivo": arquivo, "log": "\n".join(linhas)}
    except Exception as exc:
        _log(linhas, f"ERRO: {type(exc).__name__}: {exc}")
        raise RuntimeError("\n".join(linhas)) from exc
    finally:
        try:
            PASTA_LOG.mkdir(parents=True, exist_ok=True)
            ARQUIVO_LOG.write_text("\n".join(linhas) + "\n", encoding="utf-8")
        except Exception:
            pass
