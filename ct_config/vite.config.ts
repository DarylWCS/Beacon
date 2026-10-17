import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Vitest 2.x bundles its own Vite, so its `test` key is not on this Vite's UserConfig
// type (same workaround as ct_ui/vite.config.ts); Vitest reads it at runtime.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  // @ts-expect-error Vitest augments Vite's UserConfig with `test` at runtime.
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
  },
  server: {
    port: 5178,
    strictPort: true,
    proxy: {
      '/api': 'http://localhost:8001',
      '/batch': {
        target: 'http://localhost:8002',
        rewrite: (path) => path.replace(/^\/batch/, ''),
      },
    }
  }
})
