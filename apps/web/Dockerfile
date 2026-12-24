# Web app image (T-002): build the React app, then serve the static files with nginx.
# nginx also forwards /api and /health to the API container, so the browser talks
# to one origin, the same as Vite's dev proxy (vite.config.ts).

# ---- build stage: Node only exists here, not in the final image
FROM node:22-alpine AS build
WORKDIR /app

# Dependencies first, so this layer is cached until package*.json changes.
COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

# ---- runtime stage: unprivileged nginx (runs as a non-root user, listens on 8080)
FROM nginxinc/nginx-unprivileged:1.29-alpine
# The image's entrypoint renders /etc/nginx/templates/*.template into conf.d at start,
# substituting environment variables (T-409): API_UPSTREAM says where the API is.
ENV API_UPSTREAM=http://api:8000
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
# Security headers, included by the app's locations (T-412).
COPY security-headers.conf /etc/nginx/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
  CMD wget -q --spider http://127.0.0.1:8080/ || exit 1
