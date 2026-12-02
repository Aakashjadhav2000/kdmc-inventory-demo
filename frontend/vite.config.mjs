import { defineConfig } from 'vite';

const proxy = {
  '/api': {
    target: process.env.KDMC_API_TARGET || 'http://127.0.0.1:8000',
    changeOrigin: false,
  },
};

export default defineConfig({
  server: { proxy },
  preview: { proxy },
});
