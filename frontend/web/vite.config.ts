/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

export default defineConfig({
  plugins: [react(), tailwindcss(), viteSingleFile()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    dedupe: ['three', 'react', 'react-dom'],
  },
  server: {
    proxy: { '/api': 'http://127.0.0.1:8000', '/ask': 'http://127.0.0.1:8000', '/health': 'http://127.0.0.1:8000' },
  },
  build: { target: 'es2022', reportCompressedSize: false, chunkSizeWarningLimit: 8000 },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'scripts/**/*.test.{ts,mjs}'],
    testTimeout: 60_000,
    coverage: { provider: 'v8', include: ['src/**/*.{ts,tsx}', 'scripts/**/*.mjs'], exclude: ['src/**/*.test.*', 'src/test/**'] },
  },
});
