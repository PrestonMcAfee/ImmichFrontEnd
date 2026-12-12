#!/bin/sh
# Runs before nginx starts (official nginx image, /docker-entrypoint.d/).
# 1. Makes sure the allow-list exists so nginx can start before the first build.
# 2. Reloads nginx whenever the builder writes a new allow-list.
MAP=/data/allowed.map
if [ ! -f "$MAP" ]; then
    echo "# written by the builder" > /tmp/allowed.map
    MAP=/tmp/allowed.map
    sed -i "s#include /data/allowed.map;#include /tmp/allowed.map;#" /etc/nginx/conf.d/default.conf
    echo "40-watch-allowed-map: no /data/allowed.map yet; nginx will switch to it after the first build"
fi
(
    old=$(stat -c %Y /data/allowed.map 2>/dev/null)
    while sleep 30; do
        new=$(stat -c %Y /data/allowed.map 2>/dev/null)
        if [ -n "$new" ] && [ "$new" != "$old" ]; then
            old=$new
            sed -i "s#include /tmp/allowed.map;#include /data/allowed.map;#" /etc/nginx/conf.d/default.conf
            nginx -s reload && echo "40-watch-allowed-map: reloaded nginx with the new allow-list"
        fi
    done
) &
