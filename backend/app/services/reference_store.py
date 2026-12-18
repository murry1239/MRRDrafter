"""선택 문헌 원문의 로컬 저장·발췌.

- 외부로 나가는 것은 공개 식별자(PMID/DOI)뿐이며 환자·케이스 정보는 전송하지 않는다.
- 합법적 오픈액세스 소스만 사용: Europe PMC(PMC) → Unpaywall. 실패하면 '초록만 사용'으로 안전하게 폴백.
- 내려받은 파일은 신뢰할 수 없는 데이터로 취급: https만, %PDF 매직/크기 검사 후 저장만 하고 실행하지 않는다.
- 발췌기는 순수 로컬 Python(pdfplumber / ElementTree). 발췌문만 로컬 Ollama(127.0.0.1)에 전달된다.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.schemas.assessment import PubMedArticle
from app.services.egress_guard import log_egress

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
EPMC_PDF = "https://europepmc.org/backend/ptpmcrender.fcgi"
UNPAYWALL = "https://api.unpaywall.org/v2"
MAX_BYTES = 30 * 1024 * 1024
FETCH_TIMEOUT = httpx.Timeout(connect=5.0, read=12.0, write=10.0, pool=5.0)
FETCH_HEADERS = {"User-Agent": "MRRDrafter/0.2"}
_log = logging.getLogger("mrrdrafter.literature")
STATUS_ABSTRACT_ONLY = "초록만 사용 (유료/비공개)"

EXCERPT_MIN, EXCERPT_MAX = 2500, 3500
INCIDENCE_KW = ["incidence", "frequency", "prevalence", "rate", "risk", "%", "patients", "cohort", "발생률", "발현률", "빈도"]
PATHO_KW = ["mechanism", "pathophysiology", "pathogenesis", "pathway", "induced", "mediated", "hypothesis", "기전", "병태생리"]


def safe_name(text: str, limit: int = 60) -> str:
    t = re.sub(r"[^\w\-]+", "_", text or "", flags=re.UNICODE).strip("_")
    return t[:limit] or "untitled"


def base_name(art: PubMedArticle) -> str:
    ident = safe_name(art.doi or art.pmid, 40).replace("_", "-") if (art.doi or art.pmid) else "noid"
    return f"{art.number or 0}_{ident}_{safe_name(art.title)}"


def _is_pdf(data: bytes) -> bool:
    return data[:5] == b"%PDF-"


def _is_jats(data: bytes) -> bool:
    head = data[:2000].lower()
    return b"<article" in head or b"<?xml" in head and b"<body" in data.lower()[:200000]


async def _get(client: httpx.AsyncClient, url: str, **kw) -> httpx.Response | None:
    if not url.lower().startswith("https://"):
        return None
    try:
        r = await client.get(url, **kw)
    except httpx.HTTPError:
        return None
    if r.status_code != 200 or len(r.content) > MAX_BYTES:
        return None
    return r


def _new_client() -> httpx.AsyncClient:
    """엄격한 타임아웃(connect 5s/read 12s)·무재시도 클라이언트(느린 유료 출판사 서버에서 지연 방지)."""
    return httpx.AsyncClient(timeout=FETCH_TIMEOUT, follow_redirects=True, transport=httpx.AsyncHTTPTransport(retries=0),
                             headers=FETCH_HEADERS)


async def fetch_fulltext(art: PubMedArticle, ref_dir: Path, client: httpx.AsyncClient | None = None) -> PubMedArticle:
    """PMC → Unpaywall 순으로 오픈액세스 원문을 시도. 결과는 art.fulltext_* 에 기록(예외 없이 폴백)."""
    ref_dir.mkdir(parents=True, exist_ok=True)
    own = client is None
    client = client or _new_client()
    saved: list[str] = []
    source = None
    note = None
    try:
        pmid = art.pmid if (art.source == "PubMed" or (art.pmid or "").isdigit()) and (art.pmid or "").isdigit() else None
        doi = art.doi
        pmcid = None
        # 1) Europe PMC: PMID → PMCID
        if pmid:
            log_egress("europepmc.org", "ref_fulltext_lookup", items=1, note="공개 PMID만 전송")
            r = await _get(client, f"{EPMC}/search", params={"query": f"EXT_ID:{pmid} AND SRC:MED", "format": "json", "resultType": "core"})
            if r is not None:
                try:
                    res = (r.json().get("resultList", {}).get("result") or [None])[0] or {}
                except ValueError:
                    res = {}
                doi = doi or res.get("doi")
                if res.get("pmcid") and res.get("isOpenAccess") == "Y":
                    pmcid = res["pmcid"]
        base = base_name(art)
        if pmcid:
            x = await _get(client, f"{EPMC}/{pmcid}/fullTextXML")
            if x is not None and _is_jats(x.content):
                (ref_dir / f"{base}.xml").write_bytes(x.content)
                saved.append(f"{base}.xml")
                source = "Europe PMC"
            p = await _get(client, EPMC_PDF, params={"accid": pmcid, "blobtype": "pdf"})
            if p is not None and _is_pdf(p.content):
                (ref_dir / f"{base}.pdf").write_bytes(p.content)
                saved.append(f"{base}.pdf")
                source = "Europe PMC"
        # 2) Unpaywall (PMC에 없을 때)
        if not saved and doi:
            email = (get_settings().unpaywall_email or "").strip()
            if not email:
                note = ".env의 UNPAYWALL_EMAIL이 비어 있어 Unpaywall 조회를 건너뛰었습니다."
            else:
                log_egress("api.unpaywall.org", "ref_fulltext_lookup", items=1, note="공개 DOI만 전송")
                u = await _get(client, f"{UNPAYWALL}/{quote(doi, safe='/')}", params={"email": email})
                if u is not None:
                    try:
                        loc = u.json().get("best_oa_location") or {}
                    except ValueError:
                        loc = {}
                    pdf_url = loc.get("url_for_pdf")
                    if pdf_url:
                        p = await _get(client, pdf_url)
                        if p is not None and _is_pdf(p.content):
                            (ref_dir / f"{base}.pdf").write_bytes(p.content)
                            saved.append(f"{base}.pdf")
                            source = "Unpaywall"
    finally:
        if own:
            await client.aclose()

    if saved:
        art.fulltext_status = "pdf" if any(f.endswith(".pdf") for f in saved) else "xml"
        art.fulltext_source, art.fulltext_files, art.fulltext_note = source, saved, None
    else:
        art.fulltext_status = "abstract_only"
        art.fulltext_source, art.fulltext_files = None, []
        art.fulltext_note = (note + " " if note else "") + STATUS_ABSTRACT_ONLY
    (ref_dir / f"{base_name(art)}.meta.json").write_text(
        json.dumps({"number": art.number, "pmid": art.pmid, "doi": art.doi, "title": art.title, "journal": art.journal,
                    "pub_year": art.pub_year, "status": art.fulltext_status, "source": art.fulltext_source,
                    "files": art.fulltext_files}, ensure_ascii=False, indent=2), encoding="utf-8")
    return art


async def fetch_fulltexts_parallel(
    articles: list[PubMedArticle],
    ref_dir: Path,
    *,
    max_concurrency: int = 4,
    client: httpx.AsyncClient | None = None,
    on_done: Callable[[PubMedArticle], None] | None = None,
) -> list[PubMedArticle]:
    """여러 문헌 원문을 하나의 공유 클라이언트로 제한 병렬(Semaphore) 저장. 입력 순서를 유지해 반환."""
    if not articles:
        return []
    own = client is None
    client = client or _new_client()
    sem = asyncio.Semaphore(max(1, max_concurrency))

    async def one(art: PubMedArticle) -> PubMedArticle:
        async with sem:
            t0 = time.monotonic()
            try:
                await fetch_fulltext(art, ref_dir, client)
            except Exception as exc:  # 한 건의 실패가 전체를 막지 않도록 초록 폴백
                art.fulltext_status = "abstract_only"
                art.fulltext_source, art.fulltext_files = None, []
                art.fulltext_note = f"원문 저장 실패({type(exc).__name__}) — {STATUS_ABSTRACT_ONLY}"
            _log.info("fulltext fetch article=%s status=%s elapsed_sec=%.2f", art.number, art.fulltext_status, time.monotonic() - t0)
            if on_done is not None:
                on_done(art)
            return art

    try:
        return list(await asyncio.gather(*(one(a) for a in articles)))
    finally:
        if own:
            await client.aclose()


def save_manual_pdf(art: PubMedArticle, ref_dir: Path, content: bytes) -> PubMedArticle:
    if not _is_pdf(content):
        raise ValueError("PDF 파일이 아닙니다.")
    if len(content) > MAX_BYTES:
        raise ValueError("파일이 너무 큽니다(최대 30MB).")
    ref_dir.mkdir(parents=True, exist_ok=True)
    name = f"{base_name(art)}.pdf"
    (ref_dir / name).write_bytes(content)
    art.fulltext_files = [f for f in art.fulltext_files if not f.endswith(".pdf")] + [name]
    art.fulltext_status = "pdf"
    art.fulltext_source = "수동 첨부"
    art.fulltext_note = None
    return art


def resolve_file(art: PubMedArticle, ref_dir: Path, kind: str) -> Path | None:
    for f in art.fulltext_files:
        if f.endswith(f".{kind}") and Path(f).name == f and (ref_dir / f).is_file():  # 경로 탈출 방지
            return ref_dir / f
    return None


# ---------------------------------------------------------------------------
# 전문 → 문단 → 핵심 발췌 (로컬 전처리)
# ---------------------------------------------------------------------------
_BOOST_TITLE = re.compile(r"result|discussion|mechanism|pathophysiolog|pathogenesis|adverse|safety|incidence|hepatotox|toxicit", re.I)


def _paragraphs_from_xml(data: bytes) -> tuple[list[str], set[int]]:
    """JATS body 문단과, Results/Discussion/Mechanism 등 관련 섹션에 속한 문단 인덱스(boost)."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return [], set()
    body = root.find(".//body")
    if body is None:
        return [], set()
    paras: list[str] = []
    boost: set[int] = set()

    def walk(el, boosted: bool) -> None:
        for ch in el:
            if ch.tag == "sec":
                title = "".join((ch.find("title").itertext())) if ch.find("title") is not None else ""
                walk(ch, boosted or bool(_BOOST_TITLE.search(title)))
            elif ch.tag == "p":
                t = re.sub(r"\s+", " ", "".join(ch.itertext())).strip()
                if len(t) > 40:
                    if boosted:
                        boost.add(len(paras))
                    paras.append(t)

    walk(body, False)
    return paras, boost


def _paragraphs_from_pdf(path: Path) -> list[str]:
    import pdfplumber
    paras: list[str] = []
    try:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages[:40]:
                txt = page.extract_text() or ""
                for blk in re.split(r"\n\s*\n|(?<=[.!?])\n(?=[A-Z])", txt):
                    t = re.sub(r"\s+", " ", blk).strip()
                    if len(t) > 60:
                        paras.append(t)
    except Exception:
        return []
    return paras


def load_paragraphs_boost(art: PubMedArticle, ref_dir: Path) -> tuple[list[str], set[int]]:
    x = resolve_file(art, ref_dir, "xml")
    if x:
        ps, boost = _paragraphs_from_xml(x.read_bytes())
        if ps:
            return ps, boost
    p = resolve_file(art, ref_dir, "pdf")
    if p:
        return _paragraphs_from_pdf(p), set()
    return [], set()


def load_paragraphs(art: PubMedArticle, ref_dir: Path) -> list[str]:
    return load_paragraphs_boost(art, ref_dir)[0]


def _term_tokens(terms: list[str]) -> list[str]:
    toks: list[str] = []
    for t in terms:
        t = t.strip().lower()
        if len(t) >= 3:
            toks.append(t)
        toks += [w for w in re.split(r"[^\w]+", t) if len(w) >= 5]
    return list(dict.fromkeys(toks))


def select_excerpt(abstract: str, paragraphs: list[str], substances: list[str], events: list[str],
                   max_chars: int = EXCERPT_MAX, para_cap: int = 900, boost: set[int] | frozenset[int] = frozenset(),
                   abstract_cap: int = 1200) -> str:
    """초록 + (약물/AE 키워드 · 발생률 · 병태생리 키워드 점수 상위) 본문 문단, 총 max_chars 이내."""
    targets = _term_tokens(substances + events)
    scored: list[tuple[float, int, str]] = []
    for i, para in enumerate(paragraphs):
        low = para.lower()
        t_hit = sum(1 for t in targets if t in low)
        inc = sum(1 for k in INCIDENCE_KW if k in low)
        pat = sum(1 for k in PATHO_KW if k in low)
        b = 2 if i in boost else 0
        if t_hit == 0 and (inc + pat) < 3 and not b:
            continue
        scored.append((3 * min(t_hit, 3) + 2 * min(inc, 3) + 2 * min(pat, 3) + b, i, para))
    scored.sort(key=lambda x: (-x[0], x[1]))
    abs_txt = re.sub(r"\s+", " ", abstract or "").strip()[:abstract_cap]
    budget = max_chars - len(abs_txt) - 20
    picked: list[tuple[int, str]] = []
    for _, i, para in scored:
        piece = para if len(para) <= para_cap else para[:para_cap]
        if budget - len(piece) < 0:
            continue
        picked.append((i, piece))
        budget -= len(piece) + 1
    picked.sort()
    parts = ([f"[초록] {abs_txt}"] if abs_txt else []) + [p for _, p in picked]
    return "\n".join(parts)[:max_chars]
