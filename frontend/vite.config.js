import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
      '@demo': fileURLToPath(new URL('../data/demo', import.meta.url)),   // 演示数据统一放在 data/demo
    },
  },
  build: {
    outDir: '../backend/app/static',   // 由 FastAPI 托管；该目录不提交 git
    emptyOutDir: true,
  },
  server: {
    // 开发服务器默认只允许读取 frontend/ 内的文件，这里额外放行 data/demo
    fs: { allow: ['.', '../data/demo'] },
    // 开发时把 WebSocket 和 /api 转发给本机后端，前端代码不需要区分开发和线上
    proxy: { '/ws': { target: 'ws://127.0.0.1:8000', ws: true }, '/api': 'http://127.0.0.1:8000' },
  },
})
