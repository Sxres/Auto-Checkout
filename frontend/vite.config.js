import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig, loadEnv } from 'vite'

// Optional dev pass-through: with PROXY_* set in .env, the browser only talks to this server, so the
// page works from any address (Tailscale, LAN) without being in the APIs' CORS list.
const ROUTES = {
  '/recognize-api': 'PROXY_API_URL',
  '/capture-api': 'PROXY_CAPTURE_API_URL',
  '/gcs-upload': 'PROXY_UPLOAD_URL',
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxy = {}
  for (const [prefix, key] of Object.entries(ROUTES)) {
    if (env[key]) proxy[prefix] = { target: env[key], changeOrigin: true, rewrite: (path) => path.slice(prefix.length) }
  }
  return {
    plugins: [svelte()],
    server: { proxy, allowedHosts: ['.ts.net'], fs: { allow: ['..'] } },
  }
})
