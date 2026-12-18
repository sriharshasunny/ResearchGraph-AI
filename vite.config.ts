import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

const defaultResearchApi = 'https://researchgraph-ai-qdl5.onrender.com'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const researchApi = env.API_PROXY_TARGET || defaultResearchApi

  return {
    plugins: [react()],
    server: {
      proxy: {
        '/backend': {
          target: researchApi,
          changeOrigin: true,
          rewrite: path => path.replace(/^\/backend/, ''),
        },
      },
    },
  }
})
