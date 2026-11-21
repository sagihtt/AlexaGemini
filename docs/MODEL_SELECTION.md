# Escolha do Modelo Gemini para Echo Dot (Chave API Paga)

Uma Echo Dot funciona por voz e tem uma restrição técnica dura: a Alexa exige que o backend responda em até **8 segundos**. Se o modelo pensar por tempo demais, a Alexa encerra a conexão antes da resposta sair no alto-falante.

## Resumo da recomendação

1. **Modelo principal:** `gemini-3.8-flash` com `thinkingLevel: "low"` e Google Search Grounding ativado.
2. **Modelo de fallback automático:** `gemini-3.1-flash-lite` (sem `thinkingConfig` e sem busca web, usado só se o principal falhar ou passar do tempo esperado).
3. **Alternativa mais recente (opcional):** `gemini-4-hydrogen` com `thinkingLevel: "low"`, caso você prefira priorizar a geração mais nova e aceite pagar o dobro por token em relação à tarifa introdutória do 3.8 Flash.

## Comparativo dos modelos disponíveis

| Modelo | Posicionamento | Preço pago (por 1M tokens) | Adequação para Echo Dot |
| :--- | :--- | :--- | :--- |
| **`gemini-3.8-flash`** (Padrão) | Flash principal atual | **$0,75** entrada / **$3,75** saída até 31/12/2026 (depois $1,50 / $7,50) | Melhor equilíbrio entre qualidade de resposta em português, velocidade e preço. |
| **`gemini-3.1-flash-lite`** (Fallback) | Alta velocidade e baixo custo | ~**$0,10–$0,30** entrada / **$0,40–$2,50** saída | Excelente como rede de segurança para responder em menos de 1,5s quando há instabilidade. |
| **`gemini-4-hydrogen`** (Alternativa) | Flash da geração 4 | **$1,50** entrada / **$7,50** saída | Boa opção se quiser testar a geração 4 mantendo `thinkingLevel: "low"`. |
| **Modelos Pro / Neon / Carbon / Argon** | Raciocínio longo e código complexo | **$2,00–$4,00+** entrada / **$10,00–$20,00+** saída | Não recomendados para Alexa: latência alta e raciocínio profundo estouram o limite de 8s com frequência. |
| **`gemini-2.5-flash`** (Legado) | Descontinuado | Roteamento automático para `gemini-3.5-flash-lite` em **01/12/2026** | Evitar em projetos novos para não sofrer quebras silenciosas de comportamento na virada. |

## Detalhes críticos de configuração

### 1. Nunca use `thinkingLevel: "minimal"` no `gemini-3.8-flash`
Na documentação da API Gemini, o `gemini-3.8-flash` aceita apenas `"low"`, `"medium"` e `"high"` (o padrão de fábrica é `"medium"`). Enviar `"minimal"` gera erro HTTP 400 na API. Este repositório valida esse limite no `AppConfig` antes mesmo da chamada HTTP.

Para perguntas faladas em voz alta, `"low"` é o ponto ideal: reduz o tempo de raciocínio interno para caber com folga no orçamento de 5,5s e mantém respostas coerentes.

### 2. Reserve espaço em `maxOutputTokens`
Nos modelos Gemini com raciocínio interno, o parâmetro `maxOutputTokens` limita a **soma** dos tokens de pensamento e dos tokens da resposta final. Se você definir um limite muito baixo (como 150 ou 200), o modelo pode gastar tudo pensando e devolver texto cortado ou vazio. Por isso, o padrão configurado aqui é **`512`**, enquanto o tamanho falado continua controlado pelo `system_prompt` e pelo `ALEXA_MAX_SPEECH_CHARS=650`.

### 3. Google Search Grounding na conta paga
No plano pago da API, você pode ativar `"tools": [{"google_search": {}}]`:
- A conta paga inclui uma cota mensal gratuita compartilhada de **5.000 requisições de busca por mês**.
- Acima disso, o excedente custa cerca de **$14,00 por 1.000 buscas executadas** pelo modelo.
- Para uso doméstico na Echo Dot (por exemplo, 50 perguntas por dia = ~1.500 por mês), o custo de buscas fica dentro da faixa gratuita na maior parte dos casos, e o gasto total de tokens no `gemini-3.8-flash` tende a ficar abaixo de alguns dólares por mês.

Se quiser respostas ainda mais rápidas e gastar zero com buscas web, basta alterar `GEMINI_ENABLE_GOOGLE_SEARCH=false`.
