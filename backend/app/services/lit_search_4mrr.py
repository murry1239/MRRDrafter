"""문헌검색기4MRR (LTR-ID 문헌검색기4MRR 브랜치 로직 통합) — MRRDrafter 내 유일한 AI 사용 구간.

특징:
1. [의심약물명(또는 성분명)] AND [이상사례명] 조합으로 문헌 검색 (PubMed · KoreaMed · RISS · 국회도서관).
2. AI는 검색된 공개 논문 제목/초록의 한글 번역·요약에만 사용하며, 환자 PII는 절대 AI로 전송하지 않음.
3. 검색 결과를 LTR-ID와 동일한 2시트 엑셀(.xlsx: '문헌정리' + '원문 초록', 번호 1..N)로 출력.
4. 사용자가 엑셀을 검토한 뒤 선택한 문헌 번호(예: "1, 3, 5-7")를 입력하면 해당 n편만 MRR 근거 문헌으로 반영.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any, Literal, Optional
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from lxml import html as lxml_html
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.schemas.assessment import PubMedArticle, PubMedSearchResult
from app.schemas.case import CaseRecord
from app.services.egress_guard import log_egress, validate_search_terms
from app.services.llm.base import BaseLLMProvider


MONTHS = {
    m: i
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
        1,
    )
}
MONTH_ABBR = {v: k for k, v in MONTHS.items()}
NO_ABSTRACT = "초록 확인 안됨"

SiteId = Literal["PubMed", "Consensus", "KoreaMed", "RISS", "국회도서관"]
SearchSource = Literal["pubmed", "consensus"]
AIMode = Literal["translate", "summary", "none"]

FILE_TAGS = {
    "PubMed": "Pubmed",
    "Consensus": "Consensus",
    "KoreaMed": "Koreamed",
    "RISS": "RISS",
    "국회도서관": "NAL",
}

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
CONSENSUS_SEARCH_URL = "https://api.consensus.app/v1/search"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MRRDrafter-4MRR/1.0"}


class ConsensusAPIError(Exception):
    """User-facing error raised when Consensus REST API fails (missing key, 401, 429, network)."""


_COMMON_TRANSLATE_PROMPT = """당신은 제약회사 의학부를 위한 의학 문헌 번역가입니다.
입력으로 논문 목록(JSON)을 받습니다. 각 논문마다 다음을 한국어로 작성하세요.

1. titleKo: 원문 논문명을 자연스러운 한국어 제목으로 번역 (약물명·질환명은 국내 표준 한글 표기).
2. studyType: 연구유형 한 가지. 예: 무작위 대조시험, 메타분석, 체계적 문헌고찰, 전향적 코호트, 후향적 코호트,
   환자-대조군 연구, 단면연구, 증례보고, 동물실험, 세포실험, 종설, 사설, 독자서신, 저자답변, 진료지침, 기타.
3. abstractKo: {abstract_rule}
   - 대상자 수, 용량, 수치(HR, OR, 95% CI, p값 등)와 약어는 원문 그대로 유지.
   - 원문에 없는 내용은 추가하지 말 것.
   - "abstract" 값에 글이 있으면 소제목이 없더라도 반드시 번역할 것.
     "abstract" 값이 빈 문자열("")일 때만 abstractKo를 "초록 확인 안됨"으로 쓰고, studyType은 제목으로 판단.

용어·표기 원칙:
   - 한국어(한글)로만 작성하고 일본어(가나)·한자는 쓰지 말 것.
   - 국내 의학 용어 사용: placebo=위약, double-blind=이중맹검, open-label=공개, randomized=무작위배정,
     efficacy=유효성, adverse event=이상사례, hazard ratio=위험비, odds ratio=교차비, confidence interval=신뢰구간.

출력은 설명 없이 반드시 JSON 객체로 출력합니다:
{{"items": [{{"id": "<입력 id>", "titleKo": "...", "studyType": "...", "abstractKo": "..."}}]}}"""

_TRANSLATE_RULE = """초록 전체를 빠짐없이 한국어로 번역 (요약·생략 금지). 의학 논문 문체(~하였다)로 번역.
   - 원문의 소제목(Background, Methods, Results, Conclusions 등)은 "배경:", "방법:", "결과:", "결론:"처럼
     한글 소제목으로 바꾸고 소제목마다 줄바꿈(\\n)."""

_SUMMARY_RULE = """초록을 한국어로 요약.
   - 원저: "목적: ...", "방법: ...", "결과: ...", "결론: ..." 줄로 구분 (줄바꿈 \\n).
   - 종설·사설 등: "주제: ...", "내용: ...", "결론: ..." 줄로 구분."""


def format_citation(authors: list[str], journal: str, bib: str) -> str:
    first = authors[0] if authors else ""
    if len(authors) > 1:
        lead = f"{first}, et al."
    else:
        lead = f"{first}." if first else ""
    j = journal.rstrip(".") + "." if journal else ""
    return " ".join(p for p in (lead, j, bib) if p)


def _split_csv_terms(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        out = []
        for item in raw:
            out.extend([t.strip() for t in str(item).split(",") if t.strip()])
        return out
    return [t.strip() for t in str(raw).split(",") if t.strip()]


def suggest_default_keywords_from_case(case: CaseRecord) -> tuple[list[str], list[str]]:
    """Derive default [의심약물명(또는 성분명)] and [이상사례명] from parsed CaseRecord (Zero-PII)."""
    drug_terms: list[str] = []
    for d in case.e2b.drugs:
        if d.g_k_1_characterization not in ("1", "3"):
            continue
        for sub in d.g_k_2_3_r_substances:
            if sub.substance_name and sub.substance_name.strip() not in drug_terms:
                drug_terms.append(sub.substance_name.strip())
        if not drug_terms and d.g_k_2_2_medicinal_product_name:
            drug_terms.append(d.g_k_2_2_medicinal_product_name.strip())

    ae_terms: list[str] = []
    for rx in case.e2b.reactions:
        cand = (
            rx.meddra.selected_pt_name
            or rx.term_en
            or rx.e_i_1_1a_verbatim_term
            or rx.term_ko
            or ""
        ).strip()
        if cand and cand not in ae_terms:
            ae_terms.append(cand)
    return drug_terms, ae_terms


# ---------------------------------------------------------------------------
# Query builders (exact mirror of LTR-ID 문헌검색기4MRR branch)
# ---------------------------------------------------------------------------
def build_pubmed_query(
    drug_terms: list[str],
    ae_terms: list[str],
    date_from: date,
    date_to: date,
    free_full_text: bool = True,
) -> str:
    def _or(ts: list[str]) -> str:
        return f"({ts[0]})" if len(ts) == 1 else "(" + " OR ".join(f"({t})" for t in ts) + ")"

    words = _or(drug_terms)
    if ae_terms:
        words = f"{words} AND {_or(ae_terms)}"
    q = (
        f'{words} AND ("{date_from:%Y/%m/%d}"[Date - Publication] : '
        f'"{date_to:%Y/%m/%d}"[Date - Publication])'
    )
    return q + (' AND "free full text"[Filter]' if free_full_text else "")


def build_koreamed_query(
    drug_terms: list[str],
    ae_terms: list[str],
    year_from: int,
    year_to: int,
) -> str:
    def _or(ts: list[str]) -> str:
        parts = [f'"{t}"[ALL]' if " " in t else f"{t}[ALL]" for t in ts]
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"

    q = _or(drug_terms)
    if ae_terms:
        q = f"{q} AND {_or(ae_terms)}"
    return f"{q} AND {year_from}:{year_to}[DPY]"


def build_riss_query(drug_terms: list[str], ae_terms: list[str], year_from: int, year_to: int) -> str:
    drug_q = " OR ".join(f"[전체] {t}" for t in drug_terms)
    if ae_terms:
        ae_q = " OR ".join(f"[전체] {t}" for t in ae_terms)
        return f"({drug_q}) AND ({ae_q}) · 국내학술논문 · 발행연도 {year_from}–{year_to}"
    return f"{drug_q} · 국내학술논문 · 발행연도 {year_from}–{year_to}"


# ---------------------------------------------------------------------------
# Site search implementations
# ---------------------------------------------------------------------------
def _xml_text(el: Optional[ET.Element]) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def _parse_month(val: str) -> Optional[int]:
    v = (val or "").strip()
    if v[:3] in MONTHS:
        return MONTHS[v[:3]]
    return int(v) if v.isdigit() and 1 <= int(v) <= 12 else None


async def search_pubmed_4mrr(
    drug_terms: list[str],
    ae_terms: list[str],
    date_from: date,
    date_to: date,
    *,
    free_full_text: bool = True,
    max_results: int = 50,
    ncbi_email: str = "mrrdrafter@example.com",
    ncbi_api_key: str = "",
) -> tuple[str, list[PubMedArticle]]:
    query = build_pubmed_query(drug_terms, ae_terms, date_from, date_to, free_full_text)
    params_base: dict[str, Any] = {"db": "pubmed", "tool": "MRRDrafter_4MRR", "email": ncbi_email}
    if ncbi_api_key:
        params_base["api_key"] = ncbi_api_key

    log_egress(
        "pubmed/eutils.ncbi.nlm.nih.gov",
        "pubmed_search",
        items=len(drug_terms) + len(ae_terms),
        chars=len(query),
        note="esearch+efetch",
    )

    async with httpx.AsyncClient(timeout=30.0, headers=HEADERS) as client:
        r_es = await client.get(
            f"{EUTILS}/esearch.fcgi",
            params={**params_base, "term": query, "retmode": "json", "retmax": min(max_results, 200)},
        )
        r_es.raise_for_status()
        es = r_es.json().get("esearchresult", {})
        id_list: list[str] = es.get("idlist") or []
        if not id_list:
            return query, []

        articles: list[PubMedArticle] = []
        for start in range(0, len(id_list), 100):
            if start > 0 and not ncbi_api_key:
                await asyncio.sleep(0.35)
            batch_ids = id_list[start : start + 100]
            r_ef = await client.get(
                f"{EUTILS}/efetch.fcgi",
                params={**params_base, "id": ",".join(batch_ids), "retmode": "xml"},
            )
            r_ef.raise_for_status()
            root = ET.fromstring(r_ef.content)
            for node in root.findall("PubmedArticle"):
                med = node.find("MedlineCitation")
                if med is None:
                    continue
                art = med.find("Article")
                if art is None:
                    continue
                pmid = _xml_text(med.find("PMID"))
                journal_el = art.find("Journal")
                issue = journal_el.find("JournalIssue") if journal_el is not None else None
                pub = issue.find("PubDate") if issue is not None else None
                year_s = _xml_text(pub.find("Year")) if pub is not None else ""
                month_s = _xml_text(pub.find("Month")) if pub is not None else ""
                day_s = _xml_text(pub.find("Day")) if pub is not None else ""
                if not year_s and pub is not None:
                    medline = _xml_text(pub.find("MedlineDate"))
                    year_s, month_s = medline[:4], medline[5:8]
                month_num = _parse_month(month_s)
                day_s = day_s.lstrip("0")
                date_txt = " ".join(
                    x for x in (year_s, MONTH_ABBR.get(month_num, month_s) if month_s else "", day_s) if x
                )
                vol = _xml_text(issue.find("Volume")) if issue is not None else ""
                iss = _xml_text(issue.find("Issue")) if issue is not None else ""
                pages = _xml_text(art.find("./Pagination/MedlinePgn")) or _xml_text(
                    art.find("./Pagination/StartPage")
                )
                bib = date_txt
                if vol or iss or pages:
                    bib += f";{vol}{f'({iss})' if iss else ''}{f':{pages}' if pages else ''}"
                if bib:
                    bib += "."
                authors: list[str] = []
                for au in art.findall("./AuthorList/Author"):
                    nm = f"{_xml_text(au.find('LastName'))} {_xml_text(au.find('Initials'))}".strip()
                    authors.append(nm or _xml_text(au.find("CollectiveName")))
                authors = [a for a in authors if a]
                j_name = (
                    (_xml_text(journal_el.find("ISOAbbreviation")) or _xml_text(journal_el.find("Title"))).rstrip(".")
                    if journal_el is not None
                    else ""
                )
                abs_parts = []
                for ab in art.findall("./Abstract/AbstractText"):
                    body = _xml_text(ab)
                    if body:
                        lbl = ab.get("Label")
                        abs_parts.append(f"{lbl.capitalize()}: {body}" if lbl else body)
                ids = {a.get("IdType"): _xml_text(a) for a in node.findall("./PubmedData/ArticleIdList/ArticleId")}
                pmc = ids.get("pmc", "")
                remark = f"무료 원문(PMC): https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/" if pmc else ""
                keywords = "; ".join(_xml_text(k) for k in med.findall("./KeywordList/Keyword"))
                articles.append(
                    PubMedArticle(
                        source="PubMed",
                        pmid=pmid,
                        title=_xml_text(art.find("ArticleTitle")),
                        authors=authors,
                        journal=j_name,
                        pub_year=year_s,
                        pub_month=month_num,
                        bib=bib,
                        citation=format_citation(authors, j_name, bib),
                        doi=ids.get("doi") or None,
                        pubmed_url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        abstract="\n".join(abs_parts),
                        keywords=keywords,
                        remark=remark,
                        selected_for_mrr=False,
                    )
                )
    return query, articles


async def search_koreamed_4mrr(
    drug_terms: list[str],
    ae_terms: list[str],
    year_from: int,
    year_to: int,
    *,
    max_results: int = 50,
) -> tuple[str, list[PubMedArticle]]:
    query = build_koreamed_query(drug_terms, ae_terms, year_from, year_to)
    url = "https://koreamed.org/SearchBasic.php"

    def _clean(t: str) -> str:
        return re.sub(r"\s+", " ", t or "").strip()

    async with httpx.AsyncClient(timeout=45.0, headers=HEADERS) as client:
        r0 = await client.get(url, params={"QY": query})
        r0.raise_for_status()
        root0 = lxml_html.fromstring(r0.content)
        val = root0.xpath('//input[@name="s_totalRecord"]/@value')
        total = int(val[0]) if val and val[0].strip().isdigit() else 0
        if total == 0:
            return query, []

        articles: list[PubMedArticle] = []
        limit = min(total, max_results)
        page_size = min(100, limit)
        last_page = -(-limit // page_size)
        for page in range(1, last_page + 1):
            r = await client.post(
                url,
                data={
                    "search_type": "page_search",
                    "sub_query_search": query,
                    "s_totalRecord": str(total),
                    "s_query_searc_view": query,
                    "s_display_type": "abstract",
                    "s_num_per_page": str(page_size),
                    "s_display_sort": "1",
                    "s_direct_page": str(page),
                },
            )
            r.raise_for_status()
            root = lxml_html.fromstring(r.content)
            for item in root.xpath('//dl[@class="resultItem"]'):
                t_nodes = item.xpath('.//a[@class="title"]')
                if not t_nodes:
                    continue
                t_node = t_nodes[0]
                m_rid = re.search(r"RID=(\d+)", t_node.get("href") or "")
                kmid = m_rid.group(1) if m_rid else str(len(articles) + 1)
                dt = item.xpath("./dt")[0]
                j_node = dt.xpath('.//a[starts-with(@href,"/volumes/")]')
                journal = _clean(j_node[0].text_content()).rstrip(".") if j_node else ""
                doi_node = dt.xpath('.//a[contains(@href,"doi.org")]')
                doi = _clean(doi_node[0].text_content()).rstrip(".") if doi_node else ""
                dt_text = _clean(dt.text_content())
                rest = dt_text.split(journal + ".", 1)[1] if journal and journal + "." in dt_text else dt_text
                if doi:
                    rest = rest.replace(doi + ".", "").replace(doi, "")
                bib = _clean(rest)
                ym = re.search(r"((?:19|20)\d{2}\b.*)", bib)
                bib = ym.group(1) if ym else bib
                if bib and not bib.endswith("."):
                    bib += "."
                y_m = re.match(r"((?:19|20)\d{2})(?: ([A-Z][a-z]{2}))?", bib)
                year_s = y_m.group(1) if y_m else ""
                month_num = MONTHS.get(y_m.group(2)) if y_m and y_m.group(2) else None
                au_node = item.xpath('.//ul[@class="authorsList"]')
                authors = [a.strip() for a in _clean(au_node[0].text_content()).split(",") if a.strip()] if au_node else []
                abs_blocks = [_clean(dd.text_content()) for dd in item.xpath('.//div[@class="abstract"]//dd')]
                articles.append(
                    PubMedArticle(
                        source="KoreaMed",
                        pmid=f"KM-{kmid}",
                        title=_clean(t_node.text_content()),
                        authors=authors,
                        journal=journal,
                        pub_year=year_s,
                        pub_month=month_num,
                        bib=bib,
                        citation=format_citation(authors, journal, bib),
                        doi=doi or None,
                        pubmed_url=f"{url}?RID={kmid}",
                        abstract="\n".join(b for b in abs_blocks if b),
                        selected_for_mrr=False,
                    )
                )
                if len(articles) >= limit:
                    break
    return query, articles


async def search_riss_4mrr(
    drug_terms: list[str],
    ae_terms: list[str],
    year_from: int,
    year_to: int,
    *,
    max_results: int = 30,
) -> tuple[str, list[PubMedArticle]]:
    query_desc = build_riss_query(drug_terms, ae_terms, year_from, year_to)
    combined = [f"{d} {a}".strip() for d in drug_terms for a in ae_terms] if ae_terms else list(drug_terms)
    search_url = "https://www.riss.kr/search/Search.do"
    base = "https://www.riss.kr"

    def _plain(text: str) -> str:
        t = re.sub(r"<(script|style)\b.*?</\1>", " ", text or "", flags=re.S | re.I)
        t = re.sub(r"<br\s*/?>", "\n", t, flags=re.I)
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
        return "\n".join(" ".join(ln.split()) for ln in t.split("\n") if ln.strip())

    found_map: dict[str, PubMedArticle] = {}
    async with httpx.AsyncClient(timeout=45.0, headers=HEADERS) as client:
        for term in combined:
            r = await client.get(
                search_url,
                params={
                    "isDetailSearch": "Y",
                    "searchGubun": "true",
                    "colName": "re_a_kor",
                    "queryText": f"znAll,{term}",
                    "p_year1": str(year_from),
                    "p_year2": str(year_to),
                    "pageScale": str(min(max_results, 100)),
                    "iStartCount": "0",
                    "pageNumber": "1",
                },
            )
            r.raise_for_status()
            for part in r.text.split('<div class="cont ml60">')[1:]:
                part = part.split('<div class="simple"', 1)[0]
                tm = re.search(r'<p class="title"><a href="([^"]+)"[^>]*>(.*?)</a></p>', part, re.S)
                if not tm:
                    continue
                link = urljoin(base, html.unescape(tm.group(1)))
                cno = parse_qs(urlparse(link).query).get("control_no", [""])[0] or str(len(found_map) + 1)
                if cno in found_map:
                    continue
                etc = re.search(r'<p class="etc">(.*?)</p>', part, re.S)
                spans = [" ".join(_plain(s).split()) for s in re.findall(r"<span[^>]*>(.*?)</span>", etc.group(1), re.S)] if etc else []
                year_s = next((s for s in spans if re.fullmatch(r"(19|20)\d{2}", s)), "")
                authors = [spans[0]] if spans else []
                journal = spans[2] if len(spans) > 2 else ""
                ab = re.search(r'<p class="preAbstract">(.*?)</p>', part, re.S)
                bib = f"{year_s}." if year_s else ""
                found_map[cno] = PubMedArticle(
                    source="RISS",
                    pmid=f"RISS-{cno}",
                    title=" ".join(_plain(tm.group(2)).split()),
                    authors=authors,
                    journal=journal,
                    pub_year=year_s,
                    bib=bib,
                    citation=format_citation(authors, journal, bib),
                    pubmed_url=link,
                    abstract=_plain(ab.group(1)) if ab else "",
                    selected_for_mrr=False,
                )
                if len(found_map) >= max_results:
                    break
    return query_desc, list(found_map.values())


def build_consensus_query(drug_terms: list[str], ae_terms: list[str]) -> str:
    """Build non-PII medical keyword query for Consensus REST API ([의심약물명 + 이상사례명])."""
    parts = [p for p in [" ".join(drug_terms).strip(), " ".join(ae_terms).strip()] if p]
    return " ".join(parts).strip()


def _clean_doi(raw: Any) -> Optional[str]:
    if not raw:
        return None
    s = str(raw).strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    return s.strip() or None


def _parse_consensus_authors(raw_authors: Any) -> list[str]:
    if not raw_authors:
        return []
    if isinstance(raw_authors, str):
        return [a.strip() for a in raw_authors.split(",") if a.strip()]
    out: list[str] = []
    if isinstance(raw_authors, list):
        for a in raw_authors:
            if isinstance(a, str) and a.strip():
                out.append(a.strip())
            elif isinstance(a, dict):
                name = (
                    a.get("name")
                    or a.get("full_name")
                    or " ".join(x for x in [str(a.get("first_name") or "").strip(), str(a.get("last_name") or "").strip()] if x)
                )
                if name and str(name).strip():
                    out.append(str(name).strip())
    return out


def _extract_consensus_text(item: dict[str, Any]) -> str:
    """Defensively assemble abstract / key takeaway / full-text excerpts from a Consensus search result."""
    abstract = str(item.get("abstract") or "").strip()
    takeaway = str(
        item.get("takeaway")
        or item.get("display_text")
        or item.get("claim")
        or item.get("summary")
        or ""
    ).strip()

    chunks_raw = item.get("full_text_chunks") or item.get("excerpts") or []
    chunk_lines: list[str] = []
    if isinstance(chunks_raw, list):
        for ch in chunks_raw:
            if isinstance(ch, str) and ch.strip():
                chunk_lines.append(ch.strip())
            elif isinstance(ch, dict):
                sec = str(ch.get("section") or ch.get("heading") or "").strip()
                txt = str(ch.get("text") or ch.get("content") or ch.get("passage") or "").strip()
                if txt:
                    chunk_lines.append(f"[{sec}] {txt}" if sec else txt)

    parts: list[str] = []
    if takeaway and takeaway.lower() not in abstract.lower():
        parts.append(f"Key Takeaway: {takeaway}")
    if abstract:
        parts.append(abstract)
    if chunk_lines:
        parts.append("\n".join(chunk_lines))
    return "\n\n".join(parts).strip()


def _parse_consensus_item(item: dict[str, Any], index: int) -> PubMedArticle:
    title = str(item.get("title") or item.get("paper_title") or "(제목 없음)").strip()
    authors = _parse_consensus_authors(item.get("authors"))

    journal_raw = item.get("journal_name") or item.get("journal") or item.get("venue") or ""
    if isinstance(journal_raw, dict):
        journal = str(journal_raw.get("name") or journal_raw.get("title") or "").strip()
    else:
        journal = str(journal_raw).strip()

    year_raw = item.get("publish_year") or item.get("year") or item.get("publication_year") or ""
    year_s = str(int(year_raw)) if isinstance(year_raw, (int, float)) and int(year_raw) > 0 else re.sub(r"\D", "", str(year_raw))[:4]
    month_raw = item.get("publish_month") or item.get("month")
    month_num = _parse_month(str(month_raw)) if month_raw is not None else None

    doi = _clean_doi(item.get("doi"))
    raw_pmid = str(item.get("pmid") or "").strip()
    paper_id = str(item.get("paper_id") or item.get("id") or "").strip()
    identifier = raw_pmid or (f"CONS-{paper_id}" if paper_id else f"CONS-{index}")

    url = str(
        item.get("url")
        or item.get("consensus_url")
        or item.get("paper_url")
        or (f"https://doi.org/{doi}" if doi else "")
    ).strip()

    study_type = str(item.get("study_type") or item.get("study_design") or "").strip() or None
    bib_parts = [year_s]
    if month_num and month_num in MONTH_ABBR:
        bib_parts.append(MONTH_ABBR[month_num])
    bib = (" ".join(p for p in bib_parts if p) + ".") if any(bib_parts) else ""

    remarks: list[str] = ["Consensus REST API"]
    cites = item.get("citation_count")
    if isinstance(cites, int):
        remarks.append(f"인용수: {cites}회")

    abstract_en = _extract_consensus_text(item)
    return PubMedArticle(
        number=index,
        source="Consensus",
        pmid=identifier,
        title=title,
        authors=authors,
        journal=journal.rstrip("."),
        pub_year=year_s,
        pub_month=month_num,
        bib=bib,
        citation=format_citation(authors, journal.rstrip("."), bib),
        doi=doi,
        pubmed_url=url,
        abstract=abstract_en,
        study_type=study_type,
        remark=" · ".join(remarks),
        selected_for_mrr=False,
    )


async def search_consensus_4mrr(
    drug_terms: list[str],
    ae_terms: list[str],
    date_from: Optional[date],
    date_to: Optional[date],
    *,
    consensus_api_key: str,
    max_results: int = 20,
) -> tuple[str, list[PubMedArticle]]:
    """Search official Consensus REST API (GET https://api.consensus.app/v1/search) using non-PII keywords only."""
    api_key = (consensus_api_key or "").strip()
    if not api_key:
        raise ConsensusAPIError(
            "CONSENSUS_API_KEY가 설정되지 않았습니다. 화면의 Consensus API Key 입력란에 키를 입력하거나 프로젝트 폴더의 .env 파일에 CONSENSUS_API_KEY를 입력한 뒤 다시 검색해 주세요."
        )

    query = build_consensus_query(drug_terms, ae_terms)
    params: dict[str, Any] = {
        "query": query,
        "page_size": max(1, min(max_results, 50)),
    }
    if date_from:
        params["year_min"] = date_from.year
    if date_to:
        params["year_max"] = date_to.year

    headers = {
        "x-api-key": api_key,
        "Accept": "application/json",
        "User-Agent": HEADERS["User-Agent"],
    }

    log_egress(
        "consensus/api.consensus.app",
        "consensus_search",
        items=len(drug_terms) + len(ae_terms),
        chars=len(query),
        note="v1/search",
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(CONSENSUS_SEARCH_URL, headers=headers, params=params)
    except httpx.TimeoutException as exc:
        raise ConsensusAPIError(
            "Consensus API 응답 시간이 초과되었습니다. 잠시 후 다시 시도하거나 PubMed 검색을 이용해 주세요."
        ) from exc
    except httpx.RequestError as exc:
        raise ConsensusAPIError(
            f"Consensus API 네트워크 연결에 실패했습니다. 인터넷 연결 또는 사내 방화벽/프록시 설정을 확인해 주세요. ({type(exc).__name__})"
        ) from exc

    if resp.status_code in (401, 403):
        raise ConsensusAPIError(
            f"Consensus API 인증에 실패했습니다 (HTTP {resp.status_code}). 입력한 Consensus API Key 또는 .env 파일의 CONSENSUS_API_KEY가 올바른지 확인해 주세요."
        )
    if resp.status_code == 429:
        raise ConsensusAPIError(
            "Consensus API 호출 한도(월간/분당 제한)를 초과했습니다 (HTTP 429). 한도 초기화 후 다시 시도하거나 PubMed 검색을 이용해 주세요."
        )
    if resp.status_code >= 400:
        detail = ""
        try:
            err_json = resp.json()
            detail = str(err_json.get("detail") or err_json.get("message") or err_json.get("error") or "")
        except Exception:
            detail = resp.text[:200]
        raise ConsensusAPIError(
            f"Consensus API 요청이 실패했습니다 (HTTP {resp.status_code}){(': ' + detail) if detail else ''}."
        )

    try:
        data = resp.json()
    except Exception as exc:
        raise ConsensusAPIError("Consensus API 응답 JSON을 해석하지 못했습니다.") from exc

    raw_results = data.get("results")
    if not isinstance(raw_results, list):
        raw_results = data.get("papers") if isinstance(data.get("papers"), list) else []

    articles: list[PubMedArticle] = []
    for idx, item in enumerate(raw_results[:max_results], start=1):
        if isinstance(item, dict):
            articles.append(_parse_consensus_item(item, idx))

    query_display = query
    if date_from or date_to:
        query_display += f" (year: {date_from.year if date_from else ''}~{date_to.year if date_to else ''})"
    return query_display, articles


# ---------------------------------------------------------------------------
# AI Translation / Summarization (ONLY AI call in the entire MRRDrafter app!)
# ---------------------------------------------------------------------------
async def translate_articles_with_ai(
    articles: list[PubMedArticle],
    llm: BaseLLMProvider,
    mode: AIMode = "translate",
) -> tuple[int, Optional[str]]:
    """Translate or summarize ONLY public literature titles/abstracts via user's AI provider (Zero-PII)."""
    if mode == "none" or not articles or llm.provider_name == "mock":
        return 0, None

    rule = _TRANSLATE_RULE if mode == "translate" else _SUMMARY_RULE
    sys_prompt = _COMMON_TRANSLATE_PROMPT.format(abstract_rule=rule)
    translated_count = 0
    error_note: Optional[str] = None

    batch_size = 8
    by_id = {a.pmid: a for a in articles}
    for i in range(0, len(articles), batch_size):
        batch = articles[i : i + batch_size]
        payload = [
            {"id": a.pmid, "title": a.title, "abstract": a.abstract, "keywords": a.keywords}
            for a in batch
        ]
        body = json.dumps(payload, ensure_ascii=False)
        log_egress(f"{llm.provider_name}/{llm.model_name}", "lit_4mrr_translate", items=len(batch), chars=len(body))
        try:
            raw = await llm.generate_json(
                sys_prompt,
                body,
                task_name="lit_4mrr_translate",
            )
            items = raw.get("items") if isinstance(raw, dict) else None
            if items is None and isinstance(raw, dict) and isinstance(raw.get("data"), list):
                items = raw["data"]
            for row in items or []:
                if not isinstance(row, dict):
                    continue
                art = by_id.get(str(row.get("id") or "").strip())
                if not art:
                    continue
                if row.get("titleKo"):
                    art.title_ko = str(row["titleKo"]).strip()
                if row.get("studyType") and not art.study_type:
                    art.study_type = str(row["studyType"]).strip()
                if row.get("abstractKo"):
                    art.abstract_ko = str(row["abstractKo"]).strip()
                if not art.abstract.strip() and not art.abstract_ko:
                    art.abstract_ko = NO_ABSTRACT
                translated_count += 1
        except Exception as exc:
            error_note = f"AI 번역 일부 오류 ({llm.provider_name}/{llm.model_name}): {exc}"
    return translated_count, error_note


def sort_and_number_articles(articles: list[PubMedArticle], *, preserve_order: bool = False) -> list[PubMedArticle]:
    """Sort newest-first (for PubMed/KoreaMed/RISS) or preserve relevance order (for Consensus) and assign 1..N."""
    ordered = (
        list(articles)
        if preserve_order
        else sorted(
            articles,
            key=lambda a: (-(int(a.pub_year) if (a.pub_year or "").isdigit() else 0), -(a.pub_month or 0), a.pmid),
        )
    )
    for idx, a in enumerate(ordered, start=1):
        a.number = idx
        if not a.citation:
            a.citation = format_citation(a.authors, a.journal, a.bib or (f"{a.pub_year}." if a.pub_year else ""))
    return ordered


async def run_literature_search_4mrr(
    case: CaseRecord,
    *,
    search_source: Optional[SearchSource] = None,
    site: SiteId = "PubMed",
    drug_terms: list[str] | str | None = None,
    ae_terms: list[str] | str | None = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    free_full_text: bool = True,
    max_results: int = 30,
    ai_mode: AIMode = "translate",
    llm: Optional[BaseLLMProvider] = None,
    ncbi_email: str = "mrrdrafter@example.com",
    ncbi_api_key: str = "",
    consensus_api_key: str = "",
) -> PubMedSearchResult:
    """Execute 문헌검색기4MRR single-source search (PubMed OR Consensus) + optional AI Korean translation (Zero-PII)."""
    default_drugs, default_aes = suggest_default_keywords_from_case(case)
    drugs = validate_search_terms(_split_csv_terms(drug_terms) or default_drugs, case_id=case.case_id, case=case)
    aes = validate_search_terms(_split_csv_terms(ae_terms) or default_aes, case_id=case.case_id, case=case)
    if not drugs:
        raise ValueError("의심약물명(또는 성분명)을 입력해 주세요.")

    # Resolve exclusive single-source branch (strictly whitelisted official APIs: PubMed OR Consensus)
    resolved_source: SearchSource = (
        search_source
        if search_source in ("pubmed", "consensus")
        else ("consensus" if site == "Consensus" else "pubmed")
    )
    if resolved_source == "pubmed" and site not in ("PubMed", "Consensus"):
        raise ValueError(
            f"외부 전송 정책에 따라 '{site}' 스크래핑 경로는 비활성화되었습니다. 공식 API(PubMed 또는 Consensus)만 선택해 주세요."
        )
    effective_site: SiteId = "Consensus" if resolved_source == "consensus" else "PubMed"

    today = date.today()
    d_to = date_to or today
    d_from = date_from or date(d_to.year - 5, 1, 1)
    searched_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # STRICT SINGLE-SOURCE BRANCHING: never calls both PubMed and Consensus
    if resolved_source == "consensus":
        query, articles = await search_consensus_4mrr(
            drugs,
            aes,
            d_from,
            d_to,
            consensus_api_key=consensus_api_key,
            max_results=max_results,
        )
        articles = sort_and_number_articles(articles, preserve_order=True)
        source_status: Literal["live_pubmed", "live_consensus", "not_searched", "api_error"] = "live_consensus"
    else:
        query, articles = await search_pubmed_4mrr(
            drugs,
            aes,
            d_from,
            d_to,
            free_full_text=free_full_text,
            max_results=max_results,
            ncbi_email=ncbi_email,
            ncbi_api_key=ncbi_api_key,
        )
        articles = sort_and_number_articles(articles, preserve_order=False)
        source_status = "live_pubmed"

    ai_model_used: Optional[str] = None
    ai_error: Optional[str] = None
    if ai_mode != "none" and llm is not None and llm.provider_name != "mock" and articles:
        _, ai_error = await translate_articles_with_ai(articles, llm, mode=ai_mode)
        ai_model_used = f"{llm.provider_name} · {llm.model_name}"

    return PubMedSearchResult(
        search_source=resolved_source,
        site=effective_site,
        drug_terms=drugs,
        ae_terms=aes,
        date_from=d_from.strftime("%Y-%m-%d"),
        date_to=d_to.strftime("%Y-%m-%d"),
        ai_mode=ai_mode if ai_model_used else "none",
        ai_model_used=ai_model_used,
        selected_numbers=[],
        queries_used=[query],
        searched_at=searched_at,
        source_status=source_status,
        error_message=ai_error,
        articles=articles,
    )


# ---------------------------------------------------------------------------
# Selection number parsing & application
# ---------------------------------------------------------------------------
def parse_selection_numbers(raw: str | list[int] | None, max_num: int) -> list[int]:
    """Parse user-entered article numbers like `'1, 3, 5-7'` or `[1, 3, 5]` -> sorted valid 1-based list."""
    if raw is None:
        return []
    if isinstance(raw, list):
        nums = {int(x) for x in raw if str(x).isdigit() and 1 <= int(x) <= max_num}
        return sorted(nums)

    text = str(raw).strip()
    if not text:
        return []
    selected: set[int] = set()
    for token in re.split(r"[,;\s]+", text):
        token = token.strip()
        if not token:
            continue
        m_range = re.match(r"^(\d+)\s*[-~]\s*(\d+)$", token)
        if m_range:
            lo, hi = int(m_range.group(1)), int(m_range.group(2))
            if lo > hi:
                lo, hi = hi, lo
            for n in range(lo, hi + 1):
                if 1 <= n <= max_num:
                    selected.add(n)
        elif token.isdigit():
            n = int(token)
            if 1 <= n <= max_num:
                selected.add(n)
    return sorted(selected)


def apply_selected_article_numbers(case: CaseRecord, numbers_input: str | list[int]) -> list[int]:
    """Mark ONLY the user-chosen article numbers as `selected_for_mrr=True` and refresh MRR bullets."""
    articles = case.medical_assessment.pubmed.articles
    # Ensure 1..N numbering exists
    for idx, a in enumerate(articles, start=1):
        if a.number is None:
            a.number = idx

    chosen = parse_selection_numbers(numbers_input, len(articles))
    chosen_set = set(chosen)
    if set(case.medical_assessment.pubmed.selected_numbers or []) != chosen_set:
        # 선택 문헌이 바뀌면 이전 선택 기준으로 작성된 [문헌조사] 초안은 무효 → 재작성 유도
        case.medical_assessment.literature_survey_text = ""
        case.medical_assessment.literature_survey_warnings = []

    selected_pmids: list[str] = []
    bullets: list[str] = []
    for a in articles:
        is_sel = (a.number in chosen_set)
        a.selected_for_mrr = is_sel
        if is_sel:
            selected_pmids.append(a.pmid)
            cite = a.citation or format_citation(a.authors, a.journal, a.pub_year)
            title_disp = a.title_ko or a.title
            bullets.append(f"[#{a.number} · {a.source} {a.pmid}] {title_disp} — {cite}")

    case.medical_assessment.pubmed.selected_numbers = chosen
    case.medical_assessment.relatedness.supporting_pmids = selected_pmids
    case.medical_assessment.expectedness.supporting_pmids = selected_pmids
    case.medical_assessment.literature_summary_bullets = bullets
    return chosen


# ---------------------------------------------------------------------------
# Excel Export (exact LTR-ID 2-sheet format: '문헌정리' + '원문 초록')
# ---------------------------------------------------------------------------
def _excel_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    cleaned = ILLEGAL_CHARACTERS_RE.sub("", value)
    return cleaned if len(cleaned) <= 32_000 else cleaned[:32_000] + " …(이하 생략)"


def build_literature_excel_filename(case: CaseRecord) -> str:
    pm = case.medical_assessment.pubmed
    drug = pm.drug_terms[0] if pm.drug_terms else "drug"
    ae = pm.ae_terms[0] if pm.ae_terms else "ae"
    pair = re.sub(r'[\\/:*?"<>|]', "_", f"{drug}_{ae}").strip("_")
    tag = FILE_TAGS.get(pm.site, "Pubmed")
    today = date.today()
    count = len(pm.articles)
    if pm.date_from and pm.date_to:
        d1 = pm.date_from[2:].replace("-", ".")
        d2 = pm.date_to[2:].replace("-", ".")
        return f"{pair}({d1}-{d2})_{tag}_{today:%y%m%d}_{count}.xlsx"
    return f"{pair}_{tag}_{today:%y%m%d}_{count}.xlsx"


def build_literature_excel_bytes(case: CaseRecord) -> tuple[bytes, str]:
    """Generate LTR-ID-compatible 2-sheet Excel workbook ('문헌정리', '원문 초록') with 번호 1..N."""
    pm = case.medical_assessment.pubmed
    articles = pm.articles
    for idx, a in enumerate(articles, start=1):
        if a.number is None:
            a.number = idx

    site = pm.site or "PubMed"
    pair_name = " + ".join(
        x for x in [", ".join(pm.drug_terms), ", ".join(pm.ae_terms)] if x
    ) or case.case_id
    query = pm.queries_used[0] if pm.queries_used else ""
    today = date.today()

    font_name = "Malgun Gothic"
    navy = "214E76"
    header_fill = PatternFill("solid", fgColor=navy)
    thin = Side(style="thin", color="CBD5E1")
    wrap_top = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()
    ws = wb.active
    ws.title = "문헌정리"
    ws.sheet_view.showGridLines = False

    years = Counter(int(a.pub_year) for a in articles if (a.pub_year or "").isdigit())
    year_summary = " · ".join(f"{y}년 {years[y]}건" for y in sorted(years.keys())) or "0건"
    ai_note = (
        f"[문헌검색기4MRR] AI({pm.ai_model_used}) 한글 {'번역' if pm.ai_mode == 'translate' else '요약'} 포함 — 원문 대조 확인 필요."
        if pm.ai_model_used
        else "[문헌검색기4MRR] AI 번역 미적용 (원문만 수록)."
    )
    info_rows = [
        (f"{pair_name} 문헌정리 (문헌검색기4MRR)", Font(name=font_name, size=14, bold=True, color=navy)),
        (f"{site} 검색 · 기간 {pm.date_from or '-'} ~ {pm.date_to or '-'} · 총 {len(articles)}건 ({year_summary})", None),
        (f"검색일: {today:%Y년 %m월 %d일}    검색식: {query}", None),
        (ai_note, None),
    ]
    for i, (text, fnt) in enumerate(info_rows, 1):
        cell = ws.cell(row=i, column=1, value=_excel_safe(text))
        cell.font = fnt or Font(name=font_name, size=10, color="475569")

    abs_header = "초록 요약 (한글)" if pm.ai_mode == "summary" else "초록 (한글 번역)"
    titles = [
        "번호", "출판연도", "출판월", "논문명 (원문)", "논문명 (한글)", "서지정보",
        abs_header, "연구유형", "DOI", f"{site} ID", "출처", "비고",
    ]
    widths = [6, 9, 7, 50, 36, 42, 80, 14, 26, 16, 11, 36]
    head = 6
    for col, (t, w) in enumerate(zip(titles, widths), 1):
        c = ws.cell(row=head, column=col, value=t)
        c.font = Font(name=font_name, bold=True, color="FFFFFF", size=10)
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = w

    for a in articles:
        r = head + (a.number or 1)
        year_val = int(a.pub_year) if (a.pub_year or "").isdigit() else a.pub_year
        abs_ko = a.abstract_ko or ("" if a.abstract.strip() else NO_ABSTRACT)
        cite = a.citation or format_citation(a.authors, a.journal, a.bib or (f"{a.pub_year}." if a.pub_year else ""))
        remark_parts = [a.remark]
        if pm.ai_model_used and a.abstract_ko:
            remark_parts.append(f"번역: {pm.ai_model_used}")
        if a.selected_for_mrr:
            remark_parts.append("MRR 선택됨")
        values = [
            a.number, year_val, a.pub_month, a.title, a.title_ko or "", cite,
            abs_ko, a.study_type or "", a.doi or "", a.pmid, a.source or site,
            " · ".join(p for p in remark_parts if p),
        ]
        for col, v in enumerate(values, 1):
            c = ws.cell(row=r, column=col, value=_excel_safe(v))
            c.font = Font(name=font_name, size=10)
            c.alignment = wrap_top
            c.border = Border(bottom=thin)
        for col in (1, 2, 3, 10):
            ws.cell(row=r, column=col).alignment = Alignment(horizontal="center", vertical="top")
        if a.pubmed_url:
            link = ws.cell(row=r, column=11)
            link.hyperlink = a.pubmed_url
            link.font = Font(name=font_name, size=10, color="0563C1", underline="single")
        if a.doi:
            ws.cell(row=r, column=9).hyperlink = f"https://doi.org/{a.doi}"

    ws.freeze_panes = ws.cell(row=head + 1, column=5)
    ws.auto_filter.ref = f"A{head}:{get_column_letter(len(titles))}{head + len(articles)}"

    ws2 = wb.create_sheet("원문 초록")
    titles2 = ["번호", f"{site} ID", "논문명 (원문)", "저자", "서지정보", "초록 원문", "키워드"]
    widths2 = [6, 14, 50, 30, 42, 100, 30]
    for col, (t, w) in enumerate(zip(titles2, widths2), 1):
        c = ws2.cell(row=1, column=col, value=t)
        c.font = Font(name=font_name, bold=True, color="FFFFFF", size=10)
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws2.column_dimensions[get_column_letter(col)].width = w
    for a in articles:
        r = (a.number or 1) + 1
        cite = a.citation or format_citation(a.authors, a.journal, a.bib or a.pub_year)
        vals2 = [a.number, a.pmid, a.title, ", ".join(a.authors), cite, a.abstract or "(초록 없음)", a.keywords]
        for col, v in enumerate(vals2, 1):
            c = ws2.cell(row=r, column=col, value=_excel_safe(v))
            c.font = Font(name=font_name, size=10)
            c.alignment = wrap_top
            c.border = Border(bottom=thin)
    ws2.freeze_panes = "C2"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue(), build_literature_excel_filename(case)
