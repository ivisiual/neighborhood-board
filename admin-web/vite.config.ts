import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin } from 'vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

const proxy = {
  '/api': {
    target: process.env.ADMIN_API_TARGET || 'http://127.0.0.1:8080',
    changeOrigin: false,
  },
}

function redirectRoot(): Plugin {
  const handler = (req: IncomingMessage, res: ServerResponse, next: (error?: unknown) => void) => {
    const url = req.url ?? ''
    if (url === '/' || url.startsWith('/?')) {
      res.statusCode = 302
      res.setHeader('Location', '/admin/')
      res.end()
      return
    }
    if (url === '/favicon.ico') {
      res.statusCode = 302
      res.setHeader('Location', '/admin/favicon.svg')
      res.end()
      return
    }
    next()
  }
  return {
    name: 'redirect-root',
    configureServer(server) {
      server.middlewares.use(handler)
    },
    configurePreviewServer(server) {
      server.middlewares.use(handler)
    },
  }
}

export default defineConfig({
  base: '/admin/',
  plugins: [vue(), redirectRoot()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy,
  },
  preview: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy,
  },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
