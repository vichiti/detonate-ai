import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// The API server (Docker, port 8001) is reached through /api on the same origin,
// so a phone on the same Wi-Fi only needs this one address. No CORS needed.
const API = process.env.API_URL || 'http://localhost:8001'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: API, changeOrigin: true, rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['tests/jsdom-setup.js'],
  },
})
