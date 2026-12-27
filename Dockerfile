# DiscordiaBot : image de l'application (bot + tableau de bord). Construire depuis la racine du dépôt :
#   docker build -t discordiabot .
FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data INSTANCE_FILE=/data/instance.json DISCORDIABOT_DDRAGON_DIR=/data/ddragon WEB_HOST=0.0.0.0 WEB_PORT=8790

# ffmpeg + libopus : uniquement pour le module musique/vocal
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libopus0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --create-home --uid 10001 discordia \
    && mkdir /data && chown discordia /data

WORKDIR /app/platform
COPY platform/requirements.txt ./
RUN pip install -r requirements.txt
COPY platform/ ./
COPY LICENSE THIRD_PARTY_NOTICES.md CHANGELOG.md CHANGELOG.en.md /app/

USER discordia
VOLUME /data
EXPOSE 8790

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os,sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:'+os.environ.get('WEB_PORT','8790')+'/health', timeout=4).status==200 else 1)"

CMD ["python", "-m", "discordiabot.main"]
