import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// Port 5173 is not a preference. It is the port the `web` service occupies on
// Full-Stack (v6.1 change list A9) and the origin the API's CORS middleware
// allows (backend app/main.py). It is pinned rather than left to Vite.
//
// The API's address comes from VITE_API_BASE (src/api/http.js):
// http://localhost:8000 while developing, empty (the same origin) on
// Full-Stack. There is no dev proxy: the API allows this origin directly.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
  },
  build: { outDir: 'dist', sourcemap: true },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.js', 'src/**/*.test.jsx'],
    setupFiles: ['src/test/setup.js'],
    restoreMocks: true,
  },
})
