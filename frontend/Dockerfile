# Frontend image: build the Next.js standalone bundle, then ship only the
# runtime server. NEXT_PUBLIC_* values are inlined at build time, so the public
# URLs are build args rather than runtime environment.

FROM node:20-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci

FROM node:20-alpine AS builder
WORKDIR /app

# The UI is served from the edge gateway, so the API, GraphQL, and WebSocket
# endpoints are same-origin and no CORS preflight is involved. Both default to
# empty, which makes the client resolve relative paths against whatever origin the
# page was loaded from; hard-coding a port here would break the moment the edge
# stopped listening in plaintext on it.
ARG NEXT_PUBLIC_API_URL=
ARG NEXT_PUBLIC_GRAPHQL_URL=
# Session replay is also inlined at build time. Left empty, the client never initialises
# PostHog, so an image built without a project key ships the console with analytics off.
ARG NEXT_PUBLIC_POSTHOG_KEY=
ARG NEXT_PUBLIC_POSTHOG_HOST=https://us.i.posthog.com
# Where the browser posts a failed render. Empty disables reporting entirely, so an image
# built without a collector behaves exactly as it did before.
ARG NEXT_PUBLIC_ERROR_REPORT_URL=
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL \
    NEXT_PUBLIC_GRAPHQL_URL=$NEXT_PUBLIC_GRAPHQL_URL \
    NEXT_PUBLIC_POSTHOG_KEY=$NEXT_PUBLIC_POSTHOG_KEY \
    NEXT_PUBLIC_POSTHOG_HOST=$NEXT_PUBLIC_POSTHOG_HOST \
    NEXT_PUBLIC_ERROR_REPORT_URL=$NEXT_PUBLIC_ERROR_REPORT_URL \
    NEXT_TELEMETRY_DISABLED=1

COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:20-alpine AS runner
WORKDIR /app

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0

RUN addgroup -g 10001 -S nodejs && adduser -u 10001 -S nextjs -G nodejs

COPY --from=builder --chown=nextjs:nodejs /app/.next/standalone ./
COPY --from=builder --chown=nextjs:nodejs /app/.next/static ./.next/static
# `output: "standalone"` traces only the server bundle, so public/ has to be copied
# explicitly. Without it the web app manifest, the service worker and the install
# icons 404 in the container even though they exist in the repository.
COPY --from=builder --chown=nextjs:nodejs /app/public ./public

USER nextjs
EXPOSE 3000

HEALTHCHECK --interval=10s --timeout=5s --retries=10 \
	CMD wget --spider --quiet http://127.0.0.1:3000/ || exit 1

CMD ["node", "server.js"]
