FROM node:24-alpine
WORKDIR /app
COPY package.json package-lock.json ./
COPY apps/review/package.json apps/review/package.json
RUN npm ci --ignore-scripts
COPY . .
ENV API_PROXY_TARGET=http://api:8000
CMD ["npm", "run", "dev", "--workspace", "apps/review", "--", "--host", "0.0.0.0"]
