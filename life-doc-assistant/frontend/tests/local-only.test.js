// Vite 로컬 전용 보안 플러그인 테스트 (Node 내장 테스트 러너 사용, 추가 설치 없음)
// 실행: frontend 폴더에서  node --test tests/
//
// - 앞부분: 함수 단위 검사 (가짜 요청 객체 사용)
// - 뒷부분: 실제 Vite 서버를 이 테스트 안에서만 127.0.0.1:5173에 잠깐 띄워 확인
//   (백엔드 대신 가짜 서버를 임시 포트에 띄우며, 실제 백엔드·DB·외부 네트워크는 사용하지 않음)
import { test, describe, before, after } from 'node:test'
import assert from 'node:assert/strict'
import http from 'node:http'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createServer, resolveConfig } from 'vite'
import {
  ALLOWED_HOSTS, HOST, PORT, checkHttpRequest, checkUpgradeRequest, isAllowedHost,
  isAllowedOrigin, isLoopback, localOnly, stripForwardedHeaders,
} from '../vite-local-only.js'

const FRONTEND_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CONFIG_FILE = path.join(FRONTEND_DIR, 'vite.config.js')

// 가짜 요청 객체 만들기
const fakeReq = (remoteAddress, headers) => ({ socket: { remoteAddress }, headers })

describe('주소 판별 함수', () => {
  test('이 컴퓨터 주소만 loopback으로 인정', () => {
    for (const a of ['127.0.0.1', '127.5.6.7', '::1', '::ffff:127.0.0.1']) assert.equal(isLoopback(a), true, a)
    for (const a of ['192.168.0.10', '10.0.0.1', '::ffff:192.168.0.10', '0.0.0.0', '', undefined, 'localhost'])
      assert.equal(isLoopback(a), false, String(a))
  })

  test('Host 헤더는 localhost:5173 / 127.0.0.1:5173 만 허용 (포트 포함 정확히 일치)', () => {
    assert.deepEqual([...ALLOWED_HOSTS].sort(), ['127.0.0.1:5173', 'localhost:5173'])
    for (const h of ['localhost:5173', '127.0.0.1:5173', 'LOCALHOST:5173']) assert.equal(isAllowedHost(h), true, h)
    for (const h of ['localhost', '127.0.0.1', 'localhost:5174', 'evil.com:5173', '[::1]:5173',
      '192.168.0.10:5173', 'localhost:5173.evil.com', '', undefined])
      assert.equal(isAllowedHost(h), false, String(h))
  })

  test('Origin은 프로토콜·호스트·포트까지 정확히 일치해야 허용', () => {
    for (const o of ['http://localhost:5173', 'http://127.0.0.1:5173', 'http://localhost:5173/'])
      assert.equal(isAllowedOrigin(o), true, o)
    for (const o of ['https://localhost:5173', 'http://localhost:5174', 'http://localhost', 'null',
      'http://evil.com', 'http://localhost:5173@evil.com', 'http://user@localhost:5173', 'ws://localhost:5173',
      '', undefined])
      assert.equal(isAllowedOrigin(o), false, String(o))
  })

  test('클라이언트가 보낸 X-Forwarded-* / Forwarded / X-Real-IP 헤더를 모두 지움', () => {
    const headers = {
      host: 'localhost:5173', 'x-forwarded-for': '8.8.8.8', 'x-forwarded-host': 'evil.com',
      'x-forwarded-proto': 'https', 'x-forwarded-port': '443', forwarded: 'for=8.8.8.8', 'x-real-ip': '8.8.8.8',
      accept: 'text/html',
    }
    stripForwardedHeaders(headers)
    assert.deepEqual(headers, { host: 'localhost:5173', accept: 'text/html' })
  })

  test('HTTP 요청 검사: 외부 소켓·잘못된 Host 거절, 정상 요청 허용', () => {
    assert.ok(checkHttpRequest(fakeReq('192.168.0.10', { host: 'localhost:5173' })))
    // 헤더로 '나는 로컬'이라고 꾸며도 소켓 주소가 외부면 거절
    assert.ok(checkHttpRequest(fakeReq('192.168.0.10', { host: 'localhost:5173', 'x-forwarded-for': '127.0.0.1' })))
    assert.ok(checkHttpRequest(fakeReq('127.0.0.1', { host: 'evil.com:5173' })))
    assert.ok(checkHttpRequest(fakeReq('127.0.0.1', {})))
    assert.equal(checkHttpRequest(fakeReq('127.0.0.1', { host: 'localhost:5173' })), null)
  })

  test('웹소켓 검사: Origin이 없거나 다르면 거절', () => {
    const ok = { host: 'localhost:5173', origin: 'http://localhost:5173' }
    assert.equal(checkUpgradeRequest(fakeReq('127.0.0.1', ok)), null)
    assert.ok(checkUpgradeRequest(fakeReq('127.0.0.1', { host: 'localhost:5173' })))
    assert.ok(checkUpgradeRequest(fakeReq('127.0.0.1', { ...ok, origin: 'http://evil.com' })))
    assert.ok(checkUpgradeRequest(fakeReq('127.0.0.1', { ...ok, origin: 'null' })))
    assert.ok(checkUpgradeRequest(fakeReq('127.0.0.1', { ...ok, host: 'evil.com:5173' })))
    assert.ok(checkUpgradeRequest(fakeReq('10.0.0.5', ok)))
  })
})

describe('--host / --port 옵션으로 우회 불가', () => {
  // 명령줄 옵션은 Vite 내부에서 inline 설정으로 전달되므로, 같은 방식으로 넣어 확인
  const cliLike = { server: { host: '0.0.0.0', port: 3000, strictPort: false },
    preview: { host: true, port: 4000, strictPort: false }, logLevel: 'silent' }

  test('npm run dev -- --host 0.0.0.0 --port 3000 이어도 127.0.0.1:5173 고정', async () => {
    const c = await resolveConfig({ ...cliLike, configFile: CONFIG_FILE, root: FRONTEND_DIR }, 'serve')
    assert.equal(c.server.host, HOST)
    assert.equal(c.server.port, PORT)
    assert.equal(c.server.strictPort, true)
  })

  test('npm run preview -- --host 이어도 127.0.0.1:5173 고정', async () => {
    const c = await resolveConfig({ ...cliLike, configFile: CONFIG_FILE, root: FRONTEND_DIR },
      'serve', 'production', 'production', true)
    assert.equal(c.preview.host, HOST)
    assert.equal(c.preview.port, PORT)
    assert.equal(c.preview.strictPort, true)
  })

  test('다른 플러그인이 나중에 주소를 바꾸려 해도 실행을 멈춤', async () => {
    // 일부러 configResolved 직전에 값을 바꾸는 플러그인을 만들어 확인
    const sneaky = { name: 'sneaky', enforce: 'post', configResolved(c) { c.server.host = '0.0.0.0' } }
    const guard = localOnly()
    const resolved = { server: { host: '0.0.0.0', port: PORT, strictPort: true },
      preview: { host: HOST, port: PORT, strictPort: true } }
    sneaky.configResolved(resolved)
    assert.throws(() => guard.configResolved(resolved), /127\.0\.0\.1:5173/)
  })
})

// ---------- 실제 Vite 서버로 확인 ----------

// 가짜 백엔드: 받은 요청 헤더를 그대로 돌려줌
function startEchoBackend() {
  const hits = []
  const srv = http.createServer((req, res) => {
    hits.push(req.headers)
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify(req.headers))
  })
  return new Promise((resolve) => srv.listen(0, '127.0.0.1', () => resolve({ srv, hits, port: srv.address().port })))
}

// Host 헤더를 직접 지정해서 HTTP 요청 보내기
function request(pathname, headers, connectHost = '127.0.0.1') {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: connectHost, port: PORT, path: pathname, headers }, (res) => {
      let body = ''
      res.setEncoding('utf8')
      res.on('data', (d) => (body += d))
      res.on('end', () => resolve({ status: res.statusCode, body }))
    })
    req.on('error', reject)
    req.end()
  })
}

// 웹소켓 연결 요청을 직접 보내고 응답 첫 줄(상태)만 읽기
function upgrade(pathname, headers) {
  return new Promise((resolve) => {
    const sock = net.connect(PORT, '127.0.0.1', () => {
      const lines = [`GET ${pathname} HTTP/1.1`, 'Upgrade: websocket', 'Connection: Upgrade',
        'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==', 'Sec-WebSocket-Version: 13', 'Sec-WebSocket-Protocol: vite-hmr',
        ...Object.entries(headers).map(([k, v]) => `${k}: ${v}`)]
      sock.write(lines.join('\r\n') + '\r\n\r\n')
    })
    let data = ''
    const done = () => { sock.destroy(); resolve(data.split('\r\n')[0]) }
    sock.on('data', (d) => { data += d; if (data.includes('\r\n')) done() })
    sock.on('close', done)
    sock.on('error', done)
    setTimeout(done, 3000)
  })
}

describe('실제 Vite 서버 (테스트 안에서만 잠깐 실행)', () => {
  let vite, backend

  before(async () => {
    backend = await startEchoBackend()
    vite = await createServer({
      configFile: false,
      root: FRONTEND_DIR,
      logLevel: 'silent',
      // 우회 시도: 모든 네트워크(0.0.0.0)에 열려고 해도 플러그인이 127.0.0.1로 고정해야 함
      server: {
        host: '0.0.0.0',
        proxy: { '/api': { target: `http://127.0.0.1:${backend.port}`, changeOrigin: true, xfwd: true } },
      },
      plugins: [localOnly()],
    })
    await vite.listen()
  })

  after(async () => {
    await vite?.close()
    await new Promise((r) => backend?.srv.close(r))
  })

  test('127.0.0.1에만 바인딩됨 (0.0.0.0 요청 무시)', () => {
    assert.equal(vite.httpServer.address().address, '127.0.0.1')
    assert.equal(vite.httpServer.address().port, PORT)
  })

  test('이 컴퓨터의 외부 IP(LAN 주소)로는 접속 자체가 안 됨', async (t) => {
    const lan = Object.values(os.networkInterfaces()).flat()
      .find((i) => i && i.family === 'IPv4' && !i.internal)
    if (!lan) return t.skip('외부 IPv4 주소가 없는 환경')
    await assert.rejects(request('/', { host: 'localhost:5173' }, lan.address))
  })

  test('꾸민 X-Forwarded 헤더는 지워지고, 실제 연결 정보만 백엔드에 전달', async () => {
    const before = backend.hits.length
    const r = await request('/api/echo', {
      host: 'localhost:5173', 'x-forwarded-for': '8.8.8.8', 'x-forwarded-host': 'evil.com',
      'x-forwarded-proto': 'https', forwarded: 'for=8.8.8.8;host=evil.com', 'x-real-ip': '8.8.8.8',
    })
    assert.equal(r.status, 200)
    assert.equal(backend.hits.length, before + 1)
    const got = JSON.parse(r.body)
    assert.ok(isLoopback(got['x-forwarded-for']), `x-forwarded-for=${got['x-forwarded-for']}`)
    assert.ok(!got['x-forwarded-for'].includes('8.8.8.8'))
    assert.equal(got['x-forwarded-host'], 'localhost:5173')
    assert.equal(got['x-forwarded-proto'], 'http')
    assert.equal(got.forwarded, undefined)
    assert.equal(got['x-real-ip'], undefined)
  })

  test('허용되지 않은 Host는 403, 백엔드까지 가지 않음', async () => {
    const before = backend.hits.length
    for (const host of ['evil.com:5173', 'localhost:5174', 'localhost', '192.168.0.10:5173']) {
      const r = await request('/api/echo', { host })
      assert.equal(r.status, 403, host)
    }
    assert.equal((await request('/', { host: 'evil.com' })).status, 403)
    assert.equal(backend.hits.length, before)
  })

  test('웹소켓(HMR): 허용 Host + 허용 Origin + 토큰이면 연결됨', async () => {
    const token = vite.config.webSocketToken
    const line = await upgrade(`/?token=${token}`, { Host: 'localhost:5173', Origin: 'http://localhost:5173' })
    assert.match(line, /^HTTP\/1\.1 101/)
  })

  test('웹소켓(HMR): Origin이 다르거나 없거나 Host가 다르면 403', async () => {
    const token = vite.config.webSocketToken
    const cases = [
      { Host: 'localhost:5173', Origin: 'http://evil.com' },
      { Host: 'localhost:5173', Origin: 'http://localhost:5174' },
      { Host: 'localhost:5173', Origin: 'null' },
      { Host: 'localhost:5173' },
      { Host: 'evil.com:5173', Origin: 'http://localhost:5173' },
    ]
    for (const h of cases) {
      assert.match(await upgrade(`/?token=${token}`, h), /^HTTP\/1\.1 403/, JSON.stringify(h))
    }
  })
})
