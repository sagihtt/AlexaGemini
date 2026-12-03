"""Modelo de segredos locais para deploy via Alexa-Hosted Python.

Copie este arquivo para `lambda/local_secrets.py` apenas se o seu ambiente
não oferecer configuração de variáveis de ambiente na nuvem.
Nunca envie `local_secrets.py` para o Git.
"""

GEMINI_API_KEY = "COLE_SUA_CHAVE_AQUI"

# Opcional: ativa voz neural masculina do Google Cloud TTS com cache no S3 da Alexa-Hosted
GOOGLE_TTS_ENABLED = False
GOOGLE_TTS_VOICE = "pt-BR-Neural2-B"
GOOGLE_TTS_API_KEY = ""

# Opcional: associe cada personId do Alexa Voice ID ao nome/estilo de quem fala na casa
# para que o próprio Gemini também adapte o conteúdo da resposta por pessoa.
# Você pode consultar o personId registrado nos logs JSON ao falar com a skill.
PERSON_PROFILES = {
    # "amzn1.ask.person.EXEMPLO1": "Thiago: prefere respostas diretas e técnicas",
    # "amzn1.ask.person.EXEMPLO2": "Maria: prefere explicações simples do dia a dia",
}
