import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    // Colab exposes this temporary Vite server through a Cloudflare Quick Tunnel.
    // This prototype is already internet-accessible through that tunnel, so allow its host.
    allowedHosts: ['.trycloudflare.com'],
  },
  preview: { host: '0.0.0.0', port: 4173, allowedHosts: ['.trycloudflare.com'] },
});
