# SOLICITAÇÃO DE MATERIAIS

Aplicativo local para consulta e validação de solicitações de materiais via SAP Fiori.

## Versão publicada

A nova estrutura LITE inicia na versão **4.0.1**. O manifesto incremental está em [`atualizacoes/manifest.json`](atualizacoes/manifest.json).

## Estrutura

- `api/`: rotas e regras de negócio Flask.
- `automation/`: automações SAP via Playwright.
- `core/`: estado, configuração, logs e tarefas.
- `config/`: configuração centralizada SAP.
- `json/`: cadastros e configurações de referência distribuídas pelo atualizador.
- `static/` e `templates/`: interface.
- `dados/materiais.csv`: base oficial de materiais, publicada por fluxo próprio.
- `atualizador.py`: atualizador incremental transacional.
- `servidor.py`: servidor local Flask.

## Publicação de atualizações

As alterações de arquivos do aplicativo enviadas à branch `main` acionam o GitHub Actions. O workflow calcula SHA-256, incrementa automaticamente o PATCH e atualiza o manifesto. Os computadores baixam somente arquivos novos ou modificados.

A base `dados/materiais.csv` possui manifesto separado. Arquivos operacionais, planilhas, logs, históricos, credenciais e backups não são distribuídos.
