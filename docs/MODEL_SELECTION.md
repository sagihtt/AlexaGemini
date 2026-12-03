# Escolha do Modelo Gemini para Echo Dot (Chave API Paga)

Uma Echo Dot funciona por voz e tem uma restrição técnica dura: a Alexa exige que o backend responda em até **8 segundos**. Se o modelo pensar por tempo demais, a Alexa encerra a conexão antes da resposta sair no alto-falante.

## Resumo da recomendação

1. **Modelo principal:** `gemini-4-hydrogen` com `thinkingLevel: "low"` e Google Search Grounding ativado.
2. **Modelo de fallback automático:** `gemini-3.1-flash-lite` (sem `thinkingConfig` e sem busca web, usado só se o principal falhar ou passar do tempo esperado).
3. **Alternativa econômica temporária:** `gemini-3.8-flash` com `thinkingLevel: "low"`, que tem tarifa introdutória mais barata até 31/12/2026 antes de igualar o preço do 4 Hydrogen em 01/01/2027.

## Comparativo dos modelos disponíveis

| Modelo | Posicionamento | Preço pago (por 1M tokens) | Adequação para Echo Dot |
| :--- | :--- | :--- | :--- |
| **`gemini-4-hydrogen`** (Padrão) | Flash da geração 4 | **$1,50** entrada / **$7,50** saída | Mais rápido e capaz que o 3.8 Flash; com `thinkingLevel: "low"` responde dentro do limite da Alexa. |
| **`gemini-3.1-flash-lite`** (Fallback) | Alta velocidade e baixo custo | ~**$0,10–$0,30** entrada / **$0,40–$2,50** saída | Rede de segurança para responder em menos de 1,5s quando há instabilidade ou atraso. |
| **`gemini-3.8-flash`** (Alternativa) | Flash da geração 3.8 | **$0,75** entrada / **$3,75** saída até 31/12/2026 (depois $1,50 / $7,50) | Opção mais barata até o fim de 2026 mantendo `thinkingLevel: "low"`. |
| **Modelos Pro / Neon / Carbon / Argon** | Raciocínio longo e código complexo | **$2,00–$4,00+** entrada / **$10,00–$20,00+** saída | Não recomendados para Alexa: latência alta e raciocínio profundo estouram o limite de 8s com frequência. |
| **`gemini-2.5-flash`** (Legado) | Descontinuado | Roteamento automático para `gemini-3.5-flash-lite` em **01/12/2026** | Evitar em projetos novos para não sofrer quebras silenciosas de comportamento na virada. |

## Detalhes críticos de configuração

### 1. Force `thinkingLevel: "low"` e nunca envie `"minimal"`
O `gemini-4-hydrogen` vem de fábrica com `thinkingLevel` em `"high"` (aceitando `"low"`, `"medium"`, `"high"` e `"xhigh"`). Deixar em `"high"` na Echo Dot faz o modelo gastar tempo e tokens pensando além do necessário para perguntas simples, aproximando a chamada do teto de 8 segundos da Alexa.

Ao mesmo tempo, nem o `gemini-4-hydrogen` nem o `gemini-3.8-flash` aceitam `"minimal"`: enviar esse valor retorna erro HTTP 400 na API. Este repositório bloqueia essa combinação no `AppConfig` antes mesmo da requisição e trava o padrão em `"low"`.

### 2. Reserve espaço em `maxOutputTokens`
Nos modelos Gemini com raciocínio interno, o parâmetro `maxOutputTokens` limita a **soma** dos tokens de pensamento e dos tokens da resposta final. Em testes reais no `gemini-4-hydrogen` com Google Search Grounding ativado, uma resposta falada curta (~100 tokens) pode consumir ~440 tokens de pensamento (totalizando ~550 tokens). Por isso, o padrão configurado aqui é **`1024`** (evitando cortes por `MAX_TOKENS`, já que você só paga pelos tokens efetivamente gerados até o `STOP`), enquanto o tamanho falado continua controlado pelo `system_prompt` e pelo `ALEXA_MAX_SPEECH_CHARS=650`.

### 3. Google Search Grounding na conta paga
No plano pago da API, você pode ativar `"tools": [{"google_search": {}}]`:
- A conta paga inclui uma cota mensal gratuita compartilhada de **5.000 requisições de busca por mês**.
- Acima disso, o excedente custa cerca de **$14,00 por 1.000 buscas executadas** pelo modelo.
- Para uso doméstico na Echo Dot (por exemplo, 50 perguntas por dia = ~1.500 por mês), o custo de buscas fica dentro da faixa gratuita na maior parte dos casos, e o gasto total de tokens no `gemini-4-hydrogen` com `thinkingLevel: "low"` e respostas curtas continua na casa de poucos dólares por mês.

Se quiser respostas ainda mais rápidas e gastar zero com buscas web, basta alterar `GEMINI_ENABLE_GOOGLE_SEARCH=false`.
