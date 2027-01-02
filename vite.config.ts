import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { assertValidPreviewConfig, isVercelPreviewBuild } from './src/config/previewIsolation.ts'

const defaultResearchApi = 'https://researchgraph-ai-qdl5.onrender.com'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const previewInput = {
    VERCEL_ENV: process.env.VERCEL_ENV ?? env.VERCEL_ENV,
    VITE_VERCEL_ENV: process.env.VITE_VERCEL_ENV ?? env.VITE_VERCEL_ENV,
    VITE_API_BASE_URL: process.env.VITE_API_BASE_URL ?? env.VITE_API_BASE_URL,
    VITE_SUPABASE_URL: process.env.VITE_SUPABASE_URL ?? env.VITE_SUPABASE_URL,
    VITE_SUPABASE_ANON_KEY: process.env.VITE_SUPABASE_ANON_KEY ?? env.VITE_SUPABASE_ANON_KEY,
    VITE_PREVIEW_ALLOWED_API_ORIGINS:
      process.env.VITE_PREVIEW_ALLOWED_API_ORIGINS ?? env.VITE_PREVIEW_ALLOWED_API_ORIGINS,
    VITE_PREVIEW_ALLOWED_SUPABASE_URLS:
      process.env.VITE_PREVIEW_ALLOWED_SUPABASE_URLS ?? env.VITE_PREVIEW_ALLOWED_SUPABASE_URLS,
  }
  const isPreview = isVercelPreviewBuild(previewInput)
  assertValidPreviewConfig(previewInput)

  const researchApi = env.API_PROXY_TARGET || defaultResearchApi

  return {
    plugins: [react()],
    define: {
      'import.meta.env.VITE_IS_VERCEL_PREVIEW': JSON.stringify(isPreview ? '1' : '0'),
    },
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
