# Publicação de atualizações

## Como atualizar o aplicativo

1. Altere somente o arquivo ou módulo que precisa ser atualizado.
2. Envie esse arquivo à branch main, mantendo o caminho da estrutura atual:
   - api/
   - automation/
   - core/
   - config/
   - static/
   - templates/
   - arquivos de inicialização permitidos na raiz.
3. Faça o commit na branch main.
4. Aguarde o workflow **Atualizar manifesto automaticamente** terminar com sucesso.

**Não é necessário enviar um ZIP novo.** O workflow gera os hashes SHA-256, incrementa automaticamente o PATCH (4.0.1 para 4.0.2, 4.0.3 e assim por diante) e atualiza atualizacoes/manifest.json. O atualizador de cada computador baixa somente os arquivos que realmente mudaram.

## Arquivos que não devem ser incluídos nas atualizações

- json/: configurações e cadastros locais, preservados em cada computador.
- dados/: arquivos operacionais. A base oficial dados/materiais.csv possui publicação própria.
- Planilhas, bancos de dados, logs, históricos, backups, credenciais e arquivos pessoais.

Não edite manualmente atualizacoes/manifest.json. Não envie novamente o ZIP de migração depois da versão 4.0.1.
