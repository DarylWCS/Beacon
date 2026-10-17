import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Vitest 2.x bundles its own copy of Vite, so importing defineConfig from
// 'vitest/config' clashes with the project's Vite plugin types, and the
// 'vitest/config' triple-slash reference doesn't surface `test` on Vite's
// UserConfig. Keep Vite's defineConfig and suppress the single known error on
// the test block — Vitest reads it correctly at runtime.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    strictPort: true,
    proxy: { '/api': 'http://localhost:8001' },
  },
  // @ts-expect-error Vitest augments Vite's UserConfig with `test` at runtime.
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    // Allow ?raw CSS imports to pass through as raw text (vitest stubs CSS by
    // default; including this pattern tells the CSS-disable plugin to leave
    // these imports alone so Vite's native ?raw handling returns the source).
    css: { include: [/\.css\?raw$/] },
  },
})
