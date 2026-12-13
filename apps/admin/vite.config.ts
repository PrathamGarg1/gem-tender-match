import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// Served by the backend under /admin/. The backend proxies nothing; in `pnpm dev`, /v1 and
// /admin/config.json are proxied to a local API on port 8000.
export default defineConfig({
  base: '/admin/',
  plugins: [react()],
  build: {
    outDir: 'dist',
    sourcemap: false,
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
  },
  server: {
    proxy: {
      '/v1': 'http://127.0.0.1:8000',
      '/admin/config.json': 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
    restoreMocks: true,
  },
});
