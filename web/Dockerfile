FROM node:24-alpine AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Next bakes these into the build.
ARG SCANNER_API_URL=http://api:8010
ARG NEXT_PUBLIC_WS_URL=
ARG NEXT_PUBLIC_CRYPTO_DASHBOARD_URL=http://127.0.0.1:8000
ENV SCANNER_API_URL=$SCANNER_API_URL NEXT_PUBLIC_WS_URL=$NEXT_PUBLIC_WS_URL \
    NEXT_PUBLIC_CRYPTO_DASHBOARD_URL=$NEXT_PUBLIC_CRYPTO_DASHBOARD_URL NEXT_TELEMETRY_DISABLED=1
RUN npm run build

FROM node:24-alpine
WORKDIR /web
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000 NEXT_TELEMETRY_DISABLED=1
COPY --from=build /web/.next/standalone ./
COPY --from=build /web/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
