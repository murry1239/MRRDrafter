"""Async NCBI PubMed E-utilities client (esearch + efetch XML parser).

Strict integrity guarantee:
Only real PubMed records returned by NCBI E-utilities are emitted.
No PMID, citation, or abstract content is ever fabricated.
"""

from __future__ import annotations

import asyncio
from typing import Optional

import httpx
from lxml import etree

from app.config import Settings, get_settings
from app.schemas.assessment import PubMedArticle
from app.schemas.e2b_r3 import E2BR3Data


ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def build_pubmed_queries(e2b: E2BR3Data, custom_query: Optional[str] = None) -> list[str]:
    """Construct targeted PubMed search queries from suspect drug active substances and AE terms."""
    if custom_query and custom_query.strip():
        return [custom_query.strip()]

    drug_terms: list[str] = []
    for drug in e2b.drugs:
        if drug.g_k_1_characterization not in ("1", "3"):
            continue
        substances = [s.substance_name.strip() for s in drug.g_k_2_3_r_substances if s.substance_name and s.substance_name.strip()]
        if substances:
            drug_terms.extend(substances)
        elif drug.g_k_2_2_medicinal_product_name and drug.g_k_2_2_medicinal_product_name.strip():
            drug_terms.append(drug.g_k_2_2_medicinal_product_name.strip())

    ae_terms: list[str] = []
    for rx in e2b.reactions:
        if rx.meddra.selected_pt_name and rx.meddra.selected_pt_name.strip():
            ae_terms.append(rx.meddra.selected_pt_name.strip())
        elif rx.term_en and rx.term_en.strip():
            ae_terms.append(rx.term_en.strip())
        elif rx.e_i_1_1a_verbatim_term and rx.e_i_1_1a_verbatim_term.strip():
            base_term = rx.e_i_1_1a_verbatim_term.split("(")[0].split("[[")[0].strip()
            if base_term:
                ae_terms.append(base_term)

    mh_terms: list[str] = []
    for mh in e2b.patient.d_7_1_r_medical_history:
        if mh.condition_en and mh.condition_en.strip():
            mh_terms.append(mh.condition_en.strip())
        elif mh.meddra_pt_name and mh.meddra_pt_name.strip():
            mh_terms.append(mh.meddra_pt_name.strip())

    # Deduplicate preserving order
    unique_drugs = list(dict.fromkeys(drug_terms))[:3]
    unique_aes = list(dict.fromkeys(ae_terms))[:3]
    unique_mhs = list(dict.fromkeys(mh_terms))[:3]

    queries: list[str] = []
    if unique_drugs and unique_aes:
        drug_clause = " OR ".join(f'"{d}"[Title/Abstract]' for d in unique_drugs)
        ae_clause = " OR ".join(f'"{a}"[Title/Abstract]' for a in unique_aes)
        queries.append(f"({drug_clause}) AND ({ae_clause}) AND hasabstract[text]")
    if unique_aes and unique_mhs:
        ae_clause = " OR ".join(f'"{a}"[Title/Abstract]' for a in unique_aes)
        mh_clause = " OR ".join(f'"{m}"[Title/Abstract]' for m in unique_mhs[:2])
        queries.append(f"({ae_clause}) AND ({mh_clause}) AND (differential OR risk OR adverse OR safety) AND hasabstract[text]")
    if unique_drugs and unique_aes:
        broad_drug = " OR ".join(f'"{d}"' for d in unique_drugs)
        broad_ae = " OR ".join(f'"{a}"' for a in unique_aes)
        queries.append(f"({broad_drug}) AND ({broad_ae}) AND (adverse OR safety OR case) AND hasabstract[text]")
    elif unique_drugs:
        drug_clause = " OR ".join(f'"{d}"[Title/Abstract]' for d in unique_drugs)
        queries.append(f"({drug_clause}) AND (adverse event[Title/Abstract] OR toxicity[Title/Abstract]) AND hasabstract[text]")

    return queries


def _text_of(elem: etree._Element | None) -> str:
    if elem is None:
        return ""
    return " ".join("".join(elem.itertext()).split()).strip()


def parse_pubmed_efetch_xml(xml_bytes: bytes) -> list[PubMedArticle]:
    """Parse NCBI efetch XML response into PubMedArticle objects."""
    if not xml_bytes:
        return []
    root = etree.fromstring(xml_bytes)
    articles: list[PubMedArticle] = []

    for art_node in root.findall(".//PubmedArticle"):
        pmid = _text_of(art_node.find(".//MedlineCitation/PMID"))
        if not pmid:
            continue

        title = _text_of(art_node.find(".//Article/ArticleTitle"))
        journal = _text_of(art_node.find(".//Article/Journal/Title")) or _text_of(
            art_node.find(".//Article/Journal/ISOAbbreviation")
        )

        pub_year = (
            _text_of(art_node.find(".//Article/Journal/JournalIssue/PubDate/Year"))
            or _text_of(art_node.find(".//Article/Journal/JournalIssue/PubDate/MedlineDate"))[:4]
        )

        authors: list[str] = []
        for author in art_node.findall(".//Article/AuthorList/Author"):
            last = _text_of(author.find("LastName"))
            init = _text_of(author.find("Initials"))
            collective = _text_of(author.find("CollectiveName"))
            if last:
                authors.append(f"{last} {init}".strip())
            elif collective:
                authors.append(collective)

        doi: Optional[str] = None
        for aid in art_node.findall(".//PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = _text_of(aid)
                break

        abstract_parts: list[str] = []
        for ab_node in art_node.findall(".//Article/Abstract/AbstractText"):
            label = ab_node.get("Label")
            txt = _text_of(ab_node)
            if not txt:
                continue
            if label:
                abstract_parts.append(f"{label}: {txt}")
            else:
                abstract_parts.append(txt)
        abstract = " ".join(abstract_parts).strip()

        articles.append(
            PubMedArticle(
                pmid=pmid,
                title=title,
                authors=authors[:6],
                journal=journal,
                pub_year=pub_year,
                doi=doi,
                pubmed_url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                abstract=abstract,
                selected_for_mrr=False,
            )
        )

    return articles


class PubMedClient:
    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def _base_params(self) -> dict[str, str]:
        params = {
            "db": "pubmed",
            "tool": self.settings.ncbi_tool_name,
            "email": self.settings.ncbi_email,
        }
        if self.settings.ncbi_api_key.strip():
            params["api_key"] = self.settings.ncbi_api_key.strip()
        return params

    async def search_and_fetch(
        self,
        queries: list[str],
        max_results: Optional[int] = None,
    ) -> tuple[list[str], list[PubMedArticle]]:
        """Execute PubMed esearch + efetch and return (queries_used, fetched_articles)."""
        limit = max_results or self.settings.pubmed_max_results
        if not queries:
            return [], []

        pmids: list[str] = []
        used_queries: list[str] = []

        async with httpx.AsyncClient(timeout=20.0) as client:
            for query in queries:
                if len(pmids) >= limit:
                    break
                used_queries.append(query)
                params = {
                    **self._base_params(),
                    "term": query,
                    "retmax": str(limit),
                    "retmode": "json",
                    "sort": "relevance",
                }
                resp = await client.get(ESEARCH_URL, params=params)
                resp.raise_for_status()
                data = resp.json()
                id_list = data.get("esearchresult", {}).get("idlist", [])
                for pid in id_list:
                    if pid not in pmids:
                        pmids.append(pid)
                    if len(pmids) >= limit:
                        break
                # Respect NCBI default rate limit (3 req/s without key)
                if not self.settings.ncbi_api_key.strip():
                    await asyncio.sleep(0.35)

            if not pmids:
                return used_queries, []

            fetch_params = {
                **self._base_params(),
                "id": ",".join(pmids[:limit]),
                "retmode": "xml",
            }
            fetch_resp = await client.get(EFETCH_URL, params=fetch_params)
            fetch_resp.raise_for_status()
            articles = parse_pubmed_efetch_xml(fetch_resp.content)

        return used_queries, articles
