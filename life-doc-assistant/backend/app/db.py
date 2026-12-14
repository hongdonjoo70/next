"""SQLite 저장소 (표준 sqlite3 사용)."""
import json
import os
import sqlite3
from contextlib import contextmanager

from . import document_rules as rules  # 기한 확정 여부 공통 기준 (re·datetime만 쓰는 순수 모듈)

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  filename TEXT NOT NULL,
  doc_type TEXT,
  issuer TEXT,
  summary TEXT,
  text TEXT NOT NULL,
  analysis TEXT NOT NULL,
  engine TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  due_date TEXT,
  done INTEGER NOT NULL DEFAULT 0,
  evidence TEXT,
  verified INTEGER NOT NULL DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  text TEXT NOT NULL,
  embedding TEXT
);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  title TEXT,
  url TEXT,
  as_of TEXT,
  hash TEXT NOT NULL,
  idx INTEGER NOT NULL,
  text TEXT NOT NULL,
  embedding TEXT
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  sources TEXT,
  actions TEXT,
  created_at TEXT DEFAULT (datetime('now','localtime'))
);
"""


def _path() -> str:
    return os.getenv("DB_PATH", "data.db")


@contextmanager
def conn():
    c = sqlite3.connect(_path())
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db() -> None:
    with conn() as c:
        c.executescript(SCHEMA)


def create_document(filename: str, text: str, analysis: dict) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO documents (filename, doc_type, issuer, summary, text, analysis, engine) VALUES (?,?,?,?,?,?,?)",
            (filename, analysis["doc_type"], analysis["issuer"], analysis["summary"], text,
             json.dumps(analysis, ensure_ascii=False), analysis.get("engine")),
        )
        doc_id = cur.lastrowid
        for t in analysis["tasks"]:
            c.execute(
                "INSERT INTO tasks (document_id, title, due_date, evidence, verified) VALUES (?,?,?,?,?)",
                (doc_id, t["title"], t["due_date"], t["evidence"], int(t["verified"])),
            )
        return doc_id


def _task_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["done"] = bool(d["done"])
    d["verified"] = bool(d["verified"])
    return d


def _analysis_of(raw) -> dict:
    """저장된 분석 결과(JSON 글자)를 dict로 (깨진 값·예전 형식이면 빈 dict)"""
    try:
        a = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return {}
    return a if isinstance(a, dict) else {}


def list_documents() -> list[dict]:
    with conn() as c:
        rows = c.execute(
            """SELECT d.id, d.filename, d.doc_type, d.issuer, d.summary, d.created_at, d.analysis,
                      (SELECT COUNT(*) FROM tasks t WHERE t.document_id = d.id) AS task_count,
                      (SELECT COUNT(*) FROM tasks t WHERE t.document_id = d.id AND t.done = 1) AS done_count
               FROM documents d ORDER BY d.id DESC"""
        ).fetchall()
        # 남은(체크하지 않은) 할 일만 서류별로 모음 (기한 계산용)
        open_tasks: dict[int, list[dict]] = {}
        for t in c.execute("SELECT document_id, title, due_date, evidence FROM tasks WHERE done = 0"):
            open_tasks.setdefault(t["document_id"], []).append(dict(t))

    docs = []
    for r in rows:
        d = dict(r)
        analysis = _analysis_of(d.pop("analysis"))  # 분석 결과 전체는 목록 응답에 넣지 않음
        deadlines = analysis.get("deadlines") if isinstance(analysis.get("deadlines"), list) else []
        tasks = open_tasks.get(d["id"], [])
        # 확정된 기한 / 확정할 수 없는 기한 구분 (document_rules의 공통 기준, 6차 알림에도 같은 기준 사용 예정)
        flags = [rules.task_due_unsure(t, deadlines) for t in tasks]
        sure_dates = [t["due_date"] for t, unsure in zip(tasks, flags) if t.get("due_date") and not unsure]
        # 남은 할 일 중 가장 이른 '확정된' 기한 (확정 못한 날짜는 D-Day 계산에 쓰지 않음)
        d["next_due"] = min(sure_dates) if sure_dates else None
        # 그 날짜의 마감 시각: 미완료 할 일 각각에 '정확히 연결된' 확정 마감 시각 중 가장 이른 것
        # (완료한 할 일·불확실한 기한의 시각은 쓰지 않고, 다른 할 일의 시각을 가져오지 않음)
        times = [rules.task_time(t, deadlines) for t, unsure in zip(tasks, flags)
                 if not unsure and t.get("due_date") == d["next_due"]] if d["next_due"] else []
        times = [x for x in times if x]
        d["next_due_time"] = min(times) if times else None
        # 기한을 확정하지 못한 남은 할 일 수 (확정 기한이 없을 때 '기한 없음'과 구분하기 위함)
        d["unsure_count"] = sum(flags)
        # 서류 자체의 공식 마감일·시각 (할 일을 모두 완료해도 계속 보여 줌)
        # 저장된 main_deadline과 예전 데이터 모두 같은 기준(확정된 '마감' 날짜)으로 다시 계산
        d["doc_due"], d["doc_due_time"] = rules.doc_due_of(analysis)
        # 원문에서 찾은 서류 제목 (예전 결과는 없음 → 화면은 문서 종류를 제목으로 사용)
        d["title"] = analysis.get("title")
        docs.append(d)
    return docs


def deadlines_by_document(doc_ids: list | None = None) -> dict[int, list]:
    """서류별 원문 기한 목록 (읽기만 함, DB 구조 변경 없음)
    전체 할 일·할 일 수정 응답에서도 서류 상세와 같은 기준으로 기한을 판단하기 위해 사용
    doc_ids를 주면 그 서류만, 없으면 전체 서류"""
    with conn() as c:
        if doc_ids is None:
            rows = c.execute("SELECT id, analysis FROM documents").fetchall()
        else:
            ids = [i for i in doc_ids if isinstance(i, int)]
            if not ids:
                return {}
            marks = ",".join("?" * len(ids))  # 자리표시자만 이어 붙임 (값은 ?로 전달)
            rows = c.execute(f"SELECT id, analysis FROM documents WHERE id IN ({marks})", ids).fetchall()
    out = {}
    for r in rows:
        dl = _analysis_of(r["analysis"]).get("deadlines")
        out[r["id"]] = [d for d in dl if isinstance(d, dict)] if isinstance(dl, list) else []
    return out


def get_document(doc_id: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if not r:
            return None
        doc = dict(r)
        doc["analysis"] = json.loads(doc["analysis"])
        doc["tasks"] = [_task_row(t) for t in c.execute(
            "SELECT * FROM tasks WHERE document_id = ? ORDER BY done, due_date IS NULL, due_date, id", (doc_id,))]
        return doc


def delete_document(doc_id: int) -> bool:
    with conn() as c:
        return c.execute("DELETE FROM documents WHERE id = ?", (doc_id,)).rowcount > 0


def list_tasks() -> list[dict]:
    with conn() as c:
        rows = c.execute(
            """SELECT t.*, d.filename, d.doc_type FROM tasks t JOIN documents d ON d.id = t.document_id
               ORDER BY t.done, t.due_date IS NULL, t.due_date, t.id"""
        ).fetchall()
        return [_task_row(r) for r in rows]


def update_task(task_id: int, fields: dict) -> dict | None:
    allowed = {"done": lambda v: int(bool(v)), "title": lambda v: v, "due_date": lambda v: v or None}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed:
            sets.append(f"{k} = ?")
            vals.append(allowed[k](v))
    with conn() as c:
        if sets:
            c.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", (*vals, task_id))
        r = c.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _task_row(r) if r else None


# ---------- 할 일 (챗봇 도구용) ----------
def get_task(task_id: int) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _task_row(r) if r else None


def list_document_tasks(doc_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM tasks WHERE document_id = ? ORDER BY done, due_date IS NULL, due_date, id", (doc_id,)
        ).fetchall()
        return [_task_row(r) for r in rows]


def create_task(doc_id: int, title: str, due_date: str | None) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO tasks (document_id, title, due_date, evidence, verified) VALUES (?,?,?,?,0)",
            (doc_id, title, due_date, ""),
        )
        r = c.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _task_row(r)


# ---------- RAG 청크 ----------
def add_chunks(doc_id: int, chunks: list[str], embeddings: list[list[float]] | None) -> None:
    with conn() as c:
        c.execute("DELETE FROM chunks WHERE document_id = ?", (doc_id,))
        for i, text in enumerate(chunks):
            emb = json.dumps(embeddings[i]) if embeddings else None
            c.execute("INSERT INTO chunks (document_id, idx, text, embedding) VALUES (?,?,?,?)", (doc_id, i, text, emb))


def get_chunks(doc_id: int) -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT idx, text, embedding FROM chunks WHERE document_id = ? ORDER BY idx", (doc_id,)).fetchall()
    return [{"idx": r["idx"], "text": r["text"], "embedding": json.loads(r["embedding"]) if r["embedding"] else None} for r in rows]


# ---------- 대화 기록 ----------
def add_message(doc_id: int, role: str, content: str, sources: list | None = None, actions: list | None = None) -> dict:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO messages (document_id, role, content, sources, actions) VALUES (?,?,?,?,?)",
            (doc_id, role, content, json.dumps(sources or [], ensure_ascii=False), json.dumps(actions or [], ensure_ascii=False)),
        )
        r = c.execute("SELECT * FROM messages WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _message_row(r)


def _message_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["sources"] = json.loads(d["sources"] or "[]")
    d["actions"] = json.loads(d["actions"] or "[]")
    return d


def list_messages(doc_id: int, limit: int = 100) -> list[dict]:
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM (SELECT * FROM messages WHERE document_id = ? ORDER BY id DESC LIMIT ?) ORDER BY id", (doc_id, limit)
        ).fetchall()
        return [_message_row(r) for r in rows]


def clear_messages(doc_id: int) -> None:
    with conn() as c:
        c.execute("DELETE FROM messages WHERE document_id = ?", (doc_id,))


# ---------- 안내 지식 문서 (서류와 무관한 공용 RAG 자료) ----------
def knowledge_state() -> dict[str, dict]:
    """{파일명: {'hash':..., 'embedded': bool}}"""
    with conn() as c:
        rows = c.execute("SELECT source, hash, COUNT(*) n, SUM(embedding IS NOT NULL) e FROM knowledge_chunks GROUP BY source, hash").fetchall()
    return {r["source"]: {"hash": r["hash"], "embedded": r["e"] == r["n"]} for r in rows}


def replace_knowledge(source: str, meta: dict, file_hash: str, chunks: list[str], embeddings: list[list[float]] | None) -> None:
    with conn() as c:
        c.execute("DELETE FROM knowledge_chunks WHERE source = ?", (source,))
        for i, text in enumerate(chunks):
            emb = json.dumps(embeddings[i]) if embeddings else None
            c.execute(
                "INSERT INTO knowledge_chunks (source, title, url, as_of, hash, idx, text, embedding) VALUES (?,?,?,?,?,?,?,?)",
                (source, meta.get("title"), meta.get("url"), meta.get("as_of"), file_hash, i, text, emb),
            )


def delete_knowledge_except(sources: set[str]) -> None:
    with conn() as c:
        for (src,) in c.execute("SELECT DISTINCT source FROM knowledge_chunks").fetchall():
            if src not in sources:
                c.execute("DELETE FROM knowledge_chunks WHERE source = ?", (src,))


def get_knowledge_chunks() -> list[dict]:
    with conn() as c:
        rows = c.execute("SELECT source, title, url, as_of, idx, text, embedding FROM knowledge_chunks ORDER BY source, idx").fetchall()
    return [{**dict(r), "embedding": json.loads(r["embedding"]) if r["embedding"] else None} for r in rows]
