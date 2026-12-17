# syntax=docker/dockerfile:1.7
# Frontend image: Next.js standalone server. Build from the repository root:
#   docker build -f apps/web/Dockerfile -t ssquare-copilot-web .
FROM node:22-slim AS build
WORKDIR /repo
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web/package.json apps/web/package.json
COPY packages/contracts/package.json packages/contracts/package.json
# Optional: behind a TLS-intercepting proxy, pass its CA with `--secret id=extra_ca,src=<file>`.
RUN --mount=type=secret,id=extra_ca,required=false,target=/run/secrets/extra_ca \
    if [ -s /run/secrets/extra_ca ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm install -g pnpm@10.28.0 && pnpm install --frozen-lockfile --filter @ssquare/web...
COPY packages/contracts packages/contracts
COPY apps/web apps/web
ENV NEXT_TELEMETRY_DISABLED=1
RUN pnpm --filter @ssquare/web build

FROM node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
RUN useradd --create-home --uid 10001 web
COPY --from=build --chown=web:web /repo/apps/web/.next/standalone ./
COPY --from=build --chown=web:web /repo/apps/web/.next/static ./apps/web/.next/static
COPY --from=build --chown=web:web /repo/apps/web/public ./apps/web/public
USER web
EXPOSE 3000
# API_INTERNAL_URL is read at request time by the same-origin proxy route (/api/v1/*).
CMD ["node", "apps/web/server.js"]
