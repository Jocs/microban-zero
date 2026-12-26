import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The Python service checks that Host and Origin match, including the development port.
const backend = { target: 'http://127.0.0.1:7819', changeOrigin: false }

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    cors: false,
    proxy: { '/api': backend, '/mesh': backend, '/session': backend },
  },
  build: { target: 'es2022', license: { fileName: 'licenses.txt' } },
})
