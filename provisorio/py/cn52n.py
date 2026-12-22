# -*- coding: utf-8 -*-
"""Entrada histórica da CN52N.

A CN52N é executada diretamente pelo endpoint Flask /cn52n_fiori, em
modulos.cn52n_playwright, reutilizando a sessão Playwright proprietária do
servidor e o Edge persistente C:\\EDGE. Este arquivo não deve abrir um segundo
processo, navegador ou conexão CDP.
"""
import sys

if __name__ == "__main__":
    print(
        "A CN52N agora é executada pelo painel Solicitação de Materiais. "
        "Abra solicitar.vbs e utilize Executar no SAP > CN52N."
    )
    sys.exit(2)
