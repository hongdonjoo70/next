
# FastAPI 서버의 실행 및 종료 시 처리
from contextlib import asynccontextmanager

# 날짜 계산에 사용
from datetime import date

# FastAPI 기능 가져오기
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

# React 프론트엔드와 통신하기 위한 CORS 설정
from fastapi.middleware.cors import CORSMiddleware

# 요청 데이터 검증에 사용
from pydantic import BaseModel, Field

# 프로젝트 내부 모듈 가져오기
from . import chat_service as chat, db, document_search as rag

# 이 컴퓨터에서만 쓰도록 막는 기본 보안 장치 (로컬 접속 제한, Origin 검사, 회원 DB 차단)
from . import security
from .document_analyzer import analyze, days_left, due_status, today_kst
from .document_rules import task_category, task_due_unsure, task_time
from .text_extractor import ExtractError, extract_text

# ==========================================
# 파일 업로드 설정
# ==========================================

# 업로드 가능한 최대 파일 크기 (5MB)
MAX_UPLOAD = 5 * 1024 * 1024


# ==========================================
# 서버 시작 및 종료 관리
# ==========================================

@asynccontextmanager
async def lifespan(_: FastAPI):

    # [가장 먼저] 로그인 버전에서 쓰던 DB(회원별 서류가 든 DB)라면 열지 않고 시작을 멈춤
    # - DB 초기화와 안내 문서 색인은 DB에 쓰기를 하므로, 반드시 그보다 앞에서 검사
    # - 구조만 읽기 전용으로 확인하고, DB는 전혀 바꾸지 않음
    security.ensure_no_member_data(db._path())

    # 데이터베이스 초기화
    db.init_db()

    # backend/knowledge 폴더의 안내 문서를 검색용으로 색인
    rag.index_knowledge()

    # 서버 실행
    yield


# ==========================================
# FastAPI 기본 설정
# ==========================================

app = FastAPI(
    title="생활 서류 처리 비서 API",
    lifespan=lifespan
)


# ==========================================
# React 프론트엔드 연결 설정
# ==========================================

app.add_middleware(
    CORSMiddleware,

    # React 개발 서버 주소 허용
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ],

    # 모든 HTTP 요청 방식 허용
    allow_methods=["*"],

    # 모든 HTTP 헤더 허용
    allow_headers=["*"],
)

# ==========================================
# 로컬 접속 제한 + Origin 검사
# ==========================================

# 가장 나중에 등록한 미들웨어가 가장 먼저 실행되므로,
# 모든 요청은 다른 처리보다 먼저 이 검사를 통과해야 합니다.
# - 다른 컴퓨터에서 온 요청 → 403
# - 다른 웹사이트가 보낸 데이터 변경 요청(POST/PATCH/DELETE) → 403
app.middleware("http")(security.local_guard)


# ==========================================
# 요청 데이터 모델
# ==========================================

# 챗봇 질문 데이터
class ChatIn(BaseModel):

    # 질문은 최소 1자, 최대 1000자
    message: str = Field(
        min_length=1,
        max_length=1000
    )


# 할 일 수정 데이터
class TaskPatch(BaseModel):

    # 완료 여부
    done: bool | None = None

    # 할 일 제목
    title: str | None = None

    # 마감 날짜
    due_date: str | None = None


# ==========================================
# 공통 데이터 처리 함수
# ==========================================

# 할 일에 남은 날짜·기한 상태·단계 정보 추가
# time: 원문에 적힌 마감 시각 (정확히 연결된 경우에만 전달, 없으면 날짜만으로 계산)
def _add_dday(task: dict, time: str | None = None, deadlines: list | None = None) -> dict:

    # 기한을 확정하지 못한 할 일 → '기한 없음'과 구분해 '확인 필요' 상태로 표시하고, D-Day·기한 초과는 보여 주지 않음
    # - deadlines(서류의 원문 기한 목록)가 있으면: 같은 날짜 + 같은 근거로 정확히 연결된 기한의 검증 상태로 판단
    # - 없으면(전체 할 일 목록 등): 제목의 '기한 확인 필요' 문구로 판단
    unsure = task_due_unsure(task, deadlines or [])

    task["days_left"] = None if unsure else days_left(
        task.get("due_date")
    )

    task["due_state"] = due_status(task.get("due_date"), time, needs_check=unsure)

    # 할 일 단계: 서류 준비 / 신청 / 납부 / 결과 확인 / 기타 (할 일 관리 화면에서 묶어 보여 줌)
    task["category"] = task_category(str(task.get("title") or ""))

    return task


def _task_time(task: dict, deadlines: list) -> str | None:
    """할 일의 마감 시각을 원문 기한에서 가져옵니다. 정확히 연결될 때만 쓰고, 아니면 None(날짜만으로 계산).

    연결 조건 (모두 만족해야 함)
    - 원문 기한의 역할이 '마감(deadline)'이고 확정된 날짜 (확인 필요 · 연도 추정 · 원문 불일치 제외)
    - 할 일 기한과 같은 날짜, 같은 근거 문장
    - 그렇게 찾은 시각이 딱 하나 (같은 근거에 시각이 여러 개면 임의로 고르지 않음)
    """
    # 판단 기준은 document_rules.task_time 한곳에 모아 둠 (서류 상세·전체 할 일·할 일 수정·서류함 공통)
    return task_time(task, deadlines)


# 문서 분석 결과에 남은 날짜 정보 추가
def _decorate_doc(doc: dict) -> dict:

    # 문서에 포함된 모든 기한 확인
    # (예전 형식 분석 결과에 칸이 없거나 형식이 달라도 오류 없이 처리)
    analysis = doc["analysis"] if isinstance(doc.get("analysis"), dict) else {}
    deadlines = [d for d in (analysis.get("deadlines") or []) if isinstance(d, dict)]

    for d in deadlines:

        # 각 기한까지 남은 날짜 계산
        d["days_left"] = days_left(d.get("date"))

        # 기한 상태 (확인 필요 날짜는 D-Day·기한 초과보다 '확인 필요'가 먼저)
        d["due_state"] = due_status(d.get("date"), d.get("time"), bool(d.get("needs_check")))

    # 문서에 연결된 할 일에도 남은 날짜 추가
    doc["tasks"] = [
        _add_dday(t, _task_time(t, deadlines), deadlines)
        for t in doc["tasks"]
    ]

    return doc


# ==========================================
# 서버 상태 확인 API
# ==========================================

@app.get("/api/health")
def health():

    # 서버 정상 작동 여부와 오늘 날짜 반환
    return {
        "status": "ok",
        "today": today_kst().isoformat()  # 한국 날짜 기준
    }


# ==========================================
# 문서 업로드 및 분석 API
# ==========================================

@app.post("/api/documents", status_code=201)
def upload_document(
    file: UploadFile | None = File(None),
    text: str | None = Form(None)
):

    # 파일이 업로드된 경우
    if file is not None:

        # 최대 용량보다 1바이트 더 읽어 용량 초과 여부 확인
        data = file.file.read(MAX_UPLOAD + 1)

        # 파일 크기 제한 확인
        if len(data) > MAX_UPLOAD:
            raise HTTPException(
                413,
                "파일은 5MB 이하만 올릴 수 있습니다"
            )

        # 업로드한 파일에서 텍스트 추출
        try:
            body = extract_text(
                file.filename or "",
                data
            )

        except ExtractError as e:
            raise HTTPException(
                400,
                str(e)
            )

        # 원본 파일명 저장
        filename = file.filename or "업로드 문서"

    # 텍스트를 직접 입력한 경우
    elif text and text.strip():

        body = text
        filename = "붙여넣은 텍스트"

    # 파일과 텍스트 모두 없는 경우
    else:
        raise HTTPException(
            400,
            "파일 또는 텍스트를 입력하세요"
        )

    # 분석할 내용이 너무 짧은 경우
    if len(body.strip()) < 20:
        raise HTTPException(
            400,
            "분석하기에 내용이 너무 짧습니다"
        )

    # AI를 이용해 문서 분석
    analysis = analyze(body)

    # 분석한 문서와 결과를 데이터베이스에 저장
    doc_id = db.create_document(
        filename,
        body,
        analysis
    )

    # 챗봇에서 문서 내용을 검색할 수 있도록 색인 저장
    rag.index_document(
        doc_id,
        body
    )

    # 문서 정보와 남은 날짜 정보를 반환
    return _decorate_doc(
        db.get_document(doc_id)
    )


# ==========================================
# 전체 문서 목록 조회 API
# ==========================================

@app.get("/api/documents")
def list_documents():

    # 데이터베이스에 저장된 문서 목록 조회
    docs = db.list_documents()

    # 각 문서의 다음 마감일까지 남은 날짜 계산
    for d in docs:
        d["next_due_days_left"] = days_left(
            d["next_due"]
        )
        # 서류 자체의 마감일까지 남은 날짜 (할 일을 모두 끝내도 유지)
        d["doc_due_days_left"] = days_left(d.get("doc_due"))

        # 기한 상태 (한국 시간 기준)
        # - next_due: 남은 할 일 중 가장 이른 확정 기한
        #   시각은 그 날짜의 미완료 할 일에 '정확히 연결된' 확정 마감 시각 중 가장 이른 것 (없으면 날짜만으로 계산)
        # - doc_due : 확정된 대표 마감일 (원문 시각이 하나로 정해진 경우에만 시각까지 반영)
        d["next_due_state"] = due_status(d["next_due"], d.get("next_due_time"))
        # 남은 할 일에 확정된 기한은 없고 '기한 확인 필요' 할 일만 있으면 → '기한 없음'이 아니라 '기한 확인 필요'
        if d["next_due"] is None and d.get("unsure_count"):
            d["next_due_state"] = "check"
        time = d.get("doc_due_time") if isinstance(d.get("doc_due_time"), str) else None
        d["doc_due_state"] = due_status(d.get("doc_due"), time)

        # 원문 제목이 글자가 아니면(예전 데이터 등) 비워 둠 → 화면은 문서 종류를 제목으로 사용
        if not isinstance(d.get("title"), str):
            d["title"] = ""

    return docs


# ==========================================
# 특정 문서 상세 조회 API
# ==========================================

@app.get("/api/documents/{doc_id}")
def get_document(doc_id: int):

    # 문서 ID로 문서 조회
    doc = db.get_document(doc_id)

    # 해당 문서가 없는 경우
    if not doc:
        raise HTTPException(
            404,
            "문서를 찾을 수 없습니다"
        )

    # 문서 분석 결과와 D-day 정보 반환
    return _decorate_doc(doc)


# ==========================================
# 문서 삭제 API
# ==========================================

@app.delete("/api/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int):

    # 문서 삭제
    if not db.delete_document(doc_id):
        raise HTTPException(
            404,
            "문서를 찾을 수 없습니다"
        )


# ==========================================
# 챗봇 대화 기록 조회 API
# ==========================================

@app.get("/api/documents/{doc_id}/messages")
def list_messages(doc_id: int):

    # 문서 존재 여부 확인
    if not db.get_document(doc_id):
        raise HTTPException(
            404,
            "문서를 찾을 수 없습니다"
        )

    # 해당 문서의 챗봇 대화 기록 반환
    return db.list_messages(doc_id)


# ==========================================
# 문서 기반 챗봇 질문 API
# ==========================================

@app.post("/api/documents/{doc_id}/chat")
def chat_with_document(
    doc_id: int,
    body: ChatIn
):

    # 문서 존재 여부 확인
    if not db.get_document(doc_id):
        raise HTTPException(
            404,
            "문서를 찾을 수 없습니다"
        )

    # 질문 내용이 비어 있는 경우
    if not body.message.strip():
        raise HTTPException(
            400,
            "질문을 입력하세요"
        )

    # 문서 ID와 질문 내용을 챗봇에 전달
    return chat.run_chat(
        doc_id,
        body.message.strip()
    )


# ==========================================
# 챗봇 대화 기록 삭제 API
# ==========================================

@app.delete(
    "/api/documents/{doc_id}/messages",
    status_code=204
)
def clear_messages(doc_id: int):

    # 문서 존재 여부 확인
    if not db.get_document(doc_id):
        raise HTTPException(
            404,
            "문서를 찾을 수 없습니다"
        )

    # 해당 문서의 챗봇 대화 기록 삭제
    db.clear_messages(doc_id)


# ==========================================
# 전체 할 일 목록 조회 API
# ==========================================

@app.get("/api/tasks")
def list_tasks():

    # 모든 할 일을 조회하고 D-day 정보 추가
    # 서류 상세와 같은 기준: 각 서류의 원문 기한(검증 상태·마감 시각)으로 기한 확정 여부와 시각을 판단
    deadlines = db.deadlines_by_document()
    out = []
    for t in db.list_tasks():
        dl = deadlines.get(t.get("document_id"), [])
        out.append(_add_dday(t, _task_time(t, dl), dl))
    return out


# ==========================================
# 할 일 수정 API
# ==========================================

@app.patch("/api/tasks/{task_id}")
def patch_task(
    task_id: int,
    body: TaskPatch
):

    # 전달된 수정 항목만 추출
    fields = body.model_dump(
        exclude_unset=True
    )

    # 마감 날짜가 전달된 경우 날짜 형식 확인
    due = fields.get("due_date")

    if due:

        try:
            date.fromisoformat(due)

        except ValueError:
            raise HTTPException(
                400,
                "due_date는 YYYY-MM-DD 형식이어야 합니다"
            )

    # 데이터베이스에서 할 일 수정
    task = db.update_task(
        task_id,
        fields
    )

    # 해당 할 일이 없는 경우
    if not task:
        raise HTTPException(
            404,
            "할 일을 찾을 수 없습니다"
        )

    # 수정된 할 일과 D-day 정보 반환 (서류 상세·전체 할 일과 같은 기준으로 기한 확정 여부·시각 판단)
    dl = db.deadlines_by_document([task.get("document_id")]).get(task.get("document_id"), [])
    return _add_dday(task, _task_time(task, dl), dl)