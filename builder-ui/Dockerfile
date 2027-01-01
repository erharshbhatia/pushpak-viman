# syntax=docker/dockerfile:1.7
# The builder UI for the docker compose stack: the production build served by nginx, which
# also proxies the API the page calls (/v1/...) to engine-api, same origin. engine-api trusts
# this one proxy by address; see nginx.conf for the headers it must send.

FROM node:25-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY . .
RUN npm run build

FROM nginx:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=5s --timeout=3s --retries=20 \
  CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1
