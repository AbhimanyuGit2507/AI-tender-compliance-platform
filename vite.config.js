import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // Vitest 3 runs on its own Vite 7 (esbuild), where plugin-react 6 does not set the JSX runtime.
  ...(process.env.VITEST ? { esbuild: { jsx: 'automatic' } } : {}),
  test: {
    environment: 'node',
    environmentMatchGlobs: [['src/**/*.test.jsx', 'jsdom']],
    setupFiles: ['src/test/setup.js'],
  },
  server: {
    port: 5173,
    watch: {
      ignored: ['**/backend/**', '**/logs/**', '**/.git/**'],
    },
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
      '/storage': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
