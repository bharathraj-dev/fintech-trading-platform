# Pinned, not floating: nginx.conf uses `resolve` in the upstream blocks, which needs
# 1.27.3 or newer, and a silent downgrade of the 1.27 tag would make the edge refuse
# to start.
FROM nginx:1.27.5-alpine

COPY nginx.conf /etc/nginx/nginx.conf

RUN mkdir -p \
    /var/cache/nginx/client_temp \
    /var/cache/nginx/proxy_temp \
    /var/cache/nginx/fastcgi_temp \
    /var/cache/nginx/uwsgi_temp \
    /var/cache/nginx/scgi_temp \
    && chown -R nginx:nginx /var/cache/nginx

USER nginx