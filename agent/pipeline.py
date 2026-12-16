#!/usr/bin/env python3
"""Glass Radar autonomous collection, reasoning, scoring and monthly reporting pipeline.

Discovery sources:
- Official company & association seed pages (respecting robots.txt)
- Industry RSS/Atom feeds via feedparser
- Tavily Search API (optional free tier, scoped to allowed_domains)

AI routing (OpenAI-compatible endpoint, defaulting to Gemini free tier):
- AI_FAST_MODEL (default: gemini-3.5-flash-lite): relevance filtering, metadata, whatChanged, fact
- AI_REASONING_MODEL (default: gemini-3.8-flash): cross-signal reasoning, clustering, monthly report
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import feedparser
import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "radar.json"
CONFIG_FILE = Path(__file__).resolve().parent / "config" / "sources.json"
USER_AGENT = os.getenv("RADAR_USER_AGENT", "GlassRadarBot/0.1 (+contact@example.com)")
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en,en-US;q=0.8"})
# GitHub Actions kills the job at timeout-minutes. Stop early enough to score, save, test, and commit.
_RUN_STARTED = time.monotonic()
_BUDGET_SECONDS = int(os.getenv("PIPELINE_BUDGET_SECONDS", "3000"))
_ROBOTS_CACHE: dict[str, RobotFileParser] = {}
_AI_CLIENT: Any = None
_DAILY_EXHAUSTED_MODELS: set[str] = set()
_MODEL_FAILURES: dict[str, int] = {}
HTTP_TIMEOUT = (6, 12)
SKIP_URL_RE = re.compile(
    r"(?:\.(?:pdf|ashx|zip|png|jpe?g|gif|svg|docx?|xlsx?)$|/(?:catalogs?|related|mission|members|privacy|cookie|contact|about|careers?)(?:/|$))",
    re.I,
)


def log(message: str) -> None:
    print(message, flush=True)


def budget_remaining() -> float:
    return _BUDGET_SECONDS - (time.monotonic() - _RUN_STARTED)


def budget_exceeded(reserve: float = 0) -> bool:
    return budget_remaining() <= reserve


CHANGE_TERMS = {
    "commissioned", "inaugurated", "launched", "announced", "approved", "published",
    "opened", "completed", "demonstrated", "invested", "partnership", "regulation",
    "pilot", "furnace", "recycling", "cullet", "electrification", "hydrogen",
    "rebuild", "expansion", "capacity", "float", "tableware", "glassware",
    "decarbonisation", "decarbonization", "emissions", "plant", "line", "facility",
}
GLASS_TERMS = {
    "glass", "float glass", "flat glass", "tableware", "glassware", "drinkware",
    "cullet", "furnace", "glazing", "container glass", "borosilicate", "opal glass",
}
NOISE_TERMS = {"career", "webinar registration", "cookie", "privacy policy", "contact us"}
PRIMARY_SOURCE_PREFIXES = (
    "official", "industry", "policy", "government", "eu", "research", "patent", "position",
)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def canonical_url(url: str) -> str:
    p = urlparse(url)
    path = re.sub(r"/{2,}", "/", p.path).rstrip("/") or "/"
    return urlunparse((p.scheme.lower() or "https", p.netloc.lower(), path, "", "", ""))


def allowed(url: str, domains: list[str]) -> bool:
    host = urlparse(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in domains)


def _robots_parser(url: str) -> RobotFileParser:
    """Fetch each origin's robots.txt once, with a hard timeout.

    urllib's RobotFileParser.read() has no timeout, so one stalled robots.txt
    held the GitHub Actions job until the 30-minute limit cancelled it.
    """
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    cached = _ROBOTS_CACHE.get(origin)
    if cached is not None:
        return cached
    rp = RobotFileParser()
    robots_url = f"{origin}/robots.txt"
    try:
        response = SESSION.get(robots_url, timeout=(5, 8), allow_redirects=True)
        if response.status_code in (401, 403) or response.status_code >= 500:
            rp.disallow_all = True
        elif response.status_code >= 400:
            rp.allow_all = True
        else:
            rp.parse(response.text.splitlines())
    except requests.RequestException as exc:
        log(f"SKIP robots fetch: {robots_url} ({exc})")
        rp.disallow_all = True
    _ROBOTS_CACHE[origin] = rp
    return rp


def robots_allows(url: str) -> bool:
    try:
        return _robots_parser(url).can_fetch(USER_AGENT, url)
    except Exception:
        return False


def get(url: str, *, timeout: tuple[int, int] | int = HTTP_TIMEOUT) -> requests.Response | None:
    if budget_exceeded(90):
        log(f"SKIP budget: {url}")
        return None
    if not robots_allows(url):
        log(f"SKIP robots: {url}")
        return None
    try:
        response = SESSION.get(url, timeout=timeout, allow_redirects=True)
        if response.status_code == 200:
            return response
        log(f"SKIP HTTP {response.status_code}: {url}")
    except requests.RequestException as exc:
        log(f"SKIP request: {url} ({exc})")
    return None


def discover_tavily(config: dict[str, Any], *, backfill: bool = False, years: int = 2) -> list[str]:
    key = os.getenv("TAVILY_API_KEY")
    if not key:
        log("INFO TAVILY_API_KEY is not set; search discovery skipped.")
        return []
    max_results = int(os.getenv("MAX_RESULTS_PER_QUERY", "8"))
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
        "User-Agent": USER_AGENT,
    }
    queries = list(config["search_queries"])
    if backfill:
        cur_year = date.today().year
        year_terms = " ".join(str(cur_year - i) for i in range(years))
        queries += [f"{q} {year_terms}" for q in config["search_queries"][:4]]
    found: list[str] = []
    for query in queries:
        if budget_exceeded(90):
            log("INFO Stopping search discovery; time budget nearly exhausted.")
            break
        try:
            payload: dict[str, Any] = {
                "query": query,
                "search_depth": "basic",
                "topic": "general",
                "max_results": max_results,
                "include_domains": config["allowed_domains"],
            }
            if not backfill:
                payload["time_range"] = "month"
            r = requests.post(
                "https://api.tavily.com/search",
                json=payload,
                headers=headers,
                timeout=20,
            )
            r.raise_for_status()
            for row in r.json().get("results", []):
                url = canonical_url(row.get("url", ""))
                if url and allowed(url, config["allowed_domains"]):
                    found.append(url)
        except requests.RequestException as exc:
            log(f"WARN Tavily query failed: {query} ({exc})")
        time.sleep(0.5)
    return found


def discover_rss(config: dict[str, Any]) -> list[str]:
    found: list[str] = []
    for feed_url in config.get("rss_feeds", []):
        if budget_exceeded(90):
            log("INFO Stopping feed discovery; time budget nearly exhausted.")
            break
        response = get(feed_url)
        if not response:
            continue
        parsed = feedparser.parse(response.text)
        for entry in parsed.entries[:25]:
            link = entry.get("link")
            if not link:
                continue
            url = canonical_url(link)
            if allowed(url, config["allowed_domains"]):
                found.append(url)
        time.sleep(0.5)
    return found


def _find_next_page(soup: BeautifulSoup, current_url: str, domains: list[str]) -> str | None:
    next_link = soup.select_one('a[rel="next"][href]')
    if next_link:
        href = canonical_url(urljoin(current_url, next_link.get("href")))
        if href != canonical_url(current_url) and allowed(href, domains):
            return href
    for a in soup.select("a[href]"):
        label = " ".join(a.get_text(" ", strip=True).split()).lower()
        href_raw = a.get("href", "")
        if label in {"next", "next >", "older", "older posts", "2", "»", "›"} or re.search(r"(?:/page/2/?|\?page=2)\b", href_raw):
            href = canonical_url(urljoin(current_url, href_raw))
            if href != canonical_url(current_url) and allowed(href, domains):
                return href
    return None


def discover_seed_pages(config: dict[str, Any], *, backfill: bool = False) -> list[str]:
    found: list[str] = []
    hints = re.compile(r"news|press|project|innovation|glass|recycl|furnace|carbon|hydrogen|electric|float|tableware|media", re.I)
    skip_index = re.compile(r"(?:\?page=|/page/|/category/|/tag/|/news/?$|/news-centre/?$|/press-releases/?$|/media/?$)", re.I)
    max_pages = 3 if backfill else 1
    max_per_seed = 30 if backfill else 10
    for seed in config.get("seed_urls", []):
        page_url: str | None = seed
        per_seed = 0
        for _ in range(max_pages):
            if not page_url or budget_exceeded(90):
                break
            response = get(page_url)
            if not response:
                break
            soup = BeautifulSoup(response.text, "html.parser")
            for a in soup.select("a[href]"):
                text = " ".join(a.get_text(" ", strip=True).split())
                href = canonical_url(urljoin(response.url, a.get("href")))
                if href == canonical_url(seed) or skip_index.search(href):
                    continue
                if allowed(href, config["allowed_domains"]) and hints.search(text + " " + href):
                    if href not in found:
                        found.append(href)
                        per_seed += 1
                        if per_seed >= max_per_seed:
                            break
            if per_seed >= max_per_seed:
                break
            page_url = _find_next_page(soup, response.url, config["allowed_domains"]) if backfill else None
            time.sleep(0.4)
    return found


def extract_date(soup: BeautifulSoup, response: requests.Response) -> str | None:
    selectors = [
        ('meta[property="article:published_time"]', "content"),
        ('meta[name="date"]', "content"),
        ('meta[name="publish-date"]', "content"),
        ("time[datetime]", "datetime"),
    ]
    candidates: list[str] = []
    for selector, attr in selectors:
        tag = soup.select_one(selector)
        if tag and tag.get(attr):
            candidates.append(tag.get(attr))
    candidates += re.findall(r"\b(?:20)\d{2}[-/]\d{1,2}[-/]\d{1,2}\b", soup.get_text(" ", strip=True)[:4000])
    for value in candidates:
        try:
            dt = dateparser.parse(value, fuzzy=True)
            if dt and 2015 <= dt.year <= datetime.now(timezone.utc).year + 1:
                return dt.date().isoformat()
        except (ValueError, TypeError, OverflowError):
            continue
    last_modified = response.headers.get("Last-Modified")
    if last_modified:
        try:
            return dateparser.parse(last_modified).date().isoformat()
        except Exception:
            pass
    return None


def extract_article(url: str) -> dict[str, Any] | None:
    response = get(url)
    if not response or "text/html" not in response.headers.get("Content-Type", "text/html"):
        return None
    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "form", "noscript"]):
        tag.decompose()
    title_tag = soup.select_one('meta[property="og:title"]')
    title = (title_tag.get("content") if title_tag else None) or (soup.title.get_text(" ") if soup.title else "")
    title = " ".join(title.split())[:350]
    main = soup.select_one("article, main") or soup.body
    text = " ".join(main.get_text(" ", strip=True).split()) if main else ""
    text = text[:18000]
    published_at = extract_date(soup, response)
    if len(text) < 350 or not title or not published_at:
        return None
    host = (urlparse(response.url).hostname or "").removeprefix("www.")
    return {
        "url": canonical_url(response.url),
        "title": title,
        "body": text,
        "publishedAt": published_at,
        "publisher": host,
        "contentHash": hashlib.sha256(re.sub(r"\s+", " ", text.lower()).encode()).hexdigest(),
    }


def heuristic_score(article: dict[str, Any], config: dict[str, Any]) -> tuple[float, list[str]]:
    text = f"{article['title']} {article['body'][:7000]}".lower()
    if any(term in text for term in NOISE_TERMS):
        return 0.0, []
    if not any(term in text for term in GLASS_TERMS):
        return 0.0, []
    actions = sum(term in text for term in CHANGE_TERMS)
    themes = []
    for theme, terms in config["theme_seeds"].items():
        if any(term.lower() in text for term in terms):
            themes.append(theme)
    if themes:
        score = min(0.45 + 0.06 * actions + 0.08 * len(themes), 0.94)
    elif actions >= 2:
        score = min(0.46 + 0.05 * actions, 0.85)
    else:
        score = 0.25
    return score, themes


def _ai_config() -> tuple[str | None, str, str, str]:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("AI_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
    if os.getenv("GEMINI_API_KEY") or not os.getenv("DEEPSEEK_API_KEY"):
        default_url = "https://generativelanguage.googleapis.com/v1beta/openai/"
        default_fast = "gemini-3.5-flash-lite"
        default_reasoning = "gemini-3.8-flash"
    else:
        default_url = "https://api.deepseek.com"
        default_fast = "deepseek-flash"
        default_reasoning = "deepseek-v4-pro"
    base_url = (os.getenv("AI_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL") or default_url).rstrip("/")
    if "generativelanguage.googleapis.com" in base_url:
        base_url += "/"
    fast_model = os.getenv("AI_FAST_MODEL") or os.getenv("DEEPSEEK_FAST_MODEL") or default_fast
    reasoning_model = os.getenv("AI_REASONING_MODEL") or os.getenv("DEEPSEEK_REASONING_MODEL") or default_reasoning
    return api_key, base_url, fast_model, reasoning_model


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _openai_client() -> Any | None:
    """One client with a bounded timeout. The SDK default can wait 10 minutes per call."""
    global _AI_CLIENT
    api_key, base_url, _, _ = _ai_config()
    if not api_key:
        return None
    if _AI_CLIENT is None:
        from openai import OpenAI

        _AI_CLIENT = OpenAI(api_key=api_key, base_url=base_url, timeout=40.0, max_retries=0)
    return _AI_CLIENT


def call_ai_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    *,
    required_keys: tuple[str, ...] = (),
    max_retries: int = 3,
    temperature: float = 0.1,
    fallback_model: str | None = None,
) -> dict[str, Any] | None:
    """Call OpenAI-compatible AI endpoint with JSON validation, retries, and resilient fallback."""
    client = _openai_client()
    if client is None or budget_exceeded(20):
        if client is not None:
            log("INFO Skipping AI call; collection time budget is nearly exhausted.")
        return None
    can_fallback = bool(
        fallback_model
        and fallback_model != model
        and fallback_model not in _DAILY_EXHAUSTED_MODELS
    )
    use_fallback_immediately = (
        model in _DAILY_EXHAUSTED_MODELS or _MODEL_FAILURES.get(model, 0) >= 2
    )
    active_model = fallback_model if (use_fallback_immediately and can_fallback) else model
    if active_model in _DAILY_EXHAUSTED_MODELS:
        return None
    attempts = 2 if (active_model == model and can_fallback) else max_retries
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        if budget_exceeded(20):
            log("INFO Skipping remaining AI retries; collection time budget is nearly exhausted.")
            break
        try:
            response = client.chat.completions.create(
                model=active_model,
                temperature=temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = response.choices[0].message.content if response.choices else None
            if not content or not content.strip():
                raise ValueError("Empty model response")
            parsed = json.loads(_strip_json_fences(content))
            if not isinstance(parsed, dict):
                raise ValueError("Model JSON root must be an object")
            missing = [k for k in required_keys if k not in parsed]
            if missing:
                raise ValueError(f"Missing required JSON keys: {missing}")
            _MODEL_FAILURES[active_model] = 0
            # Gentle pacing to stay well within Gemini free-tier RPM limits
            time.sleep(min(0.8, max(0.0, budget_remaining() - 20)))
            return parsed
        except Exception as exc:
            last_error = exc
            msg = str(exc)
            lowered = msg.lower()
            if "generaterequestsperday" in lowered or "perday" in lowered:
                log(f"WARN Daily quota exhausted for {active_model}.")
                _DAILY_EXHAUSTED_MODELS.add(active_model)
                break
            if attempt < attempts:
                delay = 6 * attempt if ("429" in lowered or "rate" in lowered or "quota" in lowered) else 1.5 * attempt
                time.sleep(min(delay, max(0.0, budget_remaining() - 20)))

    _MODEL_FAILURES[active_model] = _MODEL_FAILURES.get(active_model, 0) + 1
    if active_model == model and can_fallback:
        log(f"WARN {active_model} unavailable ({last_error}); falling back to {fallback_model}.")
        return call_ai_json(
            fallback_model,
            system_prompt,
            user_prompt,
            required_keys=required_keys,
            max_retries=max_retries,
            temperature=temperature,
            fallback_model=None,
        )
    log(f"WARN AI JSON call failed ({active_model}) after {attempts} attempts: {last_error}")
    return None


def classify_source_quality(source_type: str) -> str:
    lowered = source_type.strip().lower()
    if lowered.startswith(PRIMARY_SOURCE_PREFIXES):
        return "Primary"
    return "Secondary"


def normalise_family_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:80]


def infer_evidence_family(organisation: str, title: str, published_at: str) -> str:
    org = normalise_family_key(organisation or "unknown")
    ym = (published_at or "")[:7]
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) > 3 and w not in {"glass", "with", "from", "that", "this"}][:5]
    return f"{org}-{ym}-{'-'.join(words)}".strip("-")


def ai_classify(
    article: dict[str, Any],
    existing_themes: list[dict[str, Any]],
    fallback_themes: list[str],
    *,
    single_pass: bool = False,
) -> dict[str, Any] | None:
    """Route extraction/filtering to fast model and deeper reasoning to reasoning model (with daily-quota fallback)."""
    api_key, _, fast_model, reasoning_model = _ai_config()
    if not api_key:
        return None

    if single_pass:
        combined_schema = {
            "accept": True,
            "confidence": "High|Medium-high|Medium|Low",
            "organisation": "publisher or named lead organisation",
            "region": "country or region",
            "sourceType": "Official company release|Industry association report|Research|Policy|Patent|Specialist media|Other",
            "maturity": "Announcement|Pilot|Operating industrial asset|Policy proposal|Research",
            "themeIds": ["existing theme id"],
            "candidateTheme": "short name only if no existing theme fits, else null",
            "evidenceFamily": "short kebab-case event key grouping articles about the exact same underlying announcement/event",
            "whatChanged": "concise source-grounded summary of the concrete change",
            "fact": "one source-grounded fact with exact numbers/dates preserved from the text",
            "whyMatters": "cross-signal analytical explanation of why this change matters",
            "practicalImplication": "concrete implication for material, sourcing, or technical teams",
            "watchNext": "specific observable next milestone or independent verification signal",
            "interpretation": "critical AI interpretation clearly distinguishing announcement/patent/claim from proven operating performance",
        }
        combined_prompt = f"""Assess whether this public page is a decision-relevant glass-industry signal.
Primary sector focus: flat/architectural glass and household/tableware glassware (and container/packaging glass developments relevant to melting, cullet, or circularity) across major global production regions (Europe, Americas, China/Asia-Pacific, India, Middle East/Turkey).
Reject generic marketing, event promotion, job pages, product pages with no new development, undated overview pages, and claims with no identifiable change.
Never invent a number, date, company or claim. Treat announcements as announcements, not operating proof.
Existing themes: {json.dumps([{'id': t['id'], 'name': t['name']} for t in existing_themes])}
Suggested fallback themes (use only existing theme ids in themeIds; if none fits well, set themeIds to [] and propose candidateTheme): {json.dumps([t for t in fallback_themes if any(et['id'] == t for et in existing_themes)])}
Return JSON only with this exact shape: {json.dumps(combined_schema)}
Source title: {article['title']}
Source URL: {article['url']}
Published date: {article['publishedAt']}
Source text: {article['body'][:12000]}
"""
        return call_ai_json(
            fast_model,
            "You are a cautious glass-industry intelligence analyst. Return valid JSON only.",
            combined_prompt,
            required_keys=("accept",),
        )

    fast_schema = {
        "accept": True,
        "confidence": "High|Medium-high|Medium|Low",
        "organisation": "publisher or named lead organisation",
        "region": "country or region",
        "sourceType": "Official company release|Industry association report|Research|Policy|Patent|Specialist media|Other",
        "maturity": "Announcement|Pilot|Operating industrial asset|Policy proposal|Research",
        "themeIds": ["existing theme id"],
        "candidateTheme": "short name only if no existing theme fits, else null",
        "evidenceFamily": "short kebab-case event key grouping articles about the exact same underlying announcement/event",
        "whatChanged": "concise source-grounded summary of the concrete change",
        "fact": "one source-grounded fact with exact numbers/dates preserved from the text",
    }
    fast_prompt = f"""Assess whether this public page is a decision-relevant glass-industry signal.
Primary sector focus: flat/architectural glass and household/tableware glassware (and container/packaging glass developments relevant to melting, cullet, or circularity) across major global production regions (Europe, Americas, China/Asia-Pacific, India, Middle East/Turkey).
Reject generic marketing, event promotion, job pages, product pages with no new development, undated overview pages, and claims with no identifiable change.
Never invent a number, date, company or claim. Treat announcements as announcements, not operating proof.
Existing themes: {json.dumps([{'id': t['id'], 'name': t['name']} for t in existing_themes])}
Suggested fallback themes (use only existing theme ids in themeIds; if none fits well, set themeIds to [] and propose candidateTheme): {json.dumps([t for t in fallback_themes if any(et['id'] == t for et in existing_themes)])}
Return JSON only with this exact shape: {json.dumps(fast_schema)}
Source title: {article['title']}
Source URL: {article['url']}
Published date: {article['publishedAt']}
Source text: {article['body'][:12000]}
"""
    fast_result = call_ai_json(
        fast_model,
        "You are a strict industrial-intelligence extractor. Return valid JSON only.",
        fast_prompt,
        required_keys=("accept",),
    )
    if fast_result is None or not fast_result.get("accept"):
        return fast_result

    reasoning_schema = {
        "whyMatters": "cross-signal analytical explanation of why this change matters",
        "practicalImplication": "concrete implication for material, sourcing, or technical teams",
        "watchNext": "specific observable next milestone or independent verification signal",
        "interpretation": "critical AI interpretation clearly distinguishing announcement/patent/claim from proven operating performance",
    }
    reasoning_prompt = f"""Provide rigorous analytical interpretation for this accepted glass-industry signal.
Never invent numbers, dates, companies or claims.
Remember: Announcements are not operating evidence. Patents are not proof of commercial readiness. Marketing claims are not independent validation.
Extracted signal facts:
- Title: {article['title']}
- Organisation: {fast_result.get('organisation')}
- Region: {fast_result.get('region')}
- Source type: {fast_result.get('sourceType')}
- Maturity: {fast_result.get('maturity')}
- What changed: {fast_result.get('whatChanged')}
- Fact: {fast_result.get('fact')}
- Existing themes context: {json.dumps([{'id': t['id'], 'name': t['name']} for t in existing_themes])}
Source excerpt: {article['body'][:6000]}
Return JSON only with this exact shape: {json.dumps(reasoning_schema)}
"""
    reasoning_result = call_ai_json(
        reasoning_model,
        "You are a cautious glass-industry intelligence analyst. Return valid JSON only.",
        reasoning_prompt,
        required_keys=("whyMatters", "practicalImplication", "watchNext", "interpretation"),
        fallback_model=fast_model,
    )
    if reasoning_result is None:
        return None
    return {**fast_result, **reasoning_result}


def make_signal(
    article: dict[str, Any],
    assessment: dict[str, Any] | None,
    score: float,
    fallback_themes: list[str],
    valid_theme_ids: set[str],
) -> dict[str, Any] | None:
    if assessment and not assessment.get("accept"):
        return None
    if not assessment:
        if score < 0.55:
            return None
        excerpt = article["body"][:700].rsplit(" ", 1)[0] + "…"
        known_fallback = [tid for tid in fallback_themes if tid in valid_theme_ids]
        unmatched_seed = next((tid.replace("-", " ").title() for tid in fallback_themes if tid not in valid_theme_ids), None)
        assessment = {
            "confidence": "Medium",
            "organisation": article["publisher"],
            "region": "Not stated",
            "sourceType": "Public web source",
            "maturity": "Automatically classified",
            "themeIds": known_fallback,
            "candidateTheme": None if known_fallback else unmatched_seed,
            "evidenceFamily": infer_evidence_family(article["publisher"], article["title"], article["publishedAt"]),
            "whatChanged": excerpt,
            "whyMatters": "Potentially relevant change detected by the rules-based fallback and published with medium confidence.",
            "practicalImplication": "Use the original source link to inspect the evidence before relying on the interpretation.",
            "watchNext": "Verify the change against a primary source and identify a concrete next milestone.",
            "fact": excerpt,
            "interpretation": "Automatically collected, not AI-synthesised because no AI API key was available.",
        }
    source_type = assessment.get("sourceType") or "Public web source"
    organisation = assessment.get("organisation") or article["publisher"]
    family = normalise_family_key(
        assessment.get("evidenceFamily")
        or infer_evidence_family(organisation, article["title"], article["publishedAt"])
    )
    raw_theme_ids = assessment.get("themeIds") if isinstance(assessment.get("themeIds"), list) else []
    cleaned_theme_ids = [tid for tid in raw_theme_ids if tid in valid_theme_ids]
    if not cleaned_theme_ids:
        cleaned_theme_ids = [tid for tid in fallback_themes if tid in valid_theme_ids]
    stable = hashlib.sha1(article["url"].encode()).hexdigest()[:12]
    return {
        "id": f"sig-{stable}",
        "title": article["title"][:220],
        "publishedAt": article["publishedAt"],
        "organisation": organisation,
        "region": assessment.get("region") or "Not stated",
        "sourceType": source_type,
        "sourceQuality": classify_source_quality(source_type),
        "confidence": assessment.get("confidence") or "Medium",
        "maturity": assessment.get("maturity") or "Automatically classified",
        "themeIds": cleaned_theme_ids,
        "candidateTheme": assessment.get("candidateTheme"),
        "evidenceFamily": family,
        "whatChanged": assessment.get("whatChanged", ""),
        "whyMatters": assessment.get("whyMatters", ""),
        "practicalImplication": assessment.get("practicalImplication", ""),
        "watchNext": assessment.get("watchNext", ""),
        "fact": assessment.get("fact", ""),
        "interpretation": assessment.get("interpretation", ""),
        "source": {"title": article["title"], "publisher": article["publisher"], "url": article["url"]},
        "contentHash": article["contentHash"],
        "publicationMode": "automatic",
        "published": True,
    }


def signal_family_key(signal: dict[str, Any]) -> str:
    return signal.get("evidenceFamily") or signal["id"]


def independent_signals_only(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse multiple reports of the same underlying event into one independent evidence family."""
    by_family: dict[str, dict[str, Any]] = {}
    for sig in signals:
        fam = signal_family_key(sig)
        existing = by_family.get(fam)
        if not existing or (sig.get("sourceQuality") == "Primary" and existing.get("sourceQuality") != "Primary"):
            by_family[fam] = sig
    return list(by_family.values())


def update_theme_links(data: dict[str, Any]) -> None:
    for theme in data["themes"]:
        theme["signalIds"] = []
    for signal in data["signals"]:
        for theme_id in signal.get("themeIds", []):
            theme = next((t for t in data["themes"] if t["id"] == theme_id), None)
            if theme and signal["id"] not in theme["signalIds"]:
                theme["signalIds"].append(signal["id"])


def update_scores(data: dict[str, Any]) -> None:
    today = date.fromisoformat(data["meta"]["asOf"])
    for theme in data["themes"]:
        linked = [s for s in data["signals"] if s["id"] in theme["signalIds"]]
        if not linked:
            continue
        independent = independent_signals_only(linked)
        orgs = len({s["organisation"].strip().lower() for s in independent})
        primary = sum(s.get("sourceQuality") == "Primary" for s in independent)
        recent = sum(date.fromisoformat(s["publishedAt"]) >= today - timedelta(days=180) for s in independent)
        operating = sum(
            any(k in s.get("maturity", "").lower() for k in ("operating", "commission", "industrial"))
            for s in independent
        )
        raw = (
            min(25, len(independent) * 5)
            + min(20, orgs * 5)
            + min(20, primary * 4)
            + min(20, operating * 5)
            + min(15, recent * 3)
        )
        previous = theme.get("score")
        theme["previousScore"] = previous
        theme["score"] = max(10, min(100, raw))
        latest = max(date.fromisoformat(s["publishedAt"]) for s in linked)
        delta = theme["score"] - previous if previous is not None else 0
        if latest < today - timedelta(days=365):
            theme["status"] = "Dormant"
        elif previous is not None and delta <= -8:
            theme["status"] = "Weakening"
        elif len(independent) < 3 or orgs < 2 or primary < 2:
            theme["status"] = "Candidate"
        elif theme["score"] >= 85 and abs(delta) < 5:
            theme["status"] = "Mature"
        elif theme["score"] >= 75:
            theme["status"] = "Accelerating"
        elif theme["score"] >= 50:
            theme["status"] = "Emerging"
        else:
            theme["status"] = "Candidate"


def normalise_theme_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def ai_cluster_candidate_themes(
    signals: list[dict[str, Any]],
    existing_themes: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Use reasoning model to merge synonymous candidate labels and resolve overlap."""
    api_key, _, fast_model, reasoning_model = _ai_config()
    if not api_key or len(signals) < 3:
        return None
    payload = [
        {
            "id": s["id"],
            "candidateTheme": s.get("candidateTheme"),
            "title": s["title"],
            "organisation": s["organisation"],
            "sourceQuality": s.get("sourceQuality"),
            "evidenceFamily": signal_family_key(s),
            "whatChanged": s.get("whatChanged", ""),
        }
        for s in signals
    ]
    prompt = f"""Cluster these glass-industry signals into genuinely coherent NEW themes, avoiding overlap with existing themes.
Do not create a cluster merely because items all concern glass or sustainability.
Existing themes: {json.dumps([{'id': t['id'], 'name': t['name'], 'summary': t['summary']} for t in existing_themes])}
Return JSON only: {{"clusters":[{{"name":"short theme name","category":"Decarbonisation|Circularity|Policy & market|Manufacturing & digital","summary":"evidence-grounded summary","whyLabel":"why this cluster is coherent","semanticCoherence":0.0,"signalIds":["exact ids"]}}]}}.
Every signal ID may appear at most once. Exclude weak or mixed clusters.
Signals: {json.dumps(payload)}"""
    result = call_ai_json(
        reasoning_model,
        "You are a conservative evidence-clustering engine. Return valid JSON only.",
        prompt,
        required_keys=("clusters",),
        fallback_model=fast_model,
    )
    if result is None or not isinstance(result.get("clusters"), list):
        return None
    return result["clusters"]


def add_candidate_themes(data: dict[str, Any], config: dict[str, Any]) -> int:
    """Automatically publish a new theme as Emerging only after all evidence thresholds are met."""
    candidates = [s for s in data["signals"] if s.get("candidateTheme")]
    ai_clusters = ai_cluster_candidate_themes(candidates, data["themes"])
    clusters: list[dict[str, Any]] = []
    if ai_clusters is not None:
        clusters = ai_clusters
    else:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        names: dict[str, str] = {}
        for signal in candidates:
            name = signal["candidateTheme"].strip()
            key = normalise_theme_name(name)
            names.setdefault(key, name)
            groups[key].append(signal)
        clusters = [
            {
                "name": names[key],
                "category": "New evidence cluster",
                "summary": "Automatically discovered from a recurring evidence pattern.",
                "whyLabel": "The evidence threshold was met by multiple independent signals and organisations.",
                "semanticCoherence": 1.0,
                "signalIds": [s["id"] for s in rows],
            }
            for key, rows in groups.items()
        ]

    signal_index = {s["id"]: s for s in data["signals"]}
    thresholds = config["candidate_theme_thresholds"]
    published = 0
    for cluster in clusters:
        cluster_signals = [
            signal_index[sid]
            for sid in dict.fromkeys(cluster.get("signalIds", []))
            if sid in signal_index
        ]
        independent = independent_signals_only(cluster_signals)
        organisations = {s["organisation"].strip().lower() for s in independent}
        primary = sum(s.get("sourceQuality") == "Primary" for s in independent)
        coherence = float(cluster.get("semanticCoherence", 0))
        if (
            len(independent) < thresholds["independent_signals"]
            or len(organisations) < thresholds["organisations"]
            or primary < thresholds["primary_sources"]
            or coherence < thresholds["semantic_coherence"]
        ):
            continue
        name = str(cluster.get("name", "")).strip()
        if not name:
            continue
        theme_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        theme = next((t for t in data["themes"] if t["id"] == theme_id), None)
        if not theme:
            theme = {
                "id": theme_id,
                "name": name,
                "category": cluster.get("category") or "New evidence cluster",
                "status": "Emerging",
                "score": 50,
                "previousScore": None,
                "summary": cluster.get("summary") or "Automatically discovered from a coherent evidence cluster.",
                "whyLabel": cluster.get("whyLabel") or "Automatic evidence thresholds were met.",
                "signalIds": [s["id"] for s in cluster_signals],
                "autoDiscovered": True,
                "published": True,
                "displayedAt": data["meta"]["asOf"],
                "semanticCoherence": coherence,
            }
            data["themes"].append(theme)
            published += 1
        for signal in cluster_signals:
            if theme_id not in signal["themeIds"]:
                signal["themeIds"].append(theme_id)
            signal.pop("candidateTheme", None)
    return published


def previous_calendar_month(as_of: date) -> tuple[date, date]:
    month_end = as_of.replace(day=1) - timedelta(days=1)
    month_start = month_end.replace(day=1)
    return month_start, month_end


def _ai_synthesize_monthly(
    month_label: str,
    month_signals: list[dict[str, Any]],
    themes: list[dict[str, Any]],
    emerging_themes: list[dict[str, Any]],
    weak_or_dormant: list[dict[str, Any]],
) -> dict[str, Any] | None:
    api_key, _, fast_model, reasoning_model = _ai_config()
    if not api_key:
        return None
    schema_hint = {
        "executiveSummary": "concise synthesis of the completed month; explicitly state uncertainty where evidence is thin",
        "importantChanges": ["concise bullet describing a key change observed in the completed month"],
        "nextMonth": ["concrete observable item to watch next month"],
        "uncertaintyNote": "explicit statement of evidence limitations or open questions",
    }
    prompt = f"""Synthesise the formal monthly glass-industry intelligence report for {month_label}.
Rules:
- Base every point strictly on the provided Signals and Themes. Never invent numbers, dates, companies or claims.
- Do not force conclusions when evidence is insufficient; state uncertainty explicitly.
- Announcements are not operating proof.
Signals in {month_label}: {json.dumps([{'id': s['id'], 'title': s['title'], 'organisation': s['organisation'], 'whatChanged': s['whatChanged'], 'whyMatters': s['whyMatters'], 'watchNext': s['watchNext'], 'sourceUrl': s['source']['url']} for s in month_signals[:15]])}
Active themes: {json.dumps([{'id': t['id'], 'name': t['name'], 'status': t['status'], 'score': t['score'], 'previousScore': t.get('previousScore'), 'summary': t['summary']} for t in themes])}
Newly emerging themes: {json.dumps([t['name'] for t in emerging_themes])}
Weakening or dormant themes: {json.dumps([t['name'] for t in weak_or_dormant])}
Return JSON only with this exact shape: {json.dumps(schema_hint)}"""
    return call_ai_json(
        reasoning_model,
        "You are a disciplined industrial-intelligence editor. Return valid JSON only.",
        prompt,
        required_keys=("executiveSummary", "importantChanges", "nextMonth", "uncertaintyNote"),
        fallback_model=fast_model,
    )


def generate_monthly(data: dict[str, Any], *, run_monthly: bool) -> bool:
    """Generate idempotent monthly report on the 1st of the month (for the previous complete month)."""
    if not run_monthly:
        log("INFO Regular weekly run: formal monthly report generation skipped (runs on the 1st).")
        return False

    as_of = date.fromisoformat(data["meta"]["asOf"])
    start, end = previous_calendar_month(as_of)
    month = start.strftime("%Y-%m")
    month_signals = [
        s
        for s in data["signals"]
        if start <= date.fromisoformat(s["publishedAt"]) <= end
    ]
    month_signals.sort(key=lambda s: s["publishedAt"], reverse=True)

    emerging_themes = [
        t for t in data["themes"]
        if t.get("status") == "Emerging" and (not t.get("displayedAt") or start <= date.fromisoformat(t["displayedAt"]) <= end)
    ]
    weak_or_dormant = [t for t in data["themes"] if t.get("status") in ("Weakening", "Dormant")]

    ai_report = _ai_synthesize_monthly(
        start.strftime("%B %Y"),
        month_signals,
        data["themes"],
        emerging_themes,
        weak_or_dormant,
    )

    if ai_report:
        exec_summary = ai_report["executiveSummary"]
        important_changes = ai_report["importantChanges"]
        next_month = ai_report["nextMonth"]
        uncertainty_note = ai_report["uncertaintyNote"]
    else:
        if month_signals:
            exec_summary = (
                f"{len(month_signals)} qualified signal(s) were recorded in {start.strftime('%B %Y')}. "
                "Every item remains traceable to its original public source; broader industry impact remains uncertain where evidence is concentrated in announcements."
            )
            important_changes = [f"{s['organisation']}: {s['whatChanged']}" for s in month_signals[:5]]
            next_month = [s["watchNext"] for s in month_signals[:6] if s.get("watchNext")]
            uncertainty_note = "Synthesised with deterministic fallback because no AI API key was configured."
        else:
            exec_summary = (
                f"No new qualified public signals met inclusion thresholds during {start.strftime('%B %Y')}. "
                "Evidence is insufficient to infer new directional shifts for this completed month."
            )
            important_changes = ["No newly qualified signals passed evidence thresholds in this period."]
            next_month = [w["question"] for w in data.get("watchlist", [])[:4] if w.get("question")]
            uncertainty_note = "Insufficient new monthly evidence; existing multi-month themes remain unchanged pending primary verification."

    major_shifts = []
    for theme in sorted(data["themes"], key=lambda t: t["score"], reverse=True)[:5]:
        movement = "NEW" if theme.get("previousScore") is None else f"{theme['score'] - theme['previousScore']:+d}"
        major_shifts.append({"themeId": theme["id"], "movement": movement, "note": theme["summary"]})

    report = {
        "id": f"report-{month}",
        "month": month,
        "title": f"Glass Industry Intelligence — {start.strftime('%B %Y')}",
        "status": "Automatically generated",
        "executiveSummary": exec_summary,
        "importantChanges": important_changes,
        "metrics": {
            "sourcesScanned": len(month_signals),
            "potentialSignals": len(month_signals),
            "qualifiedSignals": len(month_signals),
            "selectedSignals": min(12, len(month_signals)),
        },
        "majorShifts": major_shifts,
        "newlyEmergingThemes": [{"id": t["id"], "name": t["name"]} for t in emerging_themes],
        "weakeningOrDormantThemes": [{"id": t["id"], "name": t["name"], "status": t["status"]} for t in weak_or_dormant],
        "keySignalIds": [s["id"] for s in month_signals[:12]],
        "nextMonth": next_month,
        "uncertaintyNote": uncertainty_note,
    }

    existing_reports = [r for r in data.get("monthlyReports", []) if r["id"] != report["id"]]
    for old in existing_reports:
        old["status"] = "Archived"
    data["monthlyReports"] = sorted([report, *existing_reports], key=lambda r: r["month"], reverse=True)
    for idx, item in enumerate(data["monthlyReports"]):
        item["status"] = "Automatically generated" if idx == 0 else "Archived"
    return True


def run(args: argparse.Namespace) -> int:
    global _RUN_STARTED, _BUDGET_SECONDS
    _RUN_STARTED = time.monotonic()
    _BUDGET_SECONDS = int(os.getenv("PIPELINE_BUDGET_SECONDS", "3000"))
    log(f"INFO Collection budget is {_BUDGET_SECONDS}s.")
    config = load_json(CONFIG_FILE)
    data = load_json(DATA_FILE)
    today = date.today()
    data["meta"]["asOf"] = today.isoformat()
    existing_urls = {canonical_url(s["source"]["url"]) for s in data["signals"]}
    existing_hashes = {s.get("contentHash") for s in data["signals"] if s.get("contentHash")}
    existing_families = {signal_family_key(s): s for s in data["signals"]}
    tavily_urls = discover_tavily(config, backfill=args.backfill, years=args.years)
    rss_urls = discover_rss(config)
    seed_urls = discover_seed_pages(config, backfill=args.backfill)
    print(f"INFO Discovery counts -> tavily={len(tavily_urls)}, rss={len(rss_urls)}, seeds={len(seed_urls)}", flush=True)
    candidates = list(dict.fromkeys(tavily_urls + rss_urls + seed_urls))
    valid_theme_ids = {t["id"] for t in data["themes"]}
    existing_host_paths = {(urlparse(u).netloc, urlparse(u).path) for u in existing_urls}
    seen_host_paths = set(existing_host_paths)
    new_candidates: list[str] = []
    for u in candidates:
        cu = canonical_url(u)
        pu = urlparse(cu)
        hp = (pu.netloc, pu.path)
        if cu in existing_urls or hp in seen_host_paths or SKIP_URL_RE.search(cu):
            continue
        seen_host_paths.add(hp)
        new_candidates.append(cu)
    default_max = "120" if args.backfill else "45"
    max_articles = int(os.getenv("MAX_ARTICLES_PER_RUN", default_max))
    min_date = today - timedelta(days=365 * args.years) if args.backfill else None
    log(
        f"INFO Discovered {len(candidates)} candidate URLs ({len(new_candidates)} unseen); "
        f"evaluating up to {max_articles} (backfill={args.backfill})."
    )
    api_key, _, _, _ = _ai_config()
    added = 0
    evaluated = 0
    consecutive_ai_errors = 0
    for url in new_candidates[:max_articles]:
        if budget_exceeded(90):
            log(
                f"INFO Stopping after {evaluated} pages with {int(budget_remaining())}s left "
                "so scores and the evidence file can be saved."
            )
            break
        if canonical_url(url) in existing_urls:
            continue
        evaluated += 1
        log(f"INFO Evaluating {evaluated}/{min(len(new_candidates), max_articles)}: {url}")
        article = extract_article(url)
        if not article or article["contentHash"] in existing_hashes:
            continue
        if min_date and date.fromisoformat(article["publishedAt"]) < min_date:
            continue
        score, fallback_themes = heuristic_score(article, config)
        if score < config["minimum_signal_score"]:
            continue
        assessment = ai_classify(article, data["themes"], fallback_themes, single_pass=args.backfill)
        if api_key and assessment is None:
            consecutive_ai_errors += 1
            if consecutive_ai_errors >= 3:
                log("WARN Stopping early after 3 consecutive AI errors; saving collected signals.")
                break
            continue
        consecutive_ai_errors = 0
        signal = make_signal(article, assessment, score, fallback_themes, valid_theme_ids)
        if not signal:
            continue
        fam = signal_family_key(signal)
        if fam in existing_families and signal.get("sourceQuality") != "Primary":
            log(f"SKIP duplicate evidence family ({fam}): {signal['source']['url']}")
            continue
        data["signals"].append(signal)
        existing_urls.add(article["url"])
        existing_hashes.add(article["contentHash"])
        existing_families[fam] = signal
        added += 1

    new_themes = add_candidate_themes(data, config)
    update_theme_links(data)
    update_scores(data)
    run_monthly = args.monthly or today.day == 1
    monthly_generated = generate_monthly(data, run_monthly=run_monthly)
    api_key, _, _, _ = _ai_config()
    data["meta"]["lastPipelineRun"] = datetime.now(timezone.utc).isoformat()
    data["meta"]["mode"] = "automated" if api_key else "rules-fallback"
    save_json(DATA_FILE, data)
    log(
        f"DONE Added {added} signals, auto-published {new_themes} new themes, "
        f"monthly_report={'yes' if monthly_generated else 'no'}. Total: {len(data['signals'])} signals."
    )
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--monthly",
        action="store_true",
        help="Force generation of the formal monthly report for the previous complete calendar month",
    )
    parser.add_argument(
        "--backfill",
        action="store_true",
        help="One-time historical backfill across pagination and wider search window",
    )
    parser.add_argument(
        "--years",
        type=int,
        default=2,
        help="Lookback window in years when --backfill is enabled (default: 2)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    sys.exit(run(parse_args()))
