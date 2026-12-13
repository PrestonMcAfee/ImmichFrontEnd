FROM nginx:1.27-alpine
COPY default.conf.template immich_proxy.inc.template /etc/nginx/templates/
COPY 40-watch-allowed-map.sh /docker-entrypoint.d/
RUN chmod +x /docker-entrypoint.d/40-watch-allowed-map.sh \
 && rm -f /etc/nginx/conf.d/default.conf \
 && mkdir -p /var/cache/nginx/immich
COPY site/ /usr/share/nginx/html/
ENV DNS_RESOLVER=127.0.0.11 CACHE_SIZE=10g SMART_URL=http://builder:8000
