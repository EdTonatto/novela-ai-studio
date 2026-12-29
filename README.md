# Novela AI Studio · 0.11.0
Orquestrador de produção de histórias animadas, Hybrid Mode. O ChatGPT prepara roteiro e direção; o aplicativo local importa e organiza. A fase 2 adiciona HeyGen Turbo/Instant; a fase 3 calcula a timeline, sincroniza legendas, monta a narração e prepara um arquivo de timing para Blender. A fase 4 gera cenas 3D estilizadas no Blender e vídeo visual; a fase 5 monta narração, legendas, trilhas opcionais e MP4 final localmente. A fase 5.1 adiciona a direção sonora adaptativa e uma biblioteca de áudio compartilhada. A fase 5.2 permite importar e exportar pacotes sonoros, editar metadados e acompanhar uso. Nenhuma síntese paga ocorre sem confirmação local.

## Fase 1
- Aplicativo React/TypeScript, API FastAPI em loopback (127.0.0.1:8765), SQLite local em `~/.novela-ai/studio.sqlite3`.
- Projetos, revisão otimista, importação/exportação JSON, histórico de alterações na API, verificação estrutural e storyboard.
- MCP remoto (Cloudflare Worker + D1), com fila persistente, request_key idempotente, status e importação automática por polling local (15 s). Um único computador consumidor por fila nesta versão.
- Shell Tauri 2 (desenvolvimento, sem instalador e sem sidecar empacotado).
- A estrutura narrativa v1 representa 11 beats: 1 regra (até 2s), 4 exemplos, problema, 3 tentativas, twist e final (20s ou mais). Cada beat corresponde a uma cena do contrato v1; subcenas de direção continuam planejadas. Validação estrutural não garante coerência ou duração real das falas.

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
- A timeline usa os tempos reais quando disponíveis. A geração visual de cenas e o render final ainda não estão implementados.
- A interface de provider permite adicionar ElevenLabs depois; nenhum serviço ElevenLabs é chamado hoje.

## Fase 3 — timeline, áudio e legendas
1. Abra o projeto, configure as vozes e gere os WAVs. Na aba **Timeline**, você também pode planejar sem voz: nesse caso, as durações e legendas são estimadas, nunca tratadas como alinhamento real.
2. O cálculo preserva as falas sem cortes e sem aceleração. Cada cena ocupa pelo menos seu orçamento de tempo e aumenta se voz e pausas não couberem. O início e o fim visual são quantizados em frames; áudio e legendas usam milissegundos. A pausa inicial/final não é aplicada ao hook. Escolha 24/30/60 fps, intervalo entre falas, pausas, tamanho das legendas ou duração mínima de cada cena. Salve para recalcular. Configurações persistem no SQLite, separadas do roteiro MCP.
3. O painel avisa quando a regra excede 2 s, o final tem menos de 20 s ou a duração sai de 120–180 s. A estrutura narrativa e a disponibilidade do áudio também são verificadas. O status "Pronto" é de planejamento, não de vídeo publicado. Quando a legenda é estimada, revise-a manualmente.
4. A trilha de áudio, cenas e legendas são interativas. A prévia de narração completa monta um WAV mono PCM16 com silêncio nas pausas e movimenta o playhead; o quadro vertical mostra somente texto da cena e legenda, não uma animação. O player por fala usa os clipes já gerados. O FFmpeg é necessário apenas se algum WAV precisar ser convertido para o formato padrão do master (mono PCM16, taxa da primeira fala).
5. Exporte JSON, SRT e VTT mesmo em rascunho (nomes sinalizados quando houver estimativa). Exporte **Pacote Blender** quando todas as falas tiverem áudio atual. O ZIP inclui `timeline.json`, `captions.srt`, `captions.vtt`, `narration.wav`, `audio/*.wav` e `blender_import.py`. Pacote pode conter avisos; não equivale a aprovação narrativa. IDs de planejamento detectam alterações de roteiro, perfis, áudio e configurações antes do download.
6. Extraia o ZIP e, no terminal dentro da pasta extraída, execute:
   ```powershell
   blender -b --factory-startup --python blender_import.py -- timeline.json timing.blend
   ```
   Se Blender não estiver no PATH, use o caminho completo do executável. Abra `timing.blend`: resolução 1080×1920, FPS, frame final, marcadores de cenas, WAV na sequenciadora e manifesto embutido (Text Editor). Mantenha o WAV ao lado do arquivo. O script cria um projeto de timing vazio, não personagens, cenários, câmera ou animações. Foi validado em Blender 4.3.2, não em todas as versões.
7. Limites: até 300 falas por timeline; montagem WAV de até 10 minutos (o objetivo permanece 2–3 min). Timestamps de palavra/caractere são usados somente quando alinháveis ao texto; caso contrário, os tempos são aproximados e marcados como estimados. Não há editor manual de cada palavra nesta versão.

## Fase 4 — motor visual local
- Abra **Visual 3D**. O motor interpreta palavras-chave de localização, texto, personagem e estágio e sugere a direção. A interpretação é heurística; revise o storyboard antes de renderizar. O estilo inicial é 3D blocado original, não uma cópia de assets Roblox.
- Personagens procedurais com proporção infantil/adulta, pele, cabelo (curto/longo/cacheado), camiseta e calça. Os perfis são consistentes em todas as cenas e salvos no SQLite. Outros estilos (realista, frutas humanoides etc.), importação de modelos externos e roupas complexas ficam para futuras fases.
- Cenários: rua, parque, escola, hospital, casa, mansão e interior. Objetos: moedas, presente, ursinho, limonada, cão e livros. Selecione até 4 personagens e 4 objetos por cena. Os perfis e a direção podem ser editados sem alterar o contrato MCP v1.
- Ações: repouso, gestos de fala, acenar, andar estilizado, tristeza, celebração, gesto de abraço; expressões e movimentação geradas por keyframes. Diálogos têm movimento aproximado de boca conforme o intervalo da fala, sem lip-sync fonético; narração em off não move a boca. Não é motion capture, simulação de contato ou atuação semântica.
- Câmeras abertas, médias e closes, cortes automáticos a cada 6 s para beats longos, com pequena aproximação. A cena final privilegia close e luz quente por padrão. Ajuste iluminação e câmera manualmente.
- Render local em Blender Eevee, qualidade rascunho 360×640, padrão 720×1280 ou Full HD 1080×1920 (9:16). Inicie prévia PNG, projeto .blend editável, cena MP4 ou filme visual MP4 concatenado via FFmpeg. O .blend contém uma cena por beat, câmeras, keyframes, materiais, uma sequência master e manifesto embutido. A saída é silenciosa; narração e legendas continuam disponíveis pela fase 3. A montagem final automatizada está na aba Montagem (fase 5).
- Fila local de um trabalho de cada vez, com cancelamento, estado persistente, logs e identificação da versão do plano. Artefatos ficam em `~/.novela-ai/visual/<job-id>/` (ou ao lado do banco configurado). A interface só usa a prévia da versão atual. Reiniciar o backend marca jobs interrompidos; arquivos antigos não são apagados automaticamente.
- Blender no PATH (testado 4.3.2) e FFmpeg para concatenar filme. Renderização em GPU depende de instalação e drivers; Full HD de 2–3 min pode demorar muito. Limite de 40 cenas por .blend/filme e até 180 s de filme. Renders individuais podem ser mais longos, respeitando a duração da timeline.
- A sincronização visual respeita frames da timeline, inclusive quando ainda estimada. Nenhum serviço de geração de imagem/vídeo externo é chamado.
- Validação: testes de API, imagem de prévia real, criação/reabertura de .blend e render real de dois trechos curtos concatenados. Não foi renderizado um filme completo de 2–3 min em Full HD nem testado hardware Windows nesta fase.

## Fase 5 — montagem audiovisual local
1. Gere as vozes, revise a Timeline e renderize o **filme visual completo** (não uma cena isolada) na aba Visual 3D. Abra **Montagem**. O Studio oferece somente renders prontos da versão atual da direção e timeline. Se roteiro, vozes ou direção tiverem mudado, recalcule e renderize novamente.
2. A narração é reconstruída a partir dos WAVs da timeline, sem cortes nem aceleração. O FFprobe confere FPS, número de frames, duração e resolução do render. Fontes incompletas ou incompatíveis são rejeitadas. A montagem é limitada a três minutos; é possível exportar testes mais curtos com avisos de produção.
3. Opcionalmente importe trilhas e efeitos de áudio de sua autoria ou autorizados (WAV, MP3, M4A, AAC, OGG ou FLAC; até 40 MB e 10 min por áudio). O arquivo é validado e convertido localmente para WAV PCM16 estéreo a 48 kHz. Não existe busca ou download de música protegida nem geração de música no app nesta fase; a biblioteca usa apenas arquivos fornecidos por você. Até 12 efeitos podem ser posicionados em segundos na timeline.
4. Ajuste ganho da narração (0–200%), música (0–100%, padrão 12%) e cada efeito. Música pode repetir, receber fade inicial/final e ducking automático durante narração; o mix tem limitador de pico. Não há normalização LUFS alvo nem gerador de áudio externo nesta fase.
5. Escolha legenda limpa, pop animada, destaque na primeira palavra ou sem texto queimado. Tamanho, cor de destaque e margem inferior são configuráveis (referência 1080×1920). O modo de destaque não é karaokê fonético. A regra pode aparecer no topo nos primeiros dois segundos. Fontes usam Arial ou fallback local do libass; a prévia da UI é ilustrativa, e os tempos reais ou estimados vêm da timeline. Revise legendas estimadas.
6. Escolha cortes originais ou breve passagem pelo preto nos cortes, sem sobreposição de cenas nem alteração de frames. A resolução final é a mesma do render (360×640, 720×1280 ou 1080×1920). Escolha compressão H.264 CRF 18, 20 ou 26 na interface.
7. Clique **Montar vídeo final**. Um job local por vez, com cancelamento, progresso FFmpeg, log, manifesto e resultado verificado. Baixe MP4 H.264/AAC, SRT e ASS. Os ajustes de trabalhos anteriores podem ser reutilizados pela interface. O resultado é conferido com FFprobe após render; nenhuma publicação automática.
8. Os arquivos ficam em `~/.novela-ai/assembly/<job-id>/` e áudios em `~/.novela-ai/assembly/assets/` (ou ao lado do banco configurado). Os jobs são persistidos, reinício marca interrompidos e a limpeza dos arquivos é manual.
9. Requer FFmpeg e FFprobe no PATH, FFmpeg com libx264, AAC, libass (para legendas/regra), sidechaincompress e alimiter. Testado no FFmpeg 7.1.6; Windows e render Full HD de 2–3 minutos ainda precisam de validação real. Nenhum crédito adicional de IA é usado na montagem.

## Fase 5.1 — Smart Sound Engine
- Na aba **Som**, importe músicas instrumentais, efeitos e ambientes de sua autoria ou com licença adequada. A biblioteca é compartilhada entre projetos; os arquivos convertidos ficam localmente em `~/.novela-ai/assembly/sound-library/` e o catálogo no SQLite. Ouça, filtre, renomeie, classifique e arquive os itens. Registre a origem/licença no campo de origem. Os formatos e limites são os mesmos da fase 5. O catálogo começa vazio; não há downloads nem geração automática de música.
- O motor interpreta as etapas do roteiro e, em cenas intermediárias, emoções explícitas das falas. Sugere curiosidade na regra, comédia nos exemplos, tristeza/tensão no problema, esperança e tensão nas tentativas, revelação no twist e alegria no desfecho. Seleciona faixas por categoria de forma determinística por projeto; se não houver categoria específica, tenta música neutra. Ambientes são sugeridos por palavras-chave de localização, e efeitos por eventos narrativos. A direção é heurística e não analisa semanticamente o áudio.
- Revise a timeline de três pistas (música, efeitos, ambiente), selecione arquivos, edite seus intervalos, ganhos, repetição e fades e aprove o plano. Regiões musicais adjacentes recebem crossfade, e regiões consecutivas com a mesma faixa/ganho são unificadas para não reiniciar a música. O ganho inicial de música é 12%, de ambientes 8%, e efeitos 25–35%. Espaços sem arquivo disponível ficam silenciosos e são indicados; importar novos arquivos não altera automaticamente um plano aprovado.
- Na aba **Montagem**, selecione **Adaptativo** (padrão da interface), usando o plano aprovado da timeline atual. FFmpeg mistura as pistas com ducking na música durante as falas, fades e limitador, preservando os frames e o alinhamento. O modo **Manual** mantém a montagem da fase 5 e pode ser usado sem biblioteca. Os efeitos manuais, quando configurados, são adicionais.
- Alterações na timeline exigem nova aprovação; arquivar um áudio usado ou alterar seu tipo invalida a aprovação. O plano e seus ativos entram no manifesto da montagem. Até 60 regiões por plano, 180 s de duração; o motor não gera música nem efeitos por IA. A sugestão de catálogo inicial está em [docs/sound-library-starter.md](docs/sound-library-starter.md).
- Validação automatizada: seleção de arco emocional, crossfade, importação e edição de catálogo, versionamento do plano e render audiovisual real com FFmpeg. Não foram avaliadas faixas musicais reais nem exportações completas de 2–3 minutos em Windows.


## Fase 5.2 — Sound Library Manager
1. Baixe o Starter Sound Pack separadamente (o repositório não contém músicas). Na aba **Som**, clique **Importar pacote ZIP** e selecione o arquivo completo, sem extrair. Aguarde o resultado de importação: os arquivos são validados, convertidos para WAV PCM16 estéreo 48 kHz e catalogados conforme o manifesto. O catálogo não altera planos já aprovados. Para aplicar novas trilhas, recalcule as sugestões e aprove a direção.
2. A importação aceita pacotes `novela-sound-pack` versão 1, com `manifest.json` na raiz e caminhos relativos de áudios. Cada entrada deve ter `path`, `name`, `kind`, `category`, `sha256` do arquivo no ZIP. Campos opcionais: `origin`, `active`, `favorite`, `tags`, `intensity`, `rhythm`, `instruments`. Campos informativos como duração não substituem a duração medida pelo FFmpeg. ZIPs inseguros, arquivos corrompidos, categorias incompatíveis e checksums incorretos são rejeitados antes de inserir qualquer áudio.
3. Cópias idênticas (hash do arquivo original ou WAV convertido) na mesma combinação de tipo/categoria são ignoradas, preservando metadados e favoritos existentes; o mesmo som em categorias diferentes é permitido. Não há detecção de similaridade musical ou fingerprint acústico de diferentes codificações.
4. Filtre por tipo, categoria, favoritos, arquivados, tags e instrumentos; ordene por nome, menor uso ou uso recente. Edite intensidade, ritmo, instrumentos, nome, origem/licença e tags manualmente. As sugestões priorizam menor contagem de montagens bem-sucedidas, depois uso menos recente, favoritos e desempate determinístico. O histórico conta uma vez por áudio por montagem adaptativa concluída (a partir da 0.5.2), não por trecho nem por visualização.
5. **Exportar backup ZIP** gera um pacote com WAVs originais do catálogo local, ativos e arquivados, metadados e checksums. Pode reimportá-lo em outro Studio. O backup é do catálogo, não dos projetos nem do histórico de montagens; IDs podem ser recriados na nova instalação. O limite por pacote é 500 áudios, 512 MiB compactados e 2 GiB descompactados/decodificados, 40 MiB por arquivo (WAV de pacote até 116 MiB para acomodar o PCM de 10 minutos). O backup pode ser armazenado manualmente em nuvem; não há integração automática com Cloudflare R2, nem transferência de áudio via MCP nesta fase.
6. A pasta padrão continua `~/.novela-ai/assembly/sound-library/`. Para mudar de disco, feche o Studio/backend, faça backup do banco e dos áudios, copie todo o conteúdo da pasta antiga para a nova (mantendo os nomes UUID), e configure `NOVELA_SOUND_LIBRARY_DIR` antes de reiniciar. Por exemplo, no PowerShell:
   ```powershell
   $env:NOVELA_SOUND_LIBRARY_DIR = "D:\NovelaAI\SoundLibrary"
   ```
   A aba Som mostra o caminho efetivo. Não há movimentação automática nem exclusão da pasta antiga. O SQLite continua no local original.
7. Validado por testes de importação, deduplicação, segurança de ZIP, restauração, metadados, favoritos, uso e render adaptativo; teste real com Starter Sound Pack de 100 áudios, reimportação com 100 duplicados, exportação e verificação do ZIP. Não houve teste de instalação no Windows nem sincronização de backup com nuvem.


## Fase 6 — direção cinematográfica local
- O storyboard **Visual 3D** agora inclui direção de expressão, enquadramento, foco por personagem, movimento de câmera, duração máxima dos planos automáticos, efeito visual da regra e opções de boca sincronizada / rosto iluminado no final. A lista de planos mostra os cortes por segundos e o foco. Planos são determinísticos, sem modificar o contrato MCP v1, os tempos de áudio/legendas ou a duração em frames.
- O motor sugere cortes por etapa narrativa e início de diálogos, respeitando a timeline e a duração máxima automática. Enquadramentos abertos, médios, close e detalhe de objeto; movimento estático, aproximação, afastamento, deslocamento e arco lateral. O close acompanha o ponto do rosto e usa profundidade de campo. O final automático reserva o último plano para o rosto do protagonista e iluminação adicional quente; é possível desativar esse comportamento. A prévia de um final mostra o último frame.
- Personagens blocados originais têm articulações de ombro/cotovelo, quadril/joelho, cabeça e tronco, olhos com piscadas, sobrancelhas, sorrisos/tristeza e lágrimas em ação de choro. Andar, correr, brincar, falar, ouvir, reagir, acenar, celebrar, abraçar, pegar e entregar objetos são presets animados. Tentativas recebem intensidade progressiva; abraço aproxima dois personagens e retorna para o close final. Props móveis (moeda, presente, ursinho, livros) podem se deslocar até a mão e passar entre personagens.
- Boca: visemes (fechada, arredondada, aberta, larga, mordida e pequena) baseados em letras e nos tempos de caracteres ou palavras quando fornecidos pelo HeyGen; caso contrário, usam intervalos proporcionais ao texto. Apenas diálogo movimenta a boca; narração não. É aproximação grafema/viseme, **não** alinhamento fonético por análise acústica e não garante leitura labial precisa. O motor usa emoções por fala para a expressão, não compreende toda nota de atuação.
- Efeitos visuais opcionais para regras (moedas, relógio, brilho, barreira) sugeridos por palavras-chave ou selecionados manualmente. Não são simulações completas das regras de um universo ficcional. Personagens e objetos continuam procedurais; não há IK/retargeting, motion capture, detecção física de contato, importação de rig externo ou geração semântica arbitrária de animações. Revise abraços e entrega de objetos em cada enquadramento.
- A versão do motor visual passa a visual-2.0; os renders antigos tornam-se desatualizados para a montagem e precisam ser gerados novamente. Configurações antigas permanecem válidas e recebem defaults para campos novos. O render continua local, sem novos créditos de IA. Testado com Blender 4.3.2/FFmpeg, incluindo arquivo .blend reaberto (articulações e transferência de objeto), prévia e montagem ponta a ponta de 69 frames/2,3 segundos com provedor de voz simulado; não equivale à validação de um filme de 2–3 minutos em Full HD no Windows.


## Fase 7 — biblioteca visual
- A aba **Visual 3D** possui catálogo compartilhado entre todos os projetos: 13 presets iniciais editáveis/copíaveis (crianças, adultos, personagens arredondados e cinco frutas humanoides: maçã, morango, banana, laranja, pera). Edite estilo, proporção, cores, seis roupas, seis opções de cabelo, cinco acessórios ou nenhum. Salve o perfil atual com um nome para reutilizar em outro projeto; aplicar um preset copia a aparência, não cria vínculo mutável entre episódios.
- Três estilos procedurais originais (blocado, arredondado e frutas humanoides) preservam o rig de atuação da fase 6. A direção sugere o estilo/fruta por palavras-chave do roteiro; ajuste pelo editor. Humanos realistas exigem modelos externos; não há gerador de personagens realistas nem cópia de personagens proprietários.
- 15 cenários procedurais (incluindo quarto, cozinha, loja, parquinho, praia, floresta, praça e ponto de ônibus), 14 objetos (incluindo celular, mochila, guarda-chuva, bola, flor, relógio, chave e coração). Até quatro objetos por cena, somando nativos e importados. Escolha cenário/objetos por cena no storyboard. Modelos externos podem substituir o cenário ou entrar como personagens/props.
- Importe arquivos próprios e confiáveis GLB, FBX ou BLEND (64 MiB por fonte), escolhendo tipo e origem/licença; o Blender converte para GLB estático auto-contido, com miniatura quando disponível. Deduplicação por SHA-256 de fonte dentro do mesmo tipo. O catálogo permite busca, tags, origem e arquivar sem apagar. Modelos arquivados continuam disponíveis a projetos que já os usam. A biblioteca fica em `~/.novela-ai/visual-library/` (ou ao lado do banco configurado); metadados no SQLite. Não é sincronizada por MCP/nuvem; para backup copie a pasta e o banco com o backend fechado.
- A conversão executa o Blender em processo separado com autoexec desabilitado, aceita até 200 meshes / 300 mil vértices e 180 s por conversão, rejeita GLBs com referências externas e BLENDs com bibliotecas vinculadas. Não importe arquivos não confiáveis: não equivale a um sandbox de segurança. Não preserva rigs, drivers, animações, constraints, luzes, câmeras ou texturas externas; materiais e texturas embutidas compatíveis com GLB podem sobreviver à conversão. O original não é copiado para a biblioteca, mantenha-o separadamente.
- Ajuste escala e orientação de modelos; cenário permite deslocamento XYZ, e objetos importados permitem posição XYZ, escala e rotação. Personagens importados têm animação global simples, sem articulação facial/corporal automática, adaptação de rig ou lip-sync. Props externos são estáticos; não recebem a animação de passar à mão da fase 6.
- O plano registra os hashes dos modelos usados. A cópia validada (até 24 modelos / 512 MiB por render) acompanha cada job, e o arquivo .blend incorpora geometrias e imagens compatíveis. Alterações de metadados não mudam aparência; arquivo ausente ou incompatível bloqueia a renderização. A versão visual-3.0 invalida renders das fases anteriores; regenere-os. Não altera contrato MCP, duração, timing, áudio nem legendas.
- Validação: importações reais dos três formatos, identificação de cópias, miniaturas, render de personagem procedural e modelos importados, geração de .blend com os 13 presets. Testes no Blender 4.3.2 em Linux; não foi validado no Windows nem em filme completo de 2–3 min.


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
O Tauri abre a mesma interface; o backend precisa ser iniciado separadamente. O instalador Windows completo e o empacotamento do backend estão pendentes. Não é necessário Blender para usar a interface; ele é necessário para gerar o timing .blend e os renders da fase 4.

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
1. Na Cloudflare, crie um D1 novo: `novela-ai-db`.
2. Em `mcp/wrangler.toml` substitua o placeholder pelo ID D1.
3. Em `mcp/`, execute `npm ci`, `npx wrangler login` e `npx wrangler d1 migrations apply novela-ai-db --remote`.
4. Crie dois segredos diferentes, aleatórios e de pelo menos 32 caracteres. Use `npx wrangler secret put OAUTH_OWNER_SECRET` e `npx wrangler secret put WORKER_TOKEN`. Não coloque segredos em arquivos versionados ou chat.
5. `npm run deploy`. Configure no computador as variáveis de ambiente:
   - `NOVELA_REMOTE_URL=https://<worker>.<subdominio>.workers.dev` (sem /mcp).
   - `NOVELA_WORKER_TOKEN` (segredo exclusivo do consumidor).
6. No ChatGPT, cadastre a URL HTTPS terminada em `/mcp` com autenticação OAuth. O servidor anuncia automaticamente os endpoints, aceita registro dinâmico de clientes e PKCE S256. Na página de consentimento, informe sua chave privada `OAUTH_OWNER_SECRET` (não o WORKER_TOKEN). O antigo MCP_TOKEN não é mais aceito para acessar /mcp.
7. Ferramentas MCP: `get_story_schema`, `submit_story` (request_key, story), `get_story_status`. A submissão só importa o roteiro, não dispara serviços pagos. O worker local consulta a fila; o painel permite sincronizar manualmente.

Ambiente de testes local: `cd mcp; cp .dev.vars.example .dev.vars` (troque os segredos); `npx wrangler d1 migrations apply novela-ai-db --local`; `npm run dev`. Use `NOVELA_REMOTE_URL=http://127.0.0.1:8787`. Configure um ID D1 válido no TOML antes de rodar Wrangler. Nunca publique o arquivo .dev.vars.

## Testes
```bash
cd backend && python -m unittest discover -s tests -v
cd ../frontend && npm ci && npm run build
cd ../mcp && npm ci && npm run check && npm test
```
O smoke test MCP executa o handler real com um adaptador D1 de teste sobre SQLite; não comprova implantação Cloudflare.
O contrato canônico é o modelo Pydantic em backend/novela/models.py. Para regenerar o JSON Schema compartilhado na raiz: `(cd backend && python -c 'from novela.models import Story; import json; print(json.dumps(Story.model_json_schema(),ensure_ascii=False,indent=2))') > mcp/schema/story.json`.

## Limites e próximas fases
A API é local e deve permanecer em loopback; não é um servidor de uso público multiusuário. Não exponha a porta 8765. Fila remota guarda roteiros em D1 (retenção/limpeza e multi-worker com lease serão implementados depois). O motor visual produz MP4 silencioso; a fase 5 monta o MP4 audiovisual final. Publicação automática, biblioteca de áudio gerada por IA, lip-sync fonético e instalador distribuível continuam pendentes. As fases 2–7 mantêm o contrato narrativo existente. A conexão Cloudflare ainda requer provisionamento.

## Fase 8 — Story Intelligence Engine
- **Projetos → Criar história**: quatro roteiros originais de partida (feriados, amizade, família e saudade), sem API. Escolha a criança e a duração; o gerador respeita a estrutura de 11 beats do contrato v1. O modo automático evita modelos semelhantes na memória recente; quando eles se esgotam, use o briefing livre. Não é um LLM e não inventa indefinidamente novos enredos.
- **Preparar briefing ChatGPT**: copia tema, protagonista, duração, formato, regras narrativas e até 20 resumos recentes. Cole no ChatGPT para criar um roteiro novo. A importação continua usando JSON v1 ou o MCP existente; nenhuma chamada externa é automática.
- **História**: análise editorial heurística de estrutura, ritmo, perspectiva, tentativas, twist, final e originalidade textual. A duração usa a timeline atual (áudio real quando completo, estimativa/mista quando não); não prevê retenção, não prova lógica semântica nem mede qualidade da atuação. A revisão humana e a prévia visual continuam essenciais.
- Bíblia narrativa, checklist e notas ficam no SQLite local por revisão. A aprovação exige todos os critérios marcados e ausência de bloqueios objetivos; uma nova edição do roteiro exige nova revisão. Bloqueios de timing posteriores invalidam o estado efetivo enquanto persistirem. A aprovação editorial não impede outras etapas nem significa que o vídeo foi renderizado.
- Memória local consulta até 200 projetos e 200 revisões aprovadas; compara texto por palavras e sequência, mostra até 10 correspondências e 50 registros recentes. Sinônimos, traduções ou estruturas parecidas podem passar despercebidos; não é deduplicação semântica. Nenhum dado é enviado fora do Studio automaticamente. O briefing inclui resumos locais apenas quando você copia e usa.

## Fase 9 — Automated Production Pipeline
- Abra **Produção** no menu global ou dentro de um projeto. Escolha um ou vários projetos, qualidade (360×640, 720×1280, 1080×1920), som adaptativo ou somente voz e estilo das legendas. Cada trabalho fica vinculado à revisão selecionada. Não há geração automática de roteiros nesta etapa.
- O pipeline verifica estrutura, aprovação editorial na aba História, perfis de voz, disponibilidade dos modelos e Blender/FFmpeg/FFprobe antes de estimar voz. Se algo faltar, pausa com mensagem. Revise o projeto e clique Retomar. A revisão narrativa é obrigatória no pipeline; as ferramentas manuais continuam disponíveis.
- Áudios atuais em cache não são cobrados novamente. Se houver falas novas, o trabalho aguarda uma estimativa HeyGen (válida por 10 min) e o botão **Autorizar geração paga**. A autorização vale somente para aquela estimativa. O pipeline nunca pede regeneração paga automática; falha incerta exige conferência manual na aba Vozes. O cancelamento solicitado durante voz deixa a chamada corrente terminar e interrompe antes da próxima (uma chamada já iniciada pode cobrar).
- Com as vozes reais, valida a timeline e os limites narrativos de duração. Som adaptativo usa uma direção já aprovada ou aguarda aprovação das sugestões da biblioteca local; use a aba Som para editar/ouvir. Lacunas ficam silenciosas. O render gera filme completo e a montagem produz MP4/SRT/manifesto, com as verificações dos motores existentes.
- Fila persistente em SQLite, um trabalho do pipeline em processamento por vez; trabalhos aguardando decisões não ocupam o renderizador. O backend precisa estar aberto. Se reiniciar, trabalhos abertos são pausados; retome explicitamente. Uma autorização de voz não é reutilizada após reinício. Reutiliza cache de voz e filmes prontos do mesmo plano e qualidade; render parcial é refeito, não retomado por frame. Alterações de direção/timing exigem recalcular; nova revisão do roteiro exige novo trabalho. Não apaga os artefatos manuais ou anteriores.
- Mostra andamento por etapa, progresso do motor quando disponível e estimativas de custo do projeto por situação (pronto, incerto, falha, em andamento), inclusive chamadas manuais. As autorizações do pipeline são registradas separadamente; não representam fatura real. Exportação é download local, sem publicação automática em redes sociais.
- Testes de coordenação usam voz simulada e jobs de render/montagem simulados; os testes existentes de mídia continuam independentes. O pipeline completo em Full HD e HeyGen real ainda requer validação na máquina Windows.

## Fase 10 — Publishing & Content Management Engine
- **Publicações → Vídeos prontos**: detecta automaticamente montagens manuais e do pipeline com estado pronto. Cada render tem registro próprio; título e revisão originais vêm do manifesto, quando disponível. O arquivo não é duplicado. Arquivos removidos do disco aparecem indisponíveis. Busque títulos, séries, tags, organize temporada/episódio e arquive sem excluir mídias.
- Edite título, descrição e hashtags compartilhados. Os textos são formatados para YouTube Shorts, TikTok e Instagram Reels; revise as regras e limites atuais de cada plataforma. Os registros por plataforma guardam data, status, notas, link e snapshot do texto. A marcação de publicação é manual e não verifica visibilidade externa.
- Capas 1080×1920: extraia um quadro do MP4 via FFmpeg ou importe JPG/PNG/WebP próprio de até 10 MiB; Pillow corrige orientação e recorta ao centro. A capa fica localmente em `~/.novela-ai/publishing/<job-id>.jpg`. Atualize dependências com `pip install -r backend/requirements.txt`. Não gera arte nova com IA nem altera o vídeo.
- **Calendário editorial**: agenda planejada por plataforma, com horário convertido para UTC no SQLite e exibido no fuso do dispositivo. Exibe registros do mês e atrasos. Não dispara publicação nem notificação automática.
- **Pacote de publicação**: ZIP do MP4, legenda SRT e capa quando disponíveis, texto e JSON editorial por plataforma. O ZIP temporário é removido após o download. Abra o painel da plataforma para finalizar e registre o link no Studio.
- **YouTube opcional**: upload isolado como privado via YouTube Data API v3. Crie/autorize seu aplicativo OAuth com escopo `https://www.googleapis.com/auth/youtube.upload`, obtenha um access token para o canal correto e configure `NOVELA_YOUTUBE_ACCESS_TOKEN` apenas no ambiente do processo backend (token temporário, sem login/refresh automático nesta fase). Não cole token no chat, repositório ou frontend. O botão só executa após confirmação explícita de direitos, privacidade, público infantil e declaração de mídia sintética realista. O resultado registra o ID e link privado; abra YouTube Studio para conferir processamento, capa, classificação Shorts, configurações e publicação. Não envia capa automaticamente, não agenda remotamente e não publica publicamente pela API. Em interrupção ou resposta incerta, confira o Studio; não há reenvio automático.
- TikTok e Instagram: pacote e registro manual nesta versão. Integração direta exige aplicativo e permissões autorizadas; nenhuma mídia é enviada sem sua ação. Referências oficiais: [YouTube upload](https://developers.google.com/youtube/data/guides/uploading_a_video), [protocolo resumable](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol), [TikTok Content Posting](https://developers.tiktok.com/docs/en/content-posting-api-overview), [Instagram API](https://developers.facebook.com/docs/instagram-platform/).
- Testes de API, persistência, recuperação de estado e contrato HTTP usam token e servidor simulados; nenhum vídeo foi enviado a conta real.

## Fase 11 — Beta desktop Windows x64
- O instalador NSIS atual é por usuário, sem exigir Python, Node, Rust nem terminal do usuário. O backend FastAPI é empacotado em modo **onedir** com PyInstaller; scripts necessários ao Blender também são incluídos como recursos. O Tauri inicia o backend em uma porta loopback dinâmica, usa token de sessão para mutações/configuração e encerra o processo ao fechar. Uma trava evita duas instâncias desktop sobre o mesmo banco padrão; não rode o backend dev simultaneamente sobre esse banco.
- A primeira abertura apresenta **Configuração**. Blender (recomendado 4.3+, Eevee) e FFmpeg/FFprobe continuam separados para reduzir o tamanho e evitar redistribuir binários de terceiros. Use os links oficiais e, se necessário, informe as pastas que contêm os executáveis. Reinicie o Studio após alterar o PATH do Windows ou informe as pastas diretamente e salve. O diagnóstico consulta versões, encoders/filters do FFmpeg, CPU, RAM e lista de GPUs sem benchmark ou seleção automática de GPU.
- HeyGen/MCP/YouTube são opcionais. No Windows desktop, os segredos salvos são criptografados via DPAPI do usuário atual; nenhum segredo é devolvido pela API. Campo vazio preserva a credencial; marque Remover para apagar a configuração salva e o valor do processo atual. Variáveis herdadas do ambiente precisam ser removidas no próprio Windows se quiser removê-las de futuros processos. O token YouTube continua temporário. O worker MCP requer provisionamento separado; o Studio não implanta o serviço sozinho.
- Dados continuam em `%USERPROFILE%\.novela-ai`, preservando projetos existentes (ou o caminho explícito em NOVELA_DB). Log em `%USERPROFILE%\.novela-ai\logs\backend.log`; configurações locais em `desktop-settings.json` (credenciais DPAPI). Faça backup da pasta antes de atualizar; credenciais DPAPI não são portáteis entre usuários/máquinas.
- O assistente importa um ZIP de biblioteca sonora existente, inclusive o Starter Sound Pack, sem baixar/generar áudios automaticamente. Depois crie um episódio original, configure a voz e faça o primeiro render em rascunho. O vídeo completo com HeyGen real e o hardware Windows do usuário ainda precisa ser validado.
- [Releases do Windows Beta](https://github.com/EdTonatto/novela-ai-studio/releases): o workflow **Windows Beta installer** (GitHub Actions) usa runner Windows x64, testes Python, PyInstaller, smoke do backend autenticado, build Tauri/NSIS, instalação silenciosa em pasta temporária e smoke do backend instalado. Somente após sucesso publica uma pré-release com `Novela-AI-Studio-Windows-x64-Setup.exe` e `SHA256SUMS.txt`. Não há assinatura de código nem atualizador automático; o WebView2 bootstrapper exige Internet se o runtime não estiver instalado. GUI/fornecedores reais não são validados pelo smoke de instalação.
- Build de desenvolvimento local no Windows (requer Python 3.12, Node 22, Rust/MSVC e dependências de build do Tauri; usuários do instalador não precisam deles):
  ```powershell
  .\scripts\build-windows.ps1
  ```
  O resultado fica em `frontend/src-tauri/target/x86_64-pc-windows-msvc/release/bundle/nsis/`. Para gerar apenas ícones de desenvolvimento: `python scripts/build-backend.py --icons-only`.
- Smoke do código-fonte (sem PyInstaller e sem credenciais reais): `python scripts/smoke-backend.py --source`. Para a distribuição, consulte [Tauri resources](https://v2.tauri.app/develop/resources/), [PyInstaller](https://pyinstaller.org/en/stable/runtime-information.html) e [DPAPI](https://learn.microsoft.com/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).

### Deploy do MCP — conta Cloudflare do projeto
O D1 `novela-ai-db` fornecido pelo proprietário está vinculado em `mcp/wrangler.toml`. Endpoint esperado do Worker: `https://novela-ai-mcp.edtonatto.workers.dev` (Studio: URL base sem caminho; cliente MCP: `/mcp`).

O workflow manual **Deploy Novela MCP** aplica migrações, publica e verifica a fila autenticada. Configure os seguintes **repository secrets** no GitHub, sem expor valores: `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` (com permissões Workers Scripts Write e D1 Write na conta correta), `OAUTH_OWNER_SECRET` e `WORKER_TOKEN` (segredos diferentes e aleatórios, mínimo 32 caracteres, idealmente 64). Execute o workflow na main em Actions. Não reutilize tokens de outros projetos. Nenhum roteiro é criado pelo smoke de deploy. O Studio continua usando exclusivamente WORKER_TOKEN; nenhuma nova instalação do Studio é necessária. O MCP usa access tokens OAuth de 1 hora e refresh tokens rotativos de 30 dias. A troca da chave OAUTH_OWNER_SECRET invalida concessões antigas. O antigo MCP_TOKEN não é aceito na rota MCP.

#### Conectar ao ChatGPT
1. Crie o repository secret `OAUTH_OWNER_SECRET` no GitHub. Use uma chave aleatória privativa de 32+ caracteres e guarde-a fora do chat (preferencialmente 64 caracteres).
2. Execute **Deploy Novela MCP** na main. O workflow aplica a migração 0002 e publica a configuração. Confirme o sucesso.
3. Em ChatGPT Web, Configurações → Apps → configurações avançadas → modo desenvolvedor → criar app, nome Novela AI MCP, URL `https://novela-ai-mcp.edtonatto.workers.dev/mcp`, OAuth. Deixe identificador e segredo de cliente em branco se a interface permitir registro dinâmico.
4. Ao abrir a página de autorização do Worker, confirme o domínio e insira exclusivamente a OAUTH_OWNER_SECRET; clique Autorizar ChatGPT. O callback deve corresponder ao URI registrado (somente os caminhos ChatGPT de produção são aceitos).
5. Teste `get_story_schema` antes de enviar um roteiro. Para revogar todas as autorizações, renove OAUTH_OWNER_SECRET e execute o deploy novamente. Não compartilhe a chave de dono com outros serviços.

OAuth é limitado a um único proprietário e ao recurso /mcp; não é um sistema multiusuário. As credenciais OAuth são armazenadas como hashes no D1. A descoberta e os endpoints públicos não dão acesso aos roteiros sem autorização.


## Direção criativa pelo ChatGPT (MCP)

O contrato v1 aceita opcionalmente `creative` (projetos anteriores continuam legíveis).
Para um projeto novo, peça ao ChatGPT que consulte `get_story_schema`, crie o roteiro
(consulte também `get_story_memory` para evitar repetir trabalhos enviados pelo MCP) com os sete campos da Bíblia, oito verificações editoriais honestas, e a direção
de todos os personagens e cenas, e envie `submit_story`. Os IDs em
`creative.characters` e `creative.scenes` devem coincidir com os IDs do roteiro.
O motor utiliza os parâmetros de visual 3D, voz e categorias de áudio da biblioteca;
não invente nomes de modelos, vozes ou arquivos. O motor procedural tem limitações,
e as categorias que não possuem áudio local permanecem silenciosas.

- `creative.mode: "auto"`: parecer editorial completo da IA e sem bloqueios
  estruturais já permite iniciar a produção; seleciona vozes do catálogo público
  quando disponíveis e aceita a direção sonora local sem revisão intermediária.
- `creative.mode: "review"`: mesmas decisões criativas, mas o produtor aprova antes
  de avançar. As configurações técnicas permanecem editáveis.
- A autorização de créditos HeyGen continua obrigatória para cada estimativa.
  A importação MCP não inicia renderização, geração paga nem publicação.
- Para projetos já importados, abra História → Preencher/Revisar com ChatGPT,
  copie o pedido e envie na conversa com Novela MCP conectado. A ferramenta
  `submit_story` aceita `target: {project_id, revision}` para atualizar o mesmo
  projeto. A revisão é rejeitada se estiver desatualizada, e retries não duplicam
  a atualização. Sincronize a fila e confira o parecer. Se o MCP estiver
  indisponível, importe a revisão JSON completa pela mesma aba.
- O botão prepara o pedido para o ChatGPT externo; não chama um modelo pago na
  máquina local. Não exige uma nova chave de API OpenAI.
- A escolha de voz depende do catálogo real e de vozes ativas; se não encontrar
  opções compatíveis, a produção pausa para seleção manual. Não usa IDs fictícios.

## v0.13 — Motor Web cinematográfico local (principal)

- Na aba **Produção** ou **Visual 3D**, escolha **Web cinematográfico** (padrão na interface). O motor interpreta a direção por plano do MCP, com animação procedural, poses, expressões e sincronização labial aproximada, câmeras, iluminação, cenários, personagens originais estilizados, roupas e materiais com acabamento procedural. Não consome créditos de geração visual.
- Requer Edge, Chrome ou Chromium instalado e FFmpeg para MP4. O Studio abre um navegador isolado em segundo plano, sem usar o perfil pessoal; não depende de CDN, servidor externo ou Blender. É possível definir `NOVELA_BROWSER_PATH`. A WebGL possui alternativa Canvas 2D quando indisponível. A montagem continua usando o áudio e as legendas da timeline.
- **Blender econômico e cinematográfico** permanecem selecionáveis como alternativas, inclusive para exportar .blend, modelos importados e estilos humanos realistas. O modo híbrido com IA permanece disponível e requer Blender e autorização de consumo. Não há troca silenciosa de motor quando ocorrer erro.
- O motor Web é uma primeira integração: personagens e materiais ainda são procedurais, sem rig esquelético importado, IK de contato ou mapas fotorealistas. Não oferece realismo humano. A qualidade e o desempenho dependem do navegador/GPU; a validação em Chromium real no Windows deve ser feita antes de uma produção longa. Prévias em rascunho são recomendadas.
- O contrato JSON de direção continua compatível; a interface seleciona Web para novos trabalhos, enquanto clientes legados da API sem `render_mode` continuam usando o modo econômico.
