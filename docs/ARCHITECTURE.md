# Arquitetura do Sistema

O projeto adota uma separação em camadas inspirada em Arquitetura Hexagonal dentro de `lambda/src/`. O núcleo da aplicação não importa o SDK da Alexa, permitindo testar quase toda a lógica localmente sem dependências externas e mantendo a função Lambda leve para reduzir cold starts.

## Visão de Componentes

```mermaid
flowchart TB
    subgraph Alexa["Plataforma Amazon"]
        Echo["Echo Dot 5a Geracao"]
        AVS["Alexa Service + Session Store"]
    end

    subgraph AdapterIn["Adaptadores de Entrada (ASK SDK)"]
        Entry["lambda_function.py"]
        Handlers["handlers.py"]
        Profile["profile_resolver.py"]
        Prog["progressive_response.py"]
    end

    subgraph Core["Nucleo de Aplicacao (Python Puro)"]
        Service["AssistantService"]
        Persona["persona.py"]
        Parser["intent_parser.py"]
        Conv["ConversationManager"]
        Speech["speech_formatter.py"]
        Config["AppConfig"]
    end

    subgraph AdapterOut["Clientes Externos (HTTPS Keep-Alive)"]
        Client["GeminiClient"]
        TTS["GoogleTtsSynthesizer (opcional)"]
        Transport["PooledHttpTransport / UrllibHttpTransport"]
    end

    Echo <--> AVS
    AVS <--> Entry
    Entry --> Handlers
    Handlers --> Profile
    Handlers --> Prog
    Handlers --> Service
    Service --> Persona
    Service --> Parser
    Service --> Conv
    Service --> Speech
    Service --> Client
    Service -.-> TTS
    Config --> Service
    Config --> Client
    Client --> Transport
    TTS --> Transport
    Transport -->|"REST HTTPS"| GeminiAPI["Google Gemini API v1beta"]
```

## Fluxo de Execução e Contingência

```mermaid
sequenceDiagram
    actor User as Usuario na Echo Dot
    participant Alexa as Alexa Service
    participant Handler as AskGeminiIntentHandler
    participant Service as AssistantService
    participant Client as GeminiClient
    participant Primary as gemini-4-hydrogen
    participant Fallback as gemini-3.1-flash-lite

    User->>Alexa: "Como funciona um motor eletrico?"
    Alexa->>Handler: IntentRequest(ComoIntent, pergunta="funciona um motor eletrico")
    Handler->>Service: handle_query("ComoIntent", slot, session)
    Service->>Client: generate_reply("Como funciona um motor eletrico", history)
    Client->>Primary: POST generateContent (timeout <= 5.4s, thinking=low, google_search)

    alt Sucesso no modelo principal
        Primary-->>Client: HTTP 200 (texto + groundingChunks + usageMetadata)
    else Erro transitorio (429/5xx/timeout) com orçamento >= 1.5s
        Primary-->>Client: Erro recuperável
        Client->>Fallback: POST generateContent (sem thinkingConfig, sem tools)
        Fallback-->>Client: HTTP 200 (texto rápido)
    end

    Client-->>Service: GeminiResponse
    Service->>Service: Salva turno na sessão, limpa markdown e gera card
    Service-->>Handler: SkillReply
    Handler-->>Alexa: Response (speak + ask + SimpleCard)
    Alexa-->>User: Resposta falada na Echo Dot
```

## Decisões Arquiteturais (ADRs)

### ADR-01: Transporte HTTP leve com Keep-Alive (`urllib3<2` + fallback `urllib.request`)
- **Contexto:** Skills Alexa-Hosted Python rodam em AWS Lambda `python:3.8` compilado com `OpenSSL 1.0.2k-fips` (incompatível com `urllib3>=2`) e têm limite de tamanho/tempo de build.
- **Decisão:** Implementar o cliente REST diretamente com `PooledHttpTransport` (`urllib3<2` com reaproveitamento de conexão TLS) e fallback `UrllibHttpTransport` da stdlib atrás do protocolo `HttpTransport`.
- **Consequência:** `requirements.txt` mantém apenas `ask-sdk-core>=1.19.0` e `urllib3<2`, economizando ~200 ms de handshake TLS entre turnos quentes sem instalar SDKs pesados.

### ADR-02: Orçamento rígido de tempo (`7.4s`) + Fallback simplificado
- **Contexto:** A plataforma Alexa encerra a skill com erro se não receber resposta em 8 segundos.
- **Decisão:** `GeminiClient` calcula um deadline único de `7.4s` (configurável até `7.5s`), limita a primeira tentativa a `5.4s` para acomodar buscas reais com Google Search Grounding e, caso ocorra falha recuperável ou timeout com pelo menos `1.5s` livres, aciona `gemini-3.1-flash-lite` sem busca nem raciocínio.
- **Consequência:** Evita quedas abruptas por timeout na caixinha de som mesmo em momentos de oscilação da API.

### ADR-03: Poda dupla de histórico (turnos e bytes)
- **Contexto:** A Alexa limita os atributos de sessão trafegados entre turnos (teto oficial de 24 KB para a resposta inteira da skill).
- **Decisão:** `ConversationManager` limita a janela a 6 turnos e verifica o tamanho UTF-8 serializado antes de devolver a resposta, removendo pares antigos ou encurtando textos se passar de `12000` bytes.
- **Consequência:** A skill nunca falha por estouro de payload de sessão após várias perguntas longas seguidas.

### ADR-04: Degradação segura na inicialização
- **Contexto:** Esquecer de cadastrar `GEMINI_API_KEY` antes do primeiro deploy é o erro mais comum de quem configura pela primeira vez.
- **Decisão:** Em `lambda_function.py`, uma `ConfigError` na inicialização ativa `_MisconfiguredSkillHandler`, que avisa o usuário por voz na Echo Dot em vez de lançar exceção não tratada.
- **Consequência:** Diagnóstico imediato sem precisar abrir logs logo na primeira tentativa.
