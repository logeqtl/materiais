# Pacote inicial

Esta pasta recebe uma única vez o arquivo `SOLICITACAO_MATERIAIS_ATUALIZADOR_1.0.0.zip`.

Depois que o ZIP for enviado para esta pasta na branch `main`, a ação `Importar pacote inicial do aplicativo` valida o conteúdo, extrai somente os diretórios e arquivos permitidos para a raiz e remove o ZIP de bootstrap. A ação não extrai dados locais, históricos, cadastros, logs, credenciais ou `py/mro.py`.
