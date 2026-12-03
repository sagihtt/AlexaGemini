# Segurança e Controle de Custos (Chave API Paga)

Como esta integração utiliza uma chave API vinculada ao seu faturamento no Google Cloud, proteja a credencial e estabeleça limites claros antes de ligar na Echo Dot.

## 1. Limite de gastos e alertas no Google Cloud

1. Acesse o painel de **Faturamento (Billing)** do projeto no Google Cloud Console.
2. Crie um **Orçamento e Alerta** mensal baixo para uso doméstico (por exemplo, US$ 5 ou US$ 10) com notificações por e-mail em 50%, 80% e 100%.
3. Caso não precise de buscas na web em todas as perguntas, mantenha atenção ao contador mensal de **5.000 requisições gratuitas** de Google Search Grounding ou defina `GEMINI_ENABLE_GOOGLE_SEARCH=false`.

## 2. Restrição de escopo da chave de API

No Google Cloud Console (**APIs e Serviços > Credenciais**):
- Para `GEMINI_API_KEY`, marque **Restringir chave** e selecione apenas **Generative Language API**. Isso impede que a chave seja usada em outros serviços pagos do Google Cloud caso vaze.
- Se usar o pacote opcional com Google Cloud TTS (`GOOGLE_TTS_API_KEY`), crie uma chave separada (`AIza...`) restrita apenas à **Cloud Text-to-Speech API**.
- Não aplique restrição de IP se estiver usando **Alexa-Hosted**, pois os IPs de saída da AWS gerenciada pela Amazon mudam dinamicamente.

## 3. Armazenamento seguro das credenciais

- **Em deploy AWS Lambda (recomendado):** salve `GEMINI_API_KEY` exclusivamente em **Environment variables** da função Lambda (com criptografia KMS padrão da AWS) ou busque do AWS Secrets Manager. Nunca grave a chave em arquivos versionados.
- **Em testes locais:** use um arquivo `.env` na raiz do projeto (listado no `.gitignore`).
- **Em deploy Alexa-Hosted sem painel de variáveis:** use `lambda/local_secrets.py` (também listado no `.gitignore`) exclusivamente dentro do editor online da sua conta privada. Nunca publique esse arquivo em repositórios públicos ou prints.

## 4. Proteção contra vazamento em logs

O módulo `lambda/src/observability.py` aplica automaticamente a função `redact_secrets()` em mensagens, campos extras JSON e stack traces de exceção, substituindo chaves nos formatos `AIza...` e `AQ....` por `[REDACTED_API_KEY]`, além de mascarar tokens `Bearer`, JWTs da Alexa e assinaturas `X-Amz-*` do S3 como `[REDACTED_TOKEN]`. As chaves de API nunca são colocadas na query string da URL (`?key=...`), sendo enviadas apenas no header HTTP.

## 5. Visibilidade privada da skill

- Mantenha a skill **sempre em modo Development** na sua conta Amazon Developer.
- Não envie a skill para certificação nem publicação pública na loja da Alexa. Se fosse publicada sem controle de usuário ou OAuth próprio, terceiros poderiam invocar a skill e consumir a cota da sua chave paga.
