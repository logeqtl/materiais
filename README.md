# SOLICITAÇÃO DE MATERIAIS

Repositório oficial do aplicativo SOLICITAÇÃO DE MATERIAIS.

## Distribuição e atualizações

- Branch oficial: `main`
- Versão inicial preparada: `1.0.0`
- Manifesto: `atualizacoes/manifest.json`
- URL pública do manifesto: `https://raw.githubusercontent.com/logeqtl/materiais/main/atualizacoes/manifest.json`

O cliente compara hashes SHA-256 e baixa somente os arquivos alterados. Históricos, cadastros, dados operacionais, logs, credenciais e configurações locais não fazem parte da distribuição pública.

## Carga inicial do código

Uma única vez, o mantenedor deve enviar `SOLICITACAO_MATERIAIS_ATUALIZADOR_1.0.0.zip` para a pasta `bootstrap/` nesta branch. A ação do GitHub `Importar pacote inicial do aplicativo` valida o ZIP, confere os arquivos citados no manifesto, extrai somente os caminhos permitidos para a raiz e remove o arquivo temporário. Depois dessa carga inicial, as próximas versões podem ser publicadas com `python py/publicar_atualizacao.py` e commits normais na `main`.

## Proteção de dados locais

O processo de importação e o atualizador não incluem nem substituem banco de histórico, dados, cadastros, planilhas, logs, backups, credenciais, configurações pessoais ou `py/mro.py`.
