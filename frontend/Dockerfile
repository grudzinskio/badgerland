# Production web server: builds the map app and serves it with Caddy, which also
# proxies the API to the gateway on the same address and gets the HTTPS certificate.
# Used by docker-compose.prod.yml; in development use `npm run dev` instead.

FROM node:22-slim AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Empty: the app calls the API on its own origin (see src/session.ts).
ENV VITE_API_URL=
RUN npm run build

FROM caddy:2.10-alpine
COPY Caddyfile /etc/caddy/Caddyfile
COPY --from=build /app/dist /srv
