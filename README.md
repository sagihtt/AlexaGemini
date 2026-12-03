# Assistente Gemini para Echo Dot (Alexa Skill Privada)

Skill privada da Alexa em Python para conectar uma Echo Dot (5ª geração) à API paga do Google Gemini em português do Brasil, com memória de conversa na sessão, busca atualizada no Google Search e contingência automática dentro do limite de 8 segundos da plataforma.

## Modelo recomendado para chave API paga

A configuração padrão deste projeto usa o **`gemini-4-hydrogen`** como modelo principal, com **`thinkingLevel` em `"low"`** e **Google Search Grounding** ativado, além de fallback automático para o **`gemini-3.1-flash-lite`** caso ocorra lentidão ou erro transitório.

| Papel | Modelo | Motivo |
| :--- | :--- | :--- |
| Principal | `gemini-4-hydrogen` (`thinkingLevel: low`) | Geração mais recente, mais rápida que o 3.8 Flash e com qualidade melhor em português (US$ 1,50 / 1M tokens de entrada e US$ 7,50 / 1M de saída). Forçar `low` evita o padrão `high` gastar tempo na Alexa. |
| Contingência | `gemini-3.1-flash-lite` | Baixíssima latência sem raciocínio estendido nem busca web, salvando a resposta antes que a Alexa derrube a requisição aos 8 segundos. |

Caso queira aproveitar a tarifa introdutória do **`gemini-3.8-flash`** (US$ 0,75 / US$ 3,75 por 1M de tokens até 31/12/2026), basta definir `GEMINI_MODEL=gemini-3.8-flash`. Modelos pesados da linha Pro ou raciocínio profundo costumam estourar o teto de 8 segundos da Alexa, e o antigo `gemini-2.5-flash` entra em roteamento automático para `gemini-3.5-flash-lite` a partir de 01/12/2026. Veja a comparação completa em [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md).

## Arquitetura resumida

```mermaid
flowchart LR
    Echo["Echo Dot 5a Geracao"] --> Alexa["Alexa Voice Service"]
    Alexa --> Lambda["lambda_function.py + handlers.py"]
    Lambda --> Service["AssistantService"]
    Service --> Parser["intent_parser.py"]
    Service --> Memory["ConversationManager"]
    Service --> Formatter["speech_formatter.py"]
    Service --> Client["GeminiClient"]
    Client -->|Principal| Primary["gemini-4-hydrogen + Google Search"]
    Client -->|Fallback| Lite["gemini-3.1-flash-lite"]
```

## Estrutura do repositório

```text
repo-alexa/
├── .env.example
├── .gitignore
├── CONVERSA_CONTEXTO.md
├── LICENSE
├── README.md
├── ask-resources.json
├── pyproject.toml
├── docs/
│   ├── ARCHITECTURE.md
│   ├── DEPLOYMENT.md
│   ├── GUIA_ECHO_DOT_5.md
│   ├── MODEL_SELECTION.md
│   ├── REQUIREMENTS.md
│   └── SECURITY.md
├── infrastructure/
│   └── cfn-deployer/
│       └── skill-stack.yaml
├── skill-package/
│   ├── skill.json
│   └── interactionModels/
│       └── custom/
│           └── pt-BR.json
├── lambda/
│   ├── lambda_function.py
│   ├── local_secrets.example.py
│   ├── requirements.txt
│   └── src/
│       ├── __init__.py
│       ├── assistant_service.py
│       ├── config.py
│       ├── conversation.py
│       ├── exceptions.py
│       ├── gemini_client.py
│       ├── google_tts.py
│       ├── handlers.py
│       ├── intent_parser.py
│       ├── memory_store.py
│       ├── models.py
│       ├── observability.py
│       ├── persona.py
│       ├── profile_resolver.py
│       ├── progressive_response.py
│       └── speech_formatter.py
├── scripts/
│   ├── build_alexa_zip.py
│   ├── simulate_local.py
│   └── validate_skill.py
└── tests/
    ├── __init__.py
    ├── test_adapters_and_scripts.py
    ├── test_assistant_service.py
    ├── test_config.py
    ├── test_conversation.py
    ├── test_gemini_client.py
    ├── test_google_tts.py
    ├── test_intent_parser.py
    ├── test_memory_store.py
    ├── test_observability.py
    ├── test_persona.py
    ├── test_profile_resolver.py
    ├── test_skill_package.py
    └── test_speech_formatter.py
```

## Como testar localmente e gerar pacotes de deploy

O código de `lambda/` é compatível com Python 3.8+ (runtime da Alexa-Hosted) e os testes locais rodam direto no Python padrão.

```powershell
# 1. Validar o pacote da Alexa e a sincronia com os intents Python
python scripts/validate_skill.py

# 2. Rodar a suíte de testes unitários
python -m unittest discover -s tests -v

# 3. Simular conversa no terminal sem gastar cota da API (com saudação personalizada)
python scripts/simulate_local.py --mock --name Thiago

# 4. Gerar os pacotes .zip prontos para Import Code no console Alexa-Hosted
python scripts/build_alexa_zip.py
```

Para testar no terminal usando sua chave real da API paga, copie `.env.example` para `.env`, preencha `GEMINI_API_KEY` e execute:

```powershell
python scripts/simulate_local.py

# Para também ouvir as respostas faladas no alto-falante do Windows (voz masculina pt-BR):
python scripts/simulate_local.py --speak
```

## Comandos de voz disponíveis na Echo Dot

- Abrir conversa: *"Alexa, abrir assistente gemini"* (ou rotina *"Alexa, chama o Gemini"* descrita em [docs/GUIA_ECHO_DOT_5.md](docs/GUIA_ECHO_DOT_5.md))
- Perguntar direto: *"Alexa, pergunte ao assistente gemini como funciona um motor elétrico"*
- Formas naturais dentro da sessão: conversa livre (`ConversaLivreIntent` com slot `FreeText`) ou perguntas iniciadas por *"como..."*, *"o que..."*, *"por que..."*, *"quem..."*, *"qual..."*, *"quais..."*, *"quanto..."*, *"quando..."*, *"onde..."*, *"traduza..."*, *"resuma..."*, *"explique..."*, *"pesquise..."*, *"me diz..."*
- Controles durante a sessão: *"repetir"*, *"nova conversa"* (ou *"limpar conversa"*), *"lembra que..."* (memória permanente por pessoa), *"o que você lembra sobre mim"*, *"ajuda"*, *"parar"*, *"era só isso"*, *"chama ela"*, *"chama sua irmã"* e *"tchau gêmea"*

## Documentação detalhada

| Documento | Conteúdo |
| :--- | :--- |
| [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md) | Comparativo de modelos pagos, preços, limites de `thinkingLevel` e Grounding. |
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | Requisitos funcionais (RF01–RF10) e não funcionais (RNF01–RNF10) com rastreabilidade. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Camadas desacopladas, fluxos de chamada e registros de decisão técnica. |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Passo a passo para publicar na sua conta via Alexa-Hosted ou AWS Lambda + ASK CLI. |
| [docs/GUIA_ECHO_DOT_5.md](docs/GUIA_ECHO_DOT_5.md) | Checklist inicial da Echo Dot 5 com som Bluetooth, ajustes, skills e rotinas passo a passo. |
| [docs/SECURITY.md](docs/SECURITY.md) | Cuidados com chave paga, teto de gastos no Google Cloud e proteção de logs. |
