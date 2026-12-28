# SOLICITAÇÃO DE MATERIAIS

Aplicativo local para consulta e validação de solicitações de materiais via SAP Fiori.

## Versão publicada

A estrutura LITE inicia na versão **4.0.1**. O manifesto incremental está em [atualizacoes/manifest.json](atualizacoes/manifest.json).

## Estrutura

- **api/**: rotas e regras de negócio Flask.
- **automation/**: automações SAP via Playwright.
- **core/**: estado, configuração, logs e tarefas.
- **config/**: configuração centralizada SAP.
- **json/**: arquivos de configuração inicial e cadastros locais; não entram nas atualizações incrementais para preservar personalizações de cada computador.
- **static/** e **templates/**: interface.
- **dados/materiais.csv**: base oficial de materiais, publicada por fluxo próprio.
- **atualizador.py**: atualizador incremental transacional.
- **servidor.py**: servidor local Flask.

## Publicação de atualizações

Envie à branch main somente os arquivos do aplicativo que foram alterados, mantendo seus caminhos. Não é necessário gerar ou enviar outro ZIP.

O GitHub Actions calcula os hashes SHA-256, incrementa automaticamente a versão PATCH e atualiza o manifesto. Cada computador compara os hashes locais e baixa somente os arquivos novos ou modificados.

A base dados/materiais.csv possui manifesto separado. Arquivos JSON locais, planilhas, logs, históricos, credenciais e backups não são distribuídos nas atualizações incrementais.
