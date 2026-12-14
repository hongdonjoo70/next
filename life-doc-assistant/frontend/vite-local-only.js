// =====================================================================
// Vite 서버를 '이 컴퓨터에서만' 쓰도록 막는 보안 플러그인
// =====================================================================
// 이 앱은 로그인 없이 쓰기 때문에, 다른 컴퓨터가 접속하면 모든 서류가 보입니다.
// 그래서 개발 서버(npm run dev)와 미리보기 서버(npm run preview) 모두에 아래 제한을 겁니다.
//
//  1. 주소 고정: 항상 127.0.0.1:5173 에서만 실행 (--host, --port 옵션으로도 못 바꿈)
//  2. 소켓 검사: 실제 연결 주소가 이 컴퓨터가 아니면 연결을 끊음
//     (X-Forwarded-For 같은 헤더는 꾸밀 수 있으므로 보지 않음)
//  3. Host 검사: Host 헤더가 정확히 localhost:5173 / 127.0.0.1:5173 일 때만 허용
//  4. 전달 헤더 정리: 브라우저(클라이언트)가 보낸 X-Forwarded-* 등은 지우고,
//     Vite 프록시가 검증된 실제 연결 정보로 새로 적어 백엔드에 보냄
//  5. 웹소켓 검사: 화면 자동 새로고침(HMR) 웹소켓도 Host와 Origin을 확인
// =====================================================================

// 실행 주소와 포트 (백엔드도 이 화면 주소에서 온 요청만 받으므로 바꾸면 안 됨)
export const HOST = '127.0.0.1'
export const PORT = 5173

// 허용하는 Host 헤더 값 (포트까지 정확히 일치해야 함)
export const ALLOWED_HOSTS = new Set([`localhost:${PORT}`, `127.0.0.1:${PORT}`])

// 허용하는 화면 주소(Origin) — 프로토콜, 호스트, 포트까지 정확히 일치해야 함
export const ALLOWED_ORIGINS = new Set([`http://localhost:${PORT}`, `http://127.0.0.1:${PORT}`])

// '127.0.0.1', '::1', '::ffff:127.0.0.1'처럼 이 컴퓨터 자신을 뜻하는 주소인지 확인
export function isLoopback(address) {
  const a = String(address || '').toLowerCase()
  const v4 = a.startsWith('::ffff:') ? a.slice(7) : a
  return a === '::1' || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(v4)
}

// Host 헤더가 허용 목록에 있는지 확인 (대소문자 무시, 앞뒤 공백 무시)
export function isAllowedHost(host) {
  return typeof host === 'string' && ALLOWED_HOSTS.has(host.trim().toLowerCase())
}

// Origin 값이 허용된 화면 주소인지 확인 ('null'이나 형식이 깨진 값은 거절)
export function isAllowedOrigin(origin) {
  if (typeof origin !== 'string') return false
  let url
  try {
    url = new URL(origin.trim())
  } catch {
    return false
  }
  // 'http://localhost:5173@evil.com' 같은 속임수 주소 거절
  if (url.username || url.password) return false
  return ALLOWED_ORIGINS.has(url.origin)
}

// 클라이언트가 임의로 보낸 '프록시 전달 헤더'를 모두 지웁니다.
// (지우지 않으면 Vite 프록시가 그 뒤에 실제 주소를 덧붙이기만 해서, 꾸민 값이 백엔드까지 전달됨)
export function stripForwardedHeaders(headers) {
  for (const name of Object.keys(headers)) {
    const n = name.toLowerCase()
    if (n.startsWith('x-forwarded-') || n === 'forwarded' || n === 'x-real-ip') {
      delete headers[name]
    }
  }
}

// 일반 HTTP 요청 검사: 문제가 있으면 거절 사유(문자열), 없으면 null
export function checkHttpRequest(req) {
  if (!isLoopback(req.socket?.remoteAddress)) return '이 화면은 이 컴퓨터(localhost)에서만 열 수 있습니다'
  if (!isAllowedHost(req.headers?.host)) return '허용되지 않은 주소(Host)로 접속했습니다'
  return null
}

// 웹소켓 연결 요청 검사: HTTP 검사 + Origin이 반드시 우리 화면 주소여야 함
export function checkUpgradeRequest(req) {
  const reason = checkHttpRequest(req)
  if (reason) return reason
  if (!isAllowedOrigin(req.headers?.origin)) return '허용되지 않은 출처(Origin)의 웹소켓 연결입니다'
  return null
}

// 위 검사들을 서버에 설치합니다. (개발 서버와 미리보기 서버 공통)
export function installGuards(server) {
  const httpServer = server.httpServer

  if (httpServer) {
    // (1) 연결 단계: 다른 컴퓨터에서 온 연결은 바로 끊음
    httpServer.on('connection', (socket) => {
      if (!isLoopback(socket.remoteAddress)) socket.destroy()
    })

    // (2) 웹소켓 단계: Vite의 웹소켓 처리보다 '먼저' 실행되도록 맨 앞에 끼워 넣음
    //     검사에 실패하면 403을 보내고 연결을 끊어서, 뒤의 Vite 처리가 연결을 받지 못하게 함
    httpServer.prependListener('upgrade', (req, socket) => {
      const reason = checkUpgradeRequest(req)
      if (reason) {
        socket.write('HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
        socket.destroy()
      }
    })
  }

  // (3) 요청 단계: Vite 내부 처리와 /api 프록시보다 먼저 실행됨
  server.middlewares.use((req, res, next) => {
    const reason = checkHttpRequest(req)
    if (reason) {
      res.statusCode = 403
      res.setHeader('Content-Type', 'text/plain; charset=utf-8')
      res.end(reason)
      return
    }
    // 꾸며진 전달 헤더 제거 → 프록시(xfwd)가 실제 연결 정보로 새로 채움
    stripForwardedHeaders(req.headers)
    next()
  })
}

// 실행 옵션(--host, --port, --strictPort)을 무시하고 주소를 강제로 고정합니다.
function forceLocalAddress(options = {}) {
  return { ...options, host: HOST, port: PORT, strictPort: true }
}

// [Vite 플러그인]
export function localOnly() {
  return {
    name: 'local-only',
    // 'post': 다른 플러그인과 명령줄 옵션이 모두 적용된 '뒤에' 마지막으로 주소를 고정
    enforce: 'post',
    config(config) {
      config.server = forceLocalAddress(config.server)
      config.preview = forceLocalAddress(config.preview)
    },
    // 최종 설정을 한 번 더 확인해서, 다른 값이면 실행 자체를 멈춤
    configResolved(resolved) {
      for (const [name, opts] of [['server', resolved.server], ['preview', resolved.preview]]) {
        if (opts.host !== HOST || opts.port !== PORT || opts.strictPort !== true) {
          throw new Error(`[local-only] ${name} 주소는 ${HOST}:${PORT}(strictPort)로만 실행할 수 있습니다`)
        }
      }
    },
    configureServer: installGuards,
    configurePreviewServer: installGuards,
  }
}
