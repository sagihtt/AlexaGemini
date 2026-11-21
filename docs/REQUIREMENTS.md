# Requisitos do Sistema

Este documento lista os requisitos funcionais e não funcionais planejados para operar uma skill privada de Alexa integrada à API paga do Google Gemini em uma Echo Dot de 5ª geração.

## Requisitos Funcionais

| ID | Requisito | Critério de Aceitação | Implementação |
| :--- | :--- | :--- | :--- |
| **RF01** | Invocação da skill e sessão contínua | Dizer *"Alexa, abrir assistente gemini"* abre a skill com saudação curta e mantém o microfone aberto aguardando perguntas até o usuário pedir para parar. | `skill-package/interactionModels/custom/pt-BR.json`, `lambda/src/handlers.py`, `lambda/src/assistant_service.py` |
| **RF02** | Captura de perguntas abertas em português | A skill aceita perguntas naturais iniciadas por prefixos comuns (*como, o que, por que, quem, qual, quais, quanto, quando, onde, traduz, resume, me diz*) via `AMAZON.SearchQuery` e reconstrói a pergunta completa sem duplicar o prefixo. | `skill-package/interactionModels/custom/pt-BR.json`, `lambda/src/intent_parser.py` |
| **RF03** | Consulta à API REST do Gemini | As perguntas reconstruídas são enviadas ao endpoint `generateContent` usando cabeçalho `x-goog-api-key`, instrução de sistema em pt-BR e parâmetros configuráveis de geração. | `lambda/src/gemini_client.py`, `lambda/src/config.py` |
| **RF04** | Busca em tempo real (Google Search Grounding) | Quando habilitado em `GEMINI_ENABLE_GOOGLE_SEARCH=true`, o payload inclui a ferramenta `{"google_search": {}}` para responder fatos recentes com base na web. | `lambda/src/gemini_client.py` |
| **RF05** | Memória conversacional na sessão | Perguntas e respostas bem-sucedidas ficam armazenadas nos atributos de sessão da Alexa para permitir perguntas de acompanhamento no mesmo diálogo; falhas não poluem o histórico. | `lambda/src/conversation.py`, `lambda/src/assistant_service.py` |
| **RF06** | Comandos de controle da conversa | O usuário pode pedir *"repetir"* (`AMAZON.RepeatIntent`), *"nova conversa"* / *"limpar conversa"* (`LimparContextoIntent`), *"ajuda"* (`AMAZON.HelpIntent`) ou *"parar"* (`AMAZON.StopIntent`). | `lambda/src/handlers.py`, `lambda/src/assistant_service.py` |
| **RF07** | Limpeza de texto para fala (TTS/SSML) | A resposta falada remove markdown, links, blocos de código e emojis, corta preferencialmente em fim de frase até `ALEXA_MAX_SPEECH_CHARS` e aplica escape XML para `<`, `>` e `&`. | `lambda/src/speech_formatter.py` |
| **RF08** | Cartão visual com fontes no app Alexa | Cada resposta gera um `SimpleCard` no aplicativo Alexa contendo o texto limpo sem corte severo e até 3 links únicos de fontes retornadas pelo Grounding. | `lambda/src/speech_formatter.py`, `lambda/src/handlers.py` |
| **RF09** | Resposta progressiva opcional | Quando `ALEXA_ENABLE_PROGRESSIVE_RESPONSE=true`, o handler tenta enviar uma fala intermediária via Directive Service antes de aguardar o Gemini, ignorando falhas de forma silenciosa. | `lambda/src/progressive_response.py`, `lambda/src/handlers.py` |
| **RF10** | Simulador local e validador de pacote | O repositório fornece script para validar a integridade do modelo de voz contra o código Python e um simulador interativo de terminal (modo `--mock` offline ou modo ao vivo). | `scripts/validate_skill.py`, `scripts/simulate_local.py` |

## Requisitos Não Funcionais

| ID | Requisito | Critério de Aceitação | Implementação |
| :--- | :--- | :--- | :--- |
| **RNF01** | Respeito ao teto de latência de 8s da Alexa | A soma entre chamada principal e contingência obedece `GEMINI_TOTAL_BUDGET_SEC <= 7.5` (padrão `6.8s`), garantindo margem antes do corte de 8 segundos da plataforma Alexa. | `lambda/src/config.py`, `lambda/src/gemini_client.py` |
| **RNF02** | Resiliência com fallback automático | Erros transitórios no modelo principal (`429`, `5xx`, `404`, timeout ou falha de rede) disparam tentativa automática no `GEMINI_FALLBACK_MODEL` sem `thinkingConfig` nem ferramentas se restar ao menos `1.8s` de orçamento. | `lambda/src/gemini_client.py`, `lambda/src/exceptions.py` |
| **RNF03** | Proteção de credenciais e mascaramento de logs | A chave da API viaja apenas no header HTTP `x-goog-api-key`, nunca é gravada no Git (`.gitignore`) e qualquer padrão `AIza...` em mensagens de log ou exceções é substituído por `[REDACTED_API_KEY]`. | `lambda/src/observability.py`, `.gitignore`, `docs/SECURITY.md` |
| **RNF04** | Previsibilidade de custos na API paga | `maxOutputTokens` tem teto explícito (`512`), `thinkingLevel` usa `"low"` no modelo Flash e cada turno bem-sucedido registra `prompt_tokens` e `output_tokens` para acompanhamento de gastos. | `lambda/src/config.py`, `lambda/src/gemini_client.py` |
| **RNF05** | Controle de tamanho da sessão Alexa | O histórico sofre poda por quantidade de turnos (`ALEXA_MAX_HISTORY_TURNS`) e por tamanho serializado em UTF-8 (`ALEXA_MAX_SESSION_BYTES`, padrão 12 KB), mantendo sempre margem folgada frente ao teto de 24 KB da Alexa. | `lambda/src/conversation.py` |
| **RNF06** | Observabilidade estruturada | Todos os logs saem em JSON de linha única com timestamp UTC, nível, latência em milissegundos, modelo usado e uso de fallback, prontos para busca no AWS CloudWatch Logs. | `lambda/src/observability.py`, `lambda/src/gemini_client.py` |
| **RNF07** | Cold start reduzido e zero SDK pesado | A integração com o Gemini usa apenas `urllib.request` e `json` da biblioteca padrão Python, deixando `ask-sdk-core` como única dependência em `lambda/requirements.txt`. | `lambda/requirements.txt`, `lambda/src/gemini_client.py` |
| **RNF08** | Arquitetura desacoplada e testável | Nenhuma regra de domínio ou transporte HTTP depende de `ask_sdk_*`; toda a suíte de testes unitários roda offline usando apenas Python padrão e dublês de transporte/relógio. | `lambda/src/`, `tests/` |
| **RNF09** | Portabilidade de hospedagem | O layout segue o padrão oficial `skill-package/` + `lambda/` compatível tanto com deploy em AWS Lambda via ASK CLI quanto com cópia direta para Alexa-Hosted Python (com fallback para `local_secrets.py`). | `ask-resources.json`, `lambda/src/config.py`, `docs/DEPLOYMENT.md` |
| **RNF10** | Escopo privado e degradação graciosa | A skill permanece em estágio privado `Development` vinculada à conta Amazon do proprietário e nunca derruba a sessão por falta de configuração: avisa por voz caso a chave não tenha sido definida. | `lambda/lambda_function.py`, `skill-package/skill.json` |
