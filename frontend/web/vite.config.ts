/// <reference types="vitest/config" />
import { fileURLToPath, URL } from 'node:url';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { configDefaults } from 'vitest/config';
import { defineConfig } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

// The built page's checks read dist/index.html, so they run apart from `npm test` (which needs no build), as
// `npm run test:dist` in the "dist" mode.
const DIST_TESTS = ['scripts/build-output.test.mjs'];

export default defineConfig(({ mode }) => ({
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
    include: mode === 'dist' ? DIST_TESTS : ['src/**/*.test.{ts,tsx}', 'scripts/**/*.test.{ts,mjs}'],
    exclude: mode === 'dist' ? configDefaults.exclude : [...configDefaults.exclude, ...DIST_TESTS],
    testTimeout: 60_000,
    coverage: { provider: 'v8', include: ['src/**/*.{ts,tsx}', 'scripts/**/*.mjs'], exclude: ['src/**/*.test.*', 'src/test/**'] },
  },
}));
