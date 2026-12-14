"""RAG: 서류 원문을 청크로 나눠 저장하고, 질문과 관련된 청크를 찾는다.

- OpenAI 키가 있으면 임베딩(벡터) 유사도 검색
- 키가 없거나 임베딩 호출이 실패하면 키워드(한글 2-gram) 검색으로 자동 대체
"""

# ==========================================
# 1. 라이브러리 및 모듈 불러오기
# ==========================================

import hashlib  # 파일 내용의 변경 여부 확인
import math     # 검색 점수 및 벡터 유사도 계산
import os       # 환경변수 확인
import re       # 정규표현식을 이용한 문자열 처리

from collections import Counter  # 단어 등장 횟수 계산
from pathlib import Path         # 파일 및 폴더 경로 관리

# DB 저장 및 OpenAI API 기능 불러오기
# 기존 llm 모듈명을 실제 파일명인 ai_service로 수정
# as llm을 사용하여 기존 코드의 호출 방식 유지
from . import db, ai_service as llm


# ==========================================
# 2. 문서 분할 설정
# ==========================================

# 긴 문서를 약 400글자 단위로 분할
CHUNK_SIZE = 400


# ==========================================
# 3. 문서 텍스트 분할 (Chunking)
# ==========================================

def chunk_text(
    text: str,
    size: int = CHUNK_SIZE
) -> list[str]:

    """줄 단위로 모아 size 글자 안팎의 청크를 만든다. 새 청크는 직전 줄을 겹쳐 시작한다."""

    lines = []

    # 전체 문서를 줄 단위로 분리
    for ln in text.splitlines():
        ln = ln.strip()

        # 한 줄이 설정된 크기보다 길면 추가 분할
        while len(ln) > size:
            lines.append(ln[:size])
            ln = ln[size:]

        # 빈 문자열은 제외
        if ln:
            lines.append(ln)

    # chunks: 완성된 청크 목록
    # cur: 현재 만들고 있는 청크
    chunks, cur = [], []

    for ln in lines:

        # 현재 청크에 새로운 줄을 추가했을 때
        # 설정된 크기를 초과하는지 확인
        if cur and sum(len(x) + 1 for x in cur) + len(ln) > size:

            # 현재 청크를 목록에 저장
            chunks.append("\n".join(cur))

            # 이전 청크의 마지막 줄을 다음 청크에 포함
            # 문맥이 끊어지는 문제를 줄이기 위한 Overlap
            cur = [cur[-1]]

        cur.append(ln)

    # 마지막 청크 저장
    if cur:
        chunks.append("\n".join(cur))

    return chunks


# ==========================================
# 4. 검색용 토큰 생성
# ==========================================

def tokens(s: str) -> list[str]:

    # 영문, 숫자, 한글을 제외한 문자는 공백으로 변경
    # 영문은 소문자로 통일
    s = re.sub(r"[^0-9a-z가-힣]+", " ", s.lower())

    out = []

    # 공백을 기준으로 단어 분리
    for w in s.split():

        if len(w) >= 2:

            # 원래 단어 저장
            out.append(w)

            # 두 글자씩 나누어 검색용 토큰 생성
            # 예: 건강보험 → 건강, 강보, 보험
            out.extend(
                w[i:i + 2]
                for i in range(len(w) - 1)
            )

    return out


# ==========================================
# 5. 키워드 기반 검색
# ==========================================

def keyword_rank(
    query: str,
    chunks: list[dict]
) -> list[tuple[float, dict]]:

    # 사용자 질문을 검색용 토큰으로 변환
    q = set(tokens(query))

    # 각 청크에서 단어가 등장한 횟수 계산
    docs = [
        Counter(tokens(c["text"]))
        for c in chunks
    ]

    # 전체 청크 개수
    n = len(chunks)

    # 각 토큰이 등장하는 청크의 개수 계산
    df = Counter(t for d in docs for t in d)

    ranked = []

    # 질문과 각 청크의 관련성 계산
    for c, d in zip(chunks, docs):

        # 자주 등장하는 검색어와 희소한 검색어에
        # 가중치를 부여하여 관련성 점수 계산
        score = sum(
            math.log(1 + n / df[t])
            * (1 + math.log(d[t]))
            for t in q
            if t in d
        )

        ranked.append((score, c))

    # 검색 점수가 높은 순으로 정렬
    # 점수가 같으면 기존 청크 순서 유지
    ranked.sort(
        key=lambda x: (-x[0], x[1]["idx"])
    )

    return ranked


# ==========================================
# 6. 코사인 유사도 계산
# ==========================================

def _cosine(
    a: list[float],
    b: list[float]
) -> float:

    # 두 벡터의 내적 계산
    dot = sum(x * y for x, y in zip(a, b))

    # 각 벡터의 길이 계산
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))

    # 두 벡터가 얼마나 비슷한 방향인지 계산
    # 벡터의 길이가 0이면 유사도 0 반환
    return dot / (na * nb) if na and nb else 0.0


# ==========================================
# 7. 사용자 문서 색인 및 임베딩 저장
# ==========================================

def index_document(
    doc_id: int,
    text: str
) -> int:

    """청크를 저장한다. 키가 있으면 임베딩도 함께 저장(실패해도 키워드 검색으로 동작)."""

    # 문서 원문을 작은 청크로 분할
    chunks = chunk_text(text)

    embeddings = None

    # OpenAI API 키가 있고 청크가 존재하는 경우
    if llm.has_key() and chunks:

        try:

            # OpenAI Embedding API를 통해
            # 문장 내용을 숫자 벡터로 변환
            embeddings = llm.embed(chunks)

        except llm.LLMError:

            # 임베딩 API 호출 실패 시
            # 키워드 검색을 사용할 수 있도록 처리
            embeddings = None

    # 문서 ID, 청크, 임베딩 데이터를 DB에 저장
    db.add_chunks(doc_id, chunks, embeddings)

    # 생성된 청크 개수 반환
    return len(chunks)


# ==========================================
# 8. 벡터 검색 및 키워드 검색 통합
# ==========================================

def _rank(
    query: str,
    chunks: list[dict],
    k: int,
    min_vec: float = -1.0
) -> list[tuple[float, dict]]:

    """(점수, 청크) 상위 k개. 임베딩이 모두 있고 키가 있으면 벡터 유사도, 아니면 키워드."""

    # 검색할 청크가 없는 경우 빈 목록 반환
    if not chunks:
        return []

    # API 키가 존재하고 모든 청크에 임베딩이 있는 경우
    if llm.has_key() and all(
        c["embedding"] for c in chunks
    ):

        try:

            # 사용자 질문도 임베딩 벡터로 변환
            qv = llm.embed([query])[0]

            # 질문과 문서 청크의 코사인 유사도 계산
            scored = sorted(
                (
                    (_cosine(qv, c["embedding"]), c)
                    for c in chunks
                ),
                key=lambda x: -x[0]
            )

            # 최소 유사도 기준을 충족한 결과 중
            # 관련성이 높은 상위 k개 반환
            return [
                (s, c)
                for s, c in scored
                if s >= min_vec
            ][:k]

        except llm.LLMError:

            # 임베딩 API 오류 발생 시
            # 아래 키워드 검색으로 자동 전환
            pass

    # API 키가 없거나 벡터 검색 실패 시
    # 키워드 기반 검색 실행
    return [
        (s, c)
        for s, c in keyword_rank(query, chunks)
        if s > 0
    ][:k]


# ==========================================
# 9. 사용자 문서 원문 검색
# ==========================================

def search(
    doc_id: int,
    query: str,
    k: int = 4
) -> list[dict]:

    # 해당 문서의 청크만 DB에서 가져와 검색
    hits = _rank(
        query,
        db.get_chunks(doc_id),
        k
    )

    # 검색 결과를 챗봇에서 사용할 수 있는 형태로 반환
    return [
        {
            "idx": c["idx"],
            "text": c["text"],
            "score": round(s, 4)
        }
        for s, c in hits
    ]


# ==========================================
# 10. 안내 지식 자료 폴더 경로 설정
# ==========================================

def knowledge_dir() -> Path:

    # KNOWLEDGE_DIR 환경변수가 있으면 해당 경로 사용
    # 없으면 backend/knowledge 폴더 사용
    return Path(
        os.getenv("KNOWLEDGE_DIR")
        or Path(__file__).resolve().parent.parent / "knowledge"
    )


# ==========================================
# 11. 안내 자료의 제목, 출처, 기준일 추출
# ==========================================

def parse_knowledge(
    raw: str
) -> tuple[dict, str]:

    """'키: 값' 머리말(제목/출처/기준일) + '---' 아래 본문."""

    # 구분선이 없는 경우 전체 내용을 본문으로 처리
    if "\n---" not in raw:
        return {}, raw

    # 구분선을 기준으로 메타데이터와 본문 분리
    head, body = raw.split("\n---", 1)

    meta = {}

    # 제목, 출처, 기준일을 각각 추출
    for ln in head.splitlines():

        if ":" in ln:

            k, v = ln.split(":", 1)

            # 한글 항목명을 내부 영문 키로 변환
            meta[
                {
                    "제목": "title",
                    "출처": "url",
                    "기준일": "as_of"
                }.get(k.strip(), k.strip())
            ] = v.strip()

    return meta, body.lstrip("-").strip()


# ==========================================
# 12. 기존 RAG 안내 자료 자동 색인
# ==========================================

def index_knowledge() -> int:

    """서버 시작 때 호출. 바뀐 파일만 다시 색인하고, 지워진 파일은 제거한다. 파일 수를 돌려준다."""

    # 안내 자료 폴더 확인
    folder = knowledge_dir()

    # txt 파일만 가져오기
    # _TEMPLATE.txt처럼 밑줄로 시작하는 파일은 제외
    files = sorted(
        p for p in folder.glob("*.txt")
        if not p.name.startswith("_")
    ) if folder.exists() else []

    # DB에 저장된 기존 색인 상태 조회
    state = db.knowledge_state()

    for p in files:

        # 안내 자료 내용 읽기
        raw = p.read_text(encoding="utf-8-sig")

        # SHA-1 해시를 이용하여 파일 변경 여부 확인
        # 파일 내용이 변경되면 해시값도 달라짐
        h = hashlib.sha1(
            raw.encode("utf-8")
        ).hexdigest()

        st = state.get(p.name)

        # 파일이 변경되지 않았고 재색인이 필요 없다면 건너뜀
        # 불필요한 임베딩 API 호출과 비용을 줄임
        if st and st["hash"] == h and (
            st["embedded"] or not llm.has_key()
        ):
            continue

        # 제목, 출처, 기준일 및 본문 추출
        meta, body = parse_knowledge(raw)

        # 제목이 없으면 파일 이름을 제목으로 사용
        meta.setdefault("title", p.stem)

        # 안내 자료 본문 분할
        chunks = chunk_text(body)

        embeddings = None

        # OpenAI API 키가 있는 경우 임베딩 생성
        if llm.has_key() and chunks:

            try:
                embeddings = llm.embed(chunks)

            except llm.LLMError:

                # API 오류 시 키워드 검색으로 대체
                embeddings = None

        # 신규 또는 수정된 안내 자료를 DB에 저장
        db.replace_knowledge(
            p.name,
            meta,
            h,
            chunks,
            embeddings
        )

    # 폴더에서 삭제된 안내 자료는 DB에서도 제거
    db.delete_knowledge_except(
        {p.name for p in files}
    )

    # 색인 대상 안내 파일 개수 반환
    return len(files)


# ==========================================
# 13. 안내 자료 검색 및 출처 반환
# ==========================================

# ----- 안내 자료 관련성 판단 (3-1차) -----
# 어느 안내 자료에나 흔히 나오는 말: 이것만 겹쳐서는 '관련 있음'으로 보지 않음
# (예: '납부 기한이 언제야?'가 '분할납부 안내'를 항상 찾아오는 문제 방지)
GENERIC_TERMS = {
    "납부", "기한", "신청", "서류", "제출", "보험료", "보험", "건강보험", "건강", "안내", "방법", "금액",
    "기간", "마감", "언제", "어디", "어떻게", "무엇", "뭐", "알려줘", "알려", "해야", "하나", "할까", "있어",
    "있나", "되나", "돼", "가능", "필요", "준비", "확인", "문서", "서류함", "이거", "이것", "그거", "내가",
    "어디서", "신청서", "제일", "급한", "먼저", "지금", "오늘",
}
# 비슷한 말 → 대표 단어 (띄어쓰기·표현이 달라도 같은 자료를 찾도록)
SYNONYMS = {
    "분납": "분할", "나눠": "분할", "나누어": "분할", "나눠서": "분할", "할부": "분할",
    "이의제기": "이의신청", "불복": "이의신청",
    "연체": "체납", "늦게": "체납", "밀린": "체납",
}
# 단어 끝의 조사·어미 (떼고 비교)
_PARTICLES = ("에서는", "으로는", "에서", "으로", "에게", "까지", "부터", "이야", "인가", "은", "는", "이", "가",
              "을", "를", "에", "의", "도", "만", "로", "와", "과", "야", "요", "해", "하면", "할", "하려면")


def core_terms(query: str) -> set[str]:
    """질문에서 '핵심어'만 뽑습니다. (조사 떼기 → 비슷한 말 통일 → 흔한 말 제외)"""
    out = set()
    for w in re.sub(r"[^0-9a-z가-힣]+", " ", query.lower()).split():
        for p in _PARTICLES:
            if len(w) > len(p) + 1 and w.endswith(p):
                w = w[: -len(p)]
                break
        for k in sorted(SYNONYMS, key=len, reverse=True):  # 긴 말부터 ('나눠서'를 '나눠'보다 먼저)
            if k in w:
                w = w.replace(k, SYNONYMS[k])
                break
        # '분할납부'처럼 흔한 말이 붙은 단어는 흔한 말을 떼어 핵심 부분('분할')을 남김
        for g in sorted(GENERIC_TERMS, key=len, reverse=True):
            if w != g and len(g) >= 2 and g in w and len(w.replace(g, "")) >= 2:
                w = w.replace(g, "")
        if len(w) >= 2 and w not in GENERIC_TERMS:
            out.add(w)
    return out


def _has_core_match(terms: set[str], text: str) -> bool:
    """핵심어가 하나라도 자료에 있는지 (띄어쓰기 무시, 3글자 이상은 2글자 조각도 인정)"""
    body = re.sub(r"\s+", "", text.lower())
    for t in terms:
        if t in body:
            return True
        if len(t) >= 3 and sum(t[i:i + 2] in body for i in range(len(t) - 1)) >= len(t) - 1:
            return True
    return False


def search_knowledge(
    query: str,
    k: int = 3
) -> list[dict]:

    # 안내 자료 중 질문과 관련성이 높은 자료 검색
    # 벡터 검색에서는 최소 유사도 0.3 적용
    chunks = db.get_knowledge_chunks()
    terms = core_terms(query)
    if not terms:
        # 흔한 말만 있는 질문(예: '납부 기한이 언제야?')은 안내 자료를 붙이지 않음 → 서류 원문으로만 답함
        return []
    # 질문의 비슷한 말(분납 → 분할)을 반영한 검색어로 점수 계산
    expanded = query + " " + " ".join(terms)
    hits = _rank(
        expanded,
        chunks,
        k * 3,
        min_vec=0.3
    )
    # 핵심어가 실제로 들어 있는 자료만 남김 (벡터 검색은 유사도 0.5 이상이면 인정)
    hits = [(s, c) for s, c in hits
            if _has_core_match(terms, f"{c['title']} {c['text']}")
            or (c.get("embedding") and llm.has_key() and s >= 0.5)][:k]

    # 챗봇 답변에 출처를 표시할 수 있도록
    # 제목, URL, 기준일, 원문 내용을 함께 반환
    return [
        {
            "title": c["title"],
            "url": c["url"],
            "as_of": c["as_of"],
            "idx": c["idx"],
            "text": c["text"],
            "score": round(s, 4)
        }
        for s, c in hits
    ]