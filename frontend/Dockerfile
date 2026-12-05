# A tela é compilada fora do servidor (deploy/deploy.sh roda `flutter build web` na máquina de quem publica):
# compilar dentro do CT de 4 GB, com o NodeBeat rodando junto, esgotou a memória e derrubou tudo (05/12/2026).
FROM nginx:1.27-alpine
COPY build/web /usr/share/nginx/html
