# Cinematic Engine — direção pelo ChatGPT

O roteiro v1 continua compatível. O ChatGPT deve consultar `get_story_schema` e enviar a direção de cada cena em `creative.scenes[ID].cinematic`. Cada cena pode conter até 20 planos. `weight` divide os frames reais da cena proporcionalmente (a voz pode modificar a duração). Os IDs devem pertencer ao elenco. Posições são em metros relativos ao centro do cenário, +X à direita, +Y ao fundo; o olhar aponta para outro ator no plano. Inclua todos os atores nos planos dirigidos e repita a posição final como inicial do próximo plano para continuidade. A nota narrativa e os detalhes do ambiente são referências de direção; não são um gerador de geometria arbitrária.

Exemplo de bloco para uma cena com elenco kid/mom:

```json
{
  "emotional_intent": "Alívio e carinho",
  "setting_detail": "Praça ao entardecer, luz quente",
  "shots": [
    {
      "weight": 1, "camera": "over_shoulder", "focus": "kid",
      "motion": "push", "angle": 25,
      "actors": [
        {"character_id": "kid", "action": "run", "emotion": "happy", "x": -2, "y": 0, "end_x": -0.65, "end_y": 0, "look_at": "mom"},
        {"character_id": "mom", "action": "kneel", "emotion": "tender", "x": 0.65, "y": 0, "look_at": "kid"}
      ],
      "note": "A criança corre até a mãe."
    },
    {
      "weight": 1, "camera": "two_shot", "focus": "kid",
      "motion": "orbit", "angle": -20,
      "actors": [
        {"character_id": "kid", "action": "hug", "emotion": "tender", "x": -0.65, "y": 0, "look_at": "mom"},
        {"character_id": "mom", "action": "hug", "emotion": "tender", "x": 0.65, "y": 0, "look_at": "kid"}
      ],
      "ai_prompt": "The child and mother gently embrace, natural body motion, retain the original characters and background."
    }
  ]
}
```

### Produção

- Econômico: render procedural local, compatível com projetos anteriores.
- Cinematográfico: direção por plano, atuação individual, novos enquadramentos, iluminação e detalhes de cenário; Full HD recomendado, rascunho para testar. Rig procedural, não captura de movimento. Modelos importados sem rig continuam estáticos.
- Híbrido: render local de referência e substituição de planos curtos selecionados por image-to-video Kling O3 via fal. Apenas planos marcados com `ai_prompt`, com até cinco segundos e sem diálogos; demais planos locais. FFmpeg normaliza resolução e número de frames. Áudio do provedor desativado. A montagem existente mantém voz, som e legendas.
- Para o híbrido, crie uma chave no painel fal.ai e configure a variável de ambiente de usuário `FAL_KEY` no Windows (Configurações avançadas do sistema → Variáveis de Ambiente); reinicie o Studio. Não coloque a chave no JSON ou no MCP. Atualize o instalador para incluir fal-client. Consulte a tarifa atual no [modelo](https://fal.ai/models/fal-ai/kling-video/o3/standard/image-to-video/api).
- Autorize explicitamente o envio das imagens e o número máximo de chamadas pagas (até 8 por projeto). Não há chamadas de vídeo no modo local nem nas prévias. Planos já baixados são reutilizados por fingerprint e qualidade. Uma solicitação incerta não é reenviada automaticamente. Em caso de erro, consulte a conta fal e o log; não há garantia de cancelamento da cobrança após envio.
- O híbrido ainda depende do render local inteiro e não garante identidade perfeita, portanto revise os planos. Não há geração 3D realista autônoma, IK de contato ou assets cinematográficos completos nesta versão.

### Recriar um projeto anterior

Na História, solicite revisão criativa pelo ChatGPT conservando IDs e premissa; envie a direção completa pelo MCP com target e revisão. Confira os planos na aba Visual 3D, renderize uma prévia e inicie uma nova produção. Projetos antigos sem direção granular continuam importáveis.
