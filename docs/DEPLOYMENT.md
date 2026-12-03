# Guia de Deploy (Echo Dot 5ª Geração)

Você tem duas formas de colocar este código na sua conta Amazon. As duas funcionam na Echo Dot 5ª geração em modo privado (**Development**), sem publicar na loja da Alexa.

- **Opção A (Alexa-Hosted Python, hospedagem 100% gratuita):** mais rápida pelo navegador, sem precisar criar conta nem cadastrar cartão na AWS. Como o painel Alexa-Hosted não exibe variáveis de ambiente de Lambda na interface web, a chave vai no arquivo privado `lambda/local_secrets.py` (ignorado pelo Git).
- **Opção B (AWS Lambda + ASK CLI v2):** provisiona a infraestrutura via CloudFormation (`infrastructure/cfn-deployer/skill-stack.yaml`) já com `Timeout: 10`, retenção de logs de 14 dias e restrição por `SkillId`.

---

## Pré-requisito: Gerar a chave API paga no Google AI Studio

1. Acesse [aistudio.google.com](https://aistudio.google.com/) com sua conta Google.
2. Vincule uma conta de faturamento do Google Cloud ao projeto para ativar o **Paid Tier** (necessário para cotas maiores e Google Search Grounding via API).
3. Clique em **Get API key** > **Create API key**, copie a chave gerada e configure alertas de orçamento (veja [docs/SECURITY.md](SECURITY.md)).

---

## Opção A: Deploy manual no Alexa-Hosted (Python)

1. Acesse o [Alexa Developer Console](https://developer.amazon.com/alexa/console/ask) com a **mesma conta Amazon** logada na sua Echo Dot.
2. Clique em **Create Skill**:
   - **Name:** `Assistente Gemini`
   - **Primary locale:** `Portuguese (BR)`
   - **Type of experience:** `Other` > `Custom`
   - **Hosting:** `Alexa-hosted (Python)`
   - **Template:** `Start from Scratch`
3. Na aba **Build** > **Permissions**, ative **Skills Personalization** (`alexa::person_id:read`) e **Customer Given Name** (`alexa::profile:given_name:read`) para que o Gemini reconheça quem está falando via Voice ID e pronuncie o primeiro nome via `<alexa:name>` (ou use `ALEXA_USER_NAME` como reserva).
4. Na aba **Build** > **Interaction Model** > **JSON Editor**:
   - Cole o conteúdo completo de [`skill-package/interactionModels/custom/pt-BR.json`](../skill-package/interactionModels/custom/pt-BR.json).
   - Clique em **Save** e depois em **Build Skill**.
5. Na raiz local do projeto, preencha `.env` e gere os pacotes prontos com `python scripts/build_alexa_zip.py`. Na aba **Code** do console da Alexa, clique em **Import Code**, envie `dist/alexa-hosted-lambda.zip` (voz neural nativa da Alexa + efeitos sonoros da ASK Sound Library, ou `dist/alexa-hosted-lambda-google-tts.zip` para voz neural masculina do Google Cloud TTS em 48 kbps).
6. Clique em **Save** e depois em **Deploy**.
7. Vá até a aba **Test** e mude o seletor do topo de `Off` para **Development**.
8. No app **Amazon Alexa** do celular (**Mais > Skills e Jogos > Suas Skills > Dev > Assistente Gemini > Configurações > Gerenciar permissões**), autorize **Personalização de skills** e **Nome do cliente**.

---

## Opção B: Deploy com AWS Lambda + ASK CLI v2 (Recomendado)

### 1. Instalar pré-requisitos
- Node.js 20+ e ASK CLI (`npm install -g ask-cli`).
- AWS CLI configurada com perfil padrão (`aws configure`).

### 2. Autenticar e implantar a skill
Na raiz do repositório:

```powershell
# Vincular o ASK CLI à sua conta Amazon Developer
ask configure

# Validar o pacote antes de enviar
python scripts/validate_skill.py

# Criar e implantar a skill + função AWS Lambda (us-east-1)
ask deploy
```

### 3. Configurar `GEMINI_API_KEY` na pilha CloudFormation ou Lambda
O template [`infrastructure/cfn-deployer/skill-stack.yaml`](../infrastructure/cfn-deployer/skill-stack.yaml) já cria a função com **Timeout de 10 segundos**, retenção de 14 dias no CloudWatch Logs e verificação automática de `ALEXA_SKILL_ID`.

1. Para manter a chave persistente entre deploys do CloudFormation, atualize o parâmetro `GeminiApiKey` da stack criada pelo ASK CLI no console do **AWS CloudFormation** (região `us-east-1` > **Update** > **Use current template** > preencha `GeminiApiKey`), ou defina `GEMINI_API_KEY` nas variáveis de ambiente da Lambda caso não vá sobrescrever a stack.
2. Opcionalmente, para que o próprio Gemini também adapte o conteúdo das respostas ao perfil de voz de cada pessoa da casa (`personId`), preencha `ALEXA_PERSON_PROFILES` (por exemplo: `amzn1.ask.person.ID1=Thiago: prefere respostas técnicas;amzn1.ask.person.ID2=Maria: explicações diretas`) ou `PERSON_PROFILES` em `lambda/local_secrets.py`. O `personId` de cada voz aparece nos logs JSON ao falar com a Echo Dot.
3. No Alexa Developer Console, acesse a aba **Test** da skill e ative o modo **Development**. No app Alexa do celular, autorize **Personalização de skills** e **Nome do cliente** nas permissões da skill em **Suas Skills > Dev**.

---

## Testando na Echo Dot

Fale diretamente para a sua Echo Dot (ela precisa estar vinculada à mesma conta Amazon):

1. *"Alexa, abrir assistente gemini"* (ou *"Alexa, chama sua gêmea"* / *"Alexa, chama o gemini"* se criou a rotina do [GUIA_ECHO_DOT_5.md](GUIA_ECHO_DOT_5.md)).
2. Após ouvir o efeito sonoro de entrada e a saudação com seu nome (na voz neural nativa da Alexa brincando que é a irmã gêmea dela), pergunte naturalmente: *"Como funciona um motor elétrico?"* ou qualquer frase livre.
3. Faça uma pergunta de continuação para testar a memória: *"Quais são as principais partes dele?"*
4. Diga *"repetir"* para ouvir novamente ou *"nova conversa"* para zerar o histórico.
5. Diga *"chama ela"*, *"chama sua irmã"*, *"devolve pra ela"*, *"tchau gêmea"* ou *"parar"* para encerrar.

---

## Solução de Problemas

| Sintoma na Echo Dot | Causa provável | Como resolver |
| :--- | :--- | :--- |
| Alexa diz *"A chave da API do Gemini ainda não foi configurada"* | `GEMINI_API_KEY` ausente ou ainda com o texto de exemplo. | Configure a variável de ambiente na Lambda ou `lambda/local_secrets.py` e faça deploy novamente. |
| Alexa diz *"Houve um problema com a resposta da skill"* antes de responder | Timeout da AWS Lambda ainda está em 3 segundos. | Aumente o Timeout da Lambda para `10 seconds` na AWS ou reduza `GEMINI_TOTAL_BUDGET_SEC`. |
| Alexa responde *"A chave da API foi recusada"* | Chave revogada, faturamento desativado ou restrição de API incorreta. | Verifique no Google AI Studio se a chave tem acesso à **Generative Language API**. |
| Erro HTTP 400 nos logs do CloudWatch ao mudar modelo | `GEMINI_THINKING_LEVEL=minimal` usado em modelo `3.8-flash` ou `4-*`. | Troque `GEMINI_THINKING_LEVEL` para `low` (ou vazio para desativar). |
| Alexa entende o comando como busca nativa dela mesma | Você não abriu a skill antes ou usou outra palavra de invocação. | Comece com *"Alexa, abrir assistente gemini"* ou confira `invocationName` em `pt-BR.json`. |
