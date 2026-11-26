# The React app, built once and served by nginx (Full-Stack's web service).

FROM node:20-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Empty: the API is the same origin here, reached at /api through nginx
# (src/api/http.js). Never a key or a password: this ends up in the bundle.
ENV VITE_API_BASE=""
RUN npm run build

FROM nginx:1.27-alpine
COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
