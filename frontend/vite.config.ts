import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Backend (Daphne/Django) for local development. Override with PARSENSE_API_URL.
const target = process.env.PARSENSE_API_URL ?? 'http://localhost:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target, changeOrigin: true },
      '/ws': { target, changeOrigin: true, ws: true },
    },
  },
  build: {
    target: 'es2022',
    sourcemap: false,
  },
});
