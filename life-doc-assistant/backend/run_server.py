"""백엔드 서버 실행 스크립트 (이 컴퓨터 전용 설정이 고정되어 있음)

사용법 (backend 폴더에서):
    .venv\\Scripts\\python.exe run_server.py

uvicorn 명령을 직접 쓸 때와 달리, 아래 보안 설정을 빠뜨릴 수 없습니다.
  - host="127.0.0.1"   : 이 컴퓨터에서만 접속 가능 (같은 와이파이의 다른 기기도 접속 불가)
  - port=8000          : 프론트엔드(Vite)가 /api 요청을 보내는 포트
  - proxy_headers=False: X-Forwarded-For 같은 '전달 헤더'로 접속 주소를 바꿔 믿지 않음
                         (헤더는 꾸며 보낼 수 있으므로 실제 연결 주소만 사용)
"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        proxy_headers=False,
        # 코드를 고치면 서버가 자동으로 다시 시작됨 (개발용)
        reload=True,
    )
