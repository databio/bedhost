import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import topLevelAwait from 'vite-plugin-top-level-await';
import wasm from 'vite-plugin-wasm';

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [wasm(), topLevelAwait(), react()],
  build: {
    target: 'esnext', // Ensure ESNext target for WASM support
  },
  optimizeDeps: {
    // gtars loads its .wasm with new URL(..., import.meta.url). Pre-bundled into
    // node_modules/.vite/deps, that URL names a file that is not there, and the dev
    // server answers with index.html.
    exclude: ['@databio/gtars'],
  },
  worker: {
    format: 'es', // Use ES module format for workers (required for dynamic imports in workers)
    plugins: () => [wasm(), topLevelAwait()],
  },
  server: {
    fs: {
      allow: ['..'], // Allow serving files from one level up to the project root
    },
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET || 'https://api-dev.bedbase.org/v1',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
});
