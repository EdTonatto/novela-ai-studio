# Novela AI Studio · 0.2.0
Orquestrador de produção de histórias animadas, Hybrid Mode. O ChatGPT prepara roteiro e direção; o aplicativo local importa e organiza. A fase 2 adiciona HeyGen Turbo/Instant. O render Blender, sincronização e montagem virão em fases posteriores. Nenhuma síntese paga ocorre sem confirmação local.

## Fase 1
- Aplicativo React/TypeScript, API FastAPI em loopback (127.0.0.1:8765), SQLite local em `~/.novela-ai/studio.sqlite3`.
- Projetos, revisão otimista, importação/exportação JSON, histórico de alterações na API, verificação estrutural e storyboard.
- MCP remoto (Cloudflare Worker + D1), com fila persistente, request_key idempotente, status e importação automática por polling local (15 s). Um único computador consumidor por fila nesta versão.
- Shell Tauri 2 (desenvolvimento, sem instalador e sem sidecar empacotado).
- A estrutura narrativa v1 representa 11 beats: 1 regra (até 2s), 4 exemplos, problema, 3 tentativas, twist e final (20s ou mais). Os beats poderão receber subcenas de direção na fase de timeline. Validação estrutural não garante coerência ou duração real das falas.

## Fase 2 — voz (Hybrid)
- Na aba **Vozes**, vincule um ID HeyGen ativo a cada personagem. O catálogo oferece vozes públicas e privadas; é possível ouvir a prévia quando disponível.
- Configure o modelo Instant ou Turbo por projeto ou selecione Smart para manter uma preferência por personagem. Smart começa em Instant e não escolhe automaticamente o vencedor: compare uma fala por A/B, ouça e escolha a preferência. Vozes profissionais são restritas ao Instant.
- Direção por fala usa emotion, pace e estágio narrativo para ajustar velocidade, variação de tom e expressividade (não interpreta automaticamente toda acting_note; a nota é exibida para revisão). Parâmetros são heurísticas ajustáveis.
- Estime o custo via API HeyGen antes de confirmar. Estimativa expira em 10 minutos; não é cobrança final. Cache por texto, voz e parâmetros evita cobranças repetidas; regeneração explícita pode cobrar novamente. Falha incerta interrompe a fila; confira o uso no HeyGen antes de regenerar.
- WAVs locais em `~/.novela-ai/voices/` (ou pasta do banco configurado), metadados e timings em SQLite; duração medida do WAV. Timings podem estar indisponíveis dependendo da resposta. API de áudio permite ouvir e usar o material localmente.
- Para configurar a credencial, no mesmo terminal PowerShell antes de iniciar o app:
  ```powershell
  $secret = Read-Host "Chave HeyGen" -AsSecureString
  $env:HEYGEN_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
  ```
  Não envie a chave pelo chat nem a inclua no repositório; ela permanece no ambiente do processo backend.
- O adaptador usa a API oficial v3, com `heygen-voice-1` e `heygen-voice-1-turbo`. Testes usam provider simulado, sem chamadas pagas. Integração real deve ser validada com uma primeira fala pequena aprovada por você.
- Pipeline futuro: os timings e duração real alimentam a timeline; geração de legendas, alinhamento de cenas e Blender ainda não estão implementados.
- A interface de provider permite adicionar ElevenLabs depois; nenhum serviço ElevenLabs é chamado hoje.

## Windows
Instale Python 3.11+ e Node.js 22+. No PowerShell, na raiz:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-dev.ps1
```
Abra http://127.0.0.1:5173. Importe `examples/abracos.json` (outline demonstrativo, não roteiro final narrado).
Para modo desktop de desenvolvimento, instale o Rust e pré-requisitos Tauri/Visual Studio Build Tools/WebView2. Inicie o backend em um terminal e, em outro:
```powershell
cd frontend
npm ci
npm run tauri -- dev
```
O Tauri abre a mesma interface; o backend precisa ser iniciado separadamente. O instalador Windows completo e o empacotamento do backend estão pendentes. Não é necessário Blender para rodar esta fase.

## Linux/macOS
`./scripts/start-dev.sh` ou inicie os serviços manualmente:
```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m novela
# outro terminal, na raiz:
cd frontend && npm ci && npm run dev
```

## MCP remoto: provisionamento
1. Na Cloudflare, crie um D1 novo: `novela-ai-mcp`.
2. Em `mcp/wrangler.toml` substitua o placeholder pelo ID D1.
3. Em `mcp/`, execute `npm ci`, `npx wrangler login` e `npx wrangler d1 migrations apply novela-ai-mcp --remote`.
4. Crie dois segredos diferentes, aleatórios e de pelo menos 32 caracteres. Use `npx wrangler secret put MCP_TOKEN` e `npx wrangler secret put WORKER_TOKEN`. Não coloque segredos em arquivos versionados ou chat.
5. `npm run deploy`. Configure no computador as variáveis de ambiente:
   - `NOVELA_REMOTE_URL=https://<worker>.<subdominio>.workers.dev` (sem /mcp).
   - `NOVELA_WORKER_TOKEN` (segredo exclusivo do consumidor).
6. O cliente MCP pode acessar `https://<worker>.<subdominio>.workers.dev/mcp` usando Authorization Bearer com MCP_TOKEN. A autenticação atual é por token estático, não OAuth; a conexão direta ao ChatGPT depende de suporte a essa autenticação ou de implementação posterior de OAuth. Não compartilhe o token com o backend web.
7. Ferramentas MCP: `get_story_schema`, `submit_story` (request_key, story), `get_story_status`. A submissão só importa o roteiro, não dispara serviços pagos. O worker local consulta a fila; o painel permite sincronizar manualmente.

Ambiente de testes local: `cd mcp; cp .dev.vars.example .dev.vars` (troque os segredos); `npx wrangler d1 migrations apply novela-ai-mcp --local`; `npm run dev`. Use `NOVELA_REMOTE_URL=http://127.0.0.1:8787`. Configure um ID D1 válido no TOML antes de rodar Wrangler. Nunca publique o arquivo .dev.vars.

## Testes
```bash
cd backend && python -m unittest discover -s tests -v
cd ../frontend && npm ci && npm run build
cd ../mcp && npm ci && npm run check && npm test
```
O smoke test MCP executa o handler real com um adaptador D1 de teste sobre SQLite; não comprova implantação Cloudflare.
O contrato canônico é o modelo Pydantic em backend/novela/models.py. Para regenerar o JSON Schema compartilhado na raiz: `(cd backend && python -c 'from novela.models import Story; import json; print(json.dumps(Story.model_json_schema(),ensure_ascii=False,indent=2))') > mcp/schema/story.json`.

## Limites e próximas fases
A API é local e deve permanecer em loopback; não é um servidor de uso público multiusuário. Não exponha a porta 8765. Fila remota guarda roteiros em D1 (retenção/limpeza e multi-worker com lease serão implementados depois). Não há produção de vídeo, montagem de áudio em timeline, edição de assets, publicação automática, nem conexão Cloudflare provisionada automaticamente. A fase 2 mantém o contrato narrativo existente.
