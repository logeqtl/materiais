# Publicação de atualizações

1. Faça alterações nos diretórios `api/`, `automation/`, `core/`, `config/`, `json/`, `static/` ou `templates/`, ou nos arquivos de inicialização permitidos da raiz.
2. Envie o commit para a branch `main`.
3. O workflow **Atualizar manifesto automaticamente** calcula os hashes SHA-256, incrementa a versão PATCH e publica `atualizacoes/manifest.json`.
4. Depois que o workflow terminar com sucesso, os computadores identificam os arquivos alterados e oferecem a atualização incremental.

Não edite manualmente `atualizacoes/manifest.json`. Não publique planilhas operacionais, logs, históricos, backups, credenciais ou arquivos locais. A base `dados/materiais.csv` é publicada pelo workflow próprio da base de materiais.
