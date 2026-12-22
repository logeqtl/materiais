# -*- coding: utf-8 -*-
"""Adaptador Playwright com interface mínima compatível com os fluxos antigos.

A automação usa Playwright por CDP. Não instala nem inicia Selenium/WebDriver.
Cada processo conecta-se ao Edge C:\\EDGE iniciado e mantido pelo servidor Flask.
"""
from __future__ import annotations
from modulos.gerenciador_processos import verificar as _verificar_cancelamento

import json
import os
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from .playwright_edge import focar_aba_automacao

PERFIL_EDGE = Path(os.environ.get("SOLICITACAO_EDGE_PROFILE", r"C:\EDGE"))


class WebDriverException(Exception):
    pass


class StaleElementReferenceException(WebDriverException):
    pass


class NoSuchFrameException(WebDriverException):
    pass


class NoSuchElementException(WebDriverException):
    pass


class TimeoutException(WebDriverException):
    pass


class By:
    ID = "id"
    CSS_SELECTOR = "css selector"
    TAG_NAME = "tag name"
    XPATH = "xpath"


class Keys:
    BACKSPACE = "\ue003"
    TAB = "\ue004"
    ENTER = "\ue007"
    SHIFT = "\ue008"
    CONTROL = "\ue009"
    F3 = "\ue033"


class Options:
    """Compatibilidade com a criação anterior; o perfil é propriedade do servidor."""
    def __init__(self):
        _verificar_cancelamento()
        self.page_load_strategy = "domcontentloaded"
        self._experimental = {}

    def add_experimental_option(self, name, value):
        _verificar_cancelamento()
        self._experimental[name] = value


def _selector(by, value):
    _verificar_cancelamento()
    if by == By.ID:
        return "[id=" + json.dumps(str(value), ensure_ascii=False) + "]"
    if by == By.CSS_SELECTOR:
        return str(value)
    if by == By.TAG_NAME:
        return str(value)
    if by == By.XPATH:
        return "xpath=" + str(value)
    raise ValueError(f"Localizador não suportado: {by!r}")


def _key_name(value):
    _verificar_cancelamento()
    return {
        Keys.BACKSPACE: "Backspace",
        Keys.TAB: "Tab",
        Keys.ENTER: "Enter",
        Keys.SHIFT: "Shift",
        Keys.CONTROL: "Control",
        Keys.F3: "F3",
    }.get(value, str(value))


class Element:
    def __init__(self, driver, frame, selector=None, index=0, locator=None, element_handle=None):
        _verificar_cancelamento()
        self._driver = driver
        self._frame = frame
        self._selector = selector
        self._index = index
        self._locator_override = locator
        self._element_handle = element_handle

    @property
    def locator(self):
        _verificar_cancelamento()
        if self._locator_override is not None:
            return self._locator_override
        if self._element_handle is not None:
            raise WebDriverException("Este elemento foi retornado por JavaScript e não possui Locator próprio.")
        return self._frame.locator(self._selector).nth(self._index)

    def _handle(self):
        _verificar_cancelamento()
        if self._element_handle is not None:
            return self._element_handle
        try:
            handle = self.locator.element_handle(timeout=1500)
            if handle is None:
                raise NoSuchElementException(f"Elemento ausente: {self._selector}")
            return handle
        except PlaywrightTimeoutError as erro:
            raise NoSuchElementException(f"Elemento ausente: {self._selector}") from erro
        except PlaywrightError as erro:
            raise StaleElementReferenceException(str(erro)) from erro

    def get_attribute(self, name):
        _verificar_cancelamento()
        try:
            handle = self._handle()
            if name == "value":
                return handle.evaluate("el => el.value")
            if name == "checked":
                return str(bool(handle.evaluate("el => el.checked"))).lower()
            if self._element_handle is not None:
                return handle.get_attribute(name)
            return self.locator.get_attribute(name, timeout=1500)
        except PlaywrightError as erro:
            raise StaleElementReferenceException(str(erro)) from erro

    def get_property(self, name):
        _verificar_cancelamento()
        try:
            return self._handle().evaluate("(el, name) => el[name]", name)
        except PlaywrightError as erro:
            raise StaleElementReferenceException(str(erro)) from erro

    @property
    def text(self):
        _verificar_cancelamento()
        try:
            return self._handle().evaluate("el => el.innerText || el.textContent || ''") or ""
        except PlaywrightError as erro:
            raise StaleElementReferenceException(str(erro)) from erro

    @property
    def tag_name(self):
        _verificar_cancelamento()
        try:
            return self._handle().evaluate("el => el.tagName.toLowerCase()")
        except PlaywrightError as erro:
            raise StaleElementReferenceException(str(erro)) from erro

    def is_displayed(self):
        _verificar_cancelamento()
        try:
            return bool(self._handle().evaluate(
                "el => !!(el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden' "
                "&& getComputedStyle(el).display !== 'none')"
            ))
        except PlaywrightError:
            return False

    def is_enabled(self):
        _verificar_cancelamento()
        try:
            return self._handle().is_enabled()
        except PlaywrightError:
            return False

    def is_selected(self):
        _verificar_cancelamento()
        try:
            return bool(self._handle().evaluate(
                "el => ('checked' in el ? el.checked : el.getAttribute('aria-checked') === 'true')"
            ))
        except PlaywrightError:
            return False

    def click(self):
        _verificar_cancelamento()
        try:
            if self._element_handle is not None:
                self._element_handle.click(timeout=8000)
            else:
                self.locator.click(timeout=8000)
        except PlaywrightError as erro:
            raise WebDriverException(str(erro)) from erro

    def find_elements(self, by, value):
        _verificar_cancelamento()
        selector = _selector(by, value)
        try:
            if self._element_handle is not None:
                encontrados = self._element_handle.query_selector_all(selector)
                return [Element(self._driver, self._frame, selector, i, element_handle=el)
                        for i, el in enumerate(encontrados)]
            descendentes = self.locator.locator(selector)
            return [Element(self._driver, self._frame, selector, i, locator=descendentes.nth(i))
                    for i in range(descendentes.count())]
        except PlaywrightError:
            return []

    def find_element(self, by, value):
        _verificar_cancelamento()
        encontrados = self.find_elements(by, value)
        if not encontrados:
            raise NoSuchElementException(f"Elemento descendente não encontrado: {by}={value}")
        return encontrados[0]

    def send_keys(self, *values):
        _verificar_cancelamento()
        i = 0
        while i < len(values):
            _verificar_cancelamento()
            atual = values[i]
            try:
                if atual in (Keys.CONTROL, Keys.SHIFT) and i + 1 < len(values):
                    combo = f"{_key_name(atual)}+{_key_name(values[i + 1])}"
                    if self._element_handle is not None:
                        self._element_handle.press(combo, timeout=5000)
                    else:
                        self.locator.press(combo, timeout=5000)
                    i += 2
                    continue

                tecla = _key_name(atual)
                if atual in (Keys.BACKSPACE, Keys.TAB, Keys.ENTER, Keys.F3):
                    if self._element_handle is not None:
                        self._element_handle.press(tecla, timeout=5000)
                    else:
                        self.locator.press(tecla, timeout=5000)
                elif isinstance(atual, str) and atual:
                    if self._element_handle is not None:
                        self._element_handle.type(atual, timeout=10000)
                    else:
                        self.locator.press_sequentially(atual, timeout=10000)
            except PlaywrightError as erro:
                raise WebDriverException(str(erro)) from erro
            i += 1

    @property
    def content_frame(self):
        _verificar_cancelamento()
        try:
            frame = self._handle().content_frame()
            if frame is None:
                raise NoSuchFrameException("O elemento não contém um frame.")
            return frame
        except PlaywrightError as erro:
            raise NoSuchFrameException(str(erro)) from erro


class _SwitchTo:
    def __init__(self, driver):
        _verificar_cancelamento()
        self._driver = driver

    def default_content(self):
        _verificar_cancelamento()
        self._driver._ensure_page()
        self._driver._frame = self._driver._page.main_frame

    def parent_frame(self):
        _verificar_cancelamento()
        self._driver._ensure_page()
        parent = self._driver._frame.parent_frame
        self._driver._frame = parent or self._driver._page.main_frame

    def frame(self, frame_reference):
        _verificar_cancelamento()
        if isinstance(frame_reference, Element):
            self._driver._frame = frame_reference.content_frame
            return
        raise NoSuchFrameException("Referência de frame inválida.")

    def window(self, handle):
        _verificar_cancelamento()
        self._driver._refresh_pages()
        page = self._driver._pages.get(str(handle))
        if page is None or page.is_closed():
            raise WebDriverException(f"Aba não encontrada: {handle}")
        self._driver._page = page
        self._driver._frame = page.main_frame
        # A automação SAP/SharePoint deve ficar visível para eventual autenticação.
        focar_aba_automacao(self._driver._page)

    def new_window(self, type_hint="tab"):
        _verificar_cancelamento()
        if type_hint not in ("tab", "window"):
            raise WebDriverException(f"Tipo de janela não suportado: {type_hint}")
        self._driver.open_new_tab()

    @property
    def active_element(self):
        _verificar_cancelamento()
        self._driver._ensure_page()
        return Element(self._driver, self._driver._frame, ":focus", 0)


class _Service:
    def __init__(self, driver):
        _verificar_cancelamento()
        self._driver = driver

    def stop(self):
        _verificar_cancelamento()
        self._driver.disconnect()


class Driver:
    def __init__(self, options=None):
        _verificar_cancelamento()
        self._pw = sync_playwright().start()
        active_port = PERFIL_EDGE / "DevToolsActivePort"
        limite = time.monotonic() + 7.0
        porta = None
        endpoint = None
        while time.monotonic() < limite:
            _verificar_cancelamento()
            try:
                linhas = active_port.read_text(encoding="utf-8").splitlines()
                candidato = int(linhas[0].strip())
                if 1 <= candidato <= 65535:
                    porta = candidato
                    caminho = linhas[1].strip() if len(linhas) > 1 else ""
                    endpoint = (caminho if caminho.startswith(("ws://", "wss://"))
                                else f"ws://127.0.0.1:{porta}{caminho}" if caminho.startswith("/")
                                else f"http://127.0.0.1:{porta}")
                    break
            except (OSError, ValueError, IndexError):
                time.sleep(0.08)
        if porta is None or endpoint is None:
            self._pw.stop()
            raise RuntimeError(
                f"EDGE PLAYWRIGHT NÃO ESTÁ ATIVO. NÃO FOI ENCONTRADO UM ENDPOINT CDP VÁLIDO EM {active_port}. "
                "Abra o painel primeiro e tente novamente."
            )

        try:
            self._browser = self._pw.chromium.connect_over_cdp(endpoint, timeout=5000)
            if not self._browser.contexts:
                raise RuntimeError("O EDGE DEDICADO NÃO DISPONIBILIZOU O CONTEXTO PRINCIPAL.")
            self._context = self._browser.contexts[0]
        except Exception:
            self._pw.stop()
            raise

        self._pages = {}
        self._page = None
        self._frame = None
        self.switch_to = _SwitchTo(self)
        self.service = _Service(self)
        self._refresh_pages()
        pages = [p for p in self._context.pages if not p.is_closed()]
        if pages:
            self._page = pages[0]
            self._frame = self._page.main_frame

    def _ensure_page(self):
        _verificar_cancelamento()
        self._refresh_pages()
        if self._page is None or self._page.is_closed():
            pages = [p for p in self._context.pages if not p.is_closed()]
            if not pages:
                raise WebDriverException("Não há nenhuma aba aberta no Edge dedicado.")
            self._page = pages[0]
            self._frame = self._page.main_frame
        if self._frame is None:
            self._frame = self._page.main_frame

    def _refresh_pages(self):
        _verificar_cancelamento()
        for page in self._context.pages:
            _verificar_cancelamento()
            self._pages.setdefault(str(id(page)), page)
        self._pages = {handle: page for handle, page in self._pages.items() if not page.is_closed()}

    def open_new_tab(self, url=None):
        _verificar_cancelamento()
        page = self._context.new_page()
        handle = str(id(page))
        self._pages[handle] = page
        self._page = page
        self._frame = page.main_frame
        # Exibe a nova aba de automação para permitir autenticação/interação do usuário.
        focar_aba_automacao(page)
        if url:
            self.get(url)
        return handle

    def get(self, url):
        _verificar_cancelamento()
        self._ensure_page()
        try:
            self._page.goto(url, wait_until="domcontentloaded", timeout=60000)
            focar_aba_automacao(self._page)
            self._frame = self._page.main_frame
        except PlaywrightError as erro:
            # As rotinas SharePoint já tratam navegação incompleta quando o domínio chegou.
            raise WebDriverException(str(erro)) from erro

    @property
    def window_handles(self):
        _verificar_cancelamento()
        self._refresh_pages()
        return list(self._pages.keys())

    @property
    def current_window_handle(self):
        _verificar_cancelamento()
        return str(id(self._page)) if self._page else None

    @property
    def current_url(self):
        _verificar_cancelamento()
        return self._page.url if self._page and not self._page.is_closed() else ""

    @property
    def title(self):
        _verificar_cancelamento()
        if not self._page or self._page.is_closed():
            return ""
        try:
            return self._page.title()
        except PlaywrightError:
            return ""

    def find_elements(self, by, value):
        _verificar_cancelamento()
        self._ensure_page()
        selector = _selector(by, value)
        try:
            loc = self._frame.locator(selector)
            return [Element(self, self._frame, selector, i) for i in range(loc.count())]
        except PlaywrightError:
            return []

    def find_element(self, by, value):
        _verificar_cancelamento()
        elementos = self.find_elements(by, value)
        if not elementos:
            raise NoSuchElementException(f"Elemento não encontrado: {by}={value}")
        return elementos[0]

    def execute_script(self, script, *args):
        _verificar_cancelamento()
        self._ensure_page()

        def normalizar(valor):
            _verificar_cancelamento()
            if isinstance(valor, Element):
                return valor._handle()
            if isinstance(valor, (list, tuple)):
                return [normalizar(item) for item in valor]
            if isinstance(valor, dict):
                return {chave: normalizar(item) for chave, item in valor.items()}
            return valor

        argumentos = [normalizar(valor) for valor in args]
        expressao = "(__args) => (function(){" + str(script) + "}).apply(null, __args)"
        try:
            resultado = self._frame.evaluate_handle(expressao, argumentos)
            elemento = resultado.as_element()
            if elemento is not None:
                return Element(self, self._frame, element_handle=elemento)
            try:
                return resultado.json_value()
            finally:
                resultado.dispose()
        except PlaywrightError as erro:
            raise WebDriverException(str(erro)) from erro

    def close(self):
        _verificar_cancelamento()
        self._ensure_page()
        pagina = self._page
        try:
            pagina.close()
        except PlaywrightError as erro:
            raise WebDriverException(str(erro)) from erro
        self._refresh_pages()
        restantes = list(self._pages.values())
        self._page = restantes[0] if restantes else None
        self._frame = self._page.main_frame if self._page else None

    def disconnect(self):
        """Desconecta somente este cliente CDP, sem fechar o Edge do servidor."""
        # Não chamar browser.close(): o Edge e o contexto persistente pertencem
        # ao servidor Flask. Parar o Playwright local encerra apenas esta conexão.
        _verificar_cancelamento()
        try:
            self._pw.stop()
        except Exception:
            pass

    def quit(self):
        _verificar_cancelamento()
        self.disconnect()

    def set_page_load_timeout(self, seconds):
        _verificar_cancelamento()
        self._page_load_timeout = float(seconds)

    def set_script_timeout(self, seconds):
        _verificar_cancelamento()
        self._script_timeout = float(seconds)

    def implicitly_wait(self, seconds):
        _verificar_cancelamento()
        self._implicit_wait = float(seconds)

    def save_screenshot(self, path):
        _verificar_cancelamento()
        self._ensure_page()
        self._page.screenshot(path=str(path), full_page=True)


class _WebDriverFactory:
    @staticmethod
    def Edge(options=None):
        _verificar_cancelamento()
        return Driver(options=options)


webdriver = _WebDriverFactory()


class WebDriverWait:
    def __init__(self, driver, timeout, poll_frequency=0.5):
        _verificar_cancelamento()
        self.driver = driver
        self.timeout = float(timeout)
        self.poll_frequency = max(0.05, float(poll_frequency))

    def until(self, method, message=""):
        _verificar_cancelamento()
        deadline = time.monotonic() + self.timeout
        last_error = None
        while time.monotonic() < deadline:
            _verificar_cancelamento()
            try:
                resultado = method(self.driver)
                if resultado:
                    return resultado
            except (PlaywrightError, WebDriverException, NoSuchElementException) as erro:
                last_error = erro
            time.sleep(self.poll_frequency)
        detalhe = f": {last_error}" if last_error else ""
        raise TimeoutException(message or f"Condição não atendida em {self.timeout:.1f}s{detalhe}")

    def until_not(self, method, message=""):
        _verificar_cancelamento()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            _verificar_cancelamento()
            try:
                if not method(self.driver):
                    return True
            except (PlaywrightError, WebDriverException, NoSuchElementException):
                return True
            time.sleep(self.poll_frequency)
        raise TimeoutException(message or f"Condição permaneceu ativa por {self.timeout:.1f}s")


class _ExpectedConditions:
    @staticmethod
    def presence_of_element_located(locator):
        _verificar_cancelamento()
        by, value = locator
        def cond(driver):
            _verificar_cancelamento()
            try:
                return driver.find_element(by, value)
            except WebDriverException:
                return False
        return cond

    @staticmethod
    def element_to_be_clickable(locator):
        _verificar_cancelamento()
        by, value = locator
        def cond(driver):
            _verificar_cancelamento()
            try:
                elemento = driver.find_element(by, value)
                return elemento if elemento.is_displayed() and elemento.is_enabled() else False
            except WebDriverException:
                return False
        return cond


EC = _ExpectedConditions()
