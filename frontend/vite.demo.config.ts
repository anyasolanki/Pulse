import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/postcss';
export default defineConfig({
  root: fileURLToPath(new URL('./demo', import.meta.url)),
  publicDir: fileURLToPath(new URL('./demo/public', import.meta.url)),
  resolve: {alias: {'@': fileURLToPath(new URL('.', import.meta.url))}},
  define: {__PULSE_DEMO__: 'true'},
  plugins: [react()],
  css: {postcss: {plugins: [tailwindcss()]}},
  build: {outDir: '../dist-demo', emptyOutDir: true},
});
