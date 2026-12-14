import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
// 이 컴퓨터에서만 쓰도록 막는 보안 플러그인 (자세한 설명은 vite-local-only.js 참고)
import { HOST, PORT, localOnly } from './vite-local-only.js'

// 백엔드로 보내는 /api 요청 설정
const apiProxy = {
  '/api': {
    // 백엔드도 127.0.0.1에서만 실행되므로 주소를 정확히 지정
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
    // 실제 연결 정보를 X-Forwarded-* 헤더로 새로 적어 보냄
    // (클라이언트가 보낸 같은 이름의 헤더는 local-only 플러그인이 먼저 지움)
    xfwd: true,
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss(), localOnly()],
  server: {
    host: HOST,
    port: PORT,
    // 5173이 이미 쓰이고 있으면 다른 포트로 바꾸지 않고 실행을 멈춤
    strictPort: true,
    proxy: apiProxy,
  },
  // npm run preview도 같은 주소·포트·제한으로 실행
  preview: {
    host: HOST,
    port: PORT,
    strictPort: true,
    proxy: apiProxy,
  },
})
