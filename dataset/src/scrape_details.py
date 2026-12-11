#!/usr/bin/env python3
"""
작업 3 (1단계): 최종 선정 100개 아이템의 개별 상세 페이지 수집 및 원본 추출(items_raw.json)

- 요청 간격(0.35초) 및 로컬 HTML 캐싱 적용
- 접근 제한(403/429 등) 발생 시 우회하지 않고 즉시 중단
- 선정된 100개 아이템 URL 목록(selected_item_urls.json) 및 원본 추출 결과(items_raw.json) 저장
"""

import json
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://orca-games.net/livly/"
USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)
REQUEST_DELAY_SEC = 0.35
KST = timezone(timedelta(hours=9))


def parse_int(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    cleaned = re.sub(r"[^\d\-+]", "", text)
    if not cleaned or cleaned in ("-", "+"):
        return None
    return int(cleaned)


def parse_detail_html(html: str, page_url: str) -> Dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")

    h1 = soup.find("h1")
    name_ja = h1.get_text(strip=True) if h1 else None

    img = soup.select_one(".item-img img")
    image_url = urljoin(page_url, img["src"]) if img and img.get("src") else None

    wish_el = soup.select_one("p.wish b")
    wish_count = parse_int(wish_el.get_text(strip=True)) if wish_el else None

    # 순위 파싱:
    # "Island / ツリー内 13位 / 323種中"
    # "全アイテム中 58位 / 21,338種中"
    category_rank = None
    category_total_items = None
    overall_rank = None
    overall_total_items = None
    rank_el = soup.select_one("p.rank")
    if rank_el:
        rank_text = rank_el.get_text("\n", strip=True)
        m_cat = re.search(r"内\s*([\d,]+)\s*位\s*/\s*([\d,]+)\s*種中", rank_text)
        if m_cat:
            category_rank = parse_int(m_cat.group(1))
            category_total_items = parse_int(m_cat.group(2))
        m_all = re.search(r"全アイテム中\s*([\d,]+)\s*位\s*/\s*([\d,]+)\s*種中", rank_text)
        if m_all:
            overall_rank = parse_int(m_all.group(1))
            overall_total_items = parse_int(m_all.group(2))

    # <dl class="info"> 파싱
    info_raw: Dict[str, str] = {}
    gacha_page_url = None
    previous_overall_rank = None
    overall_rank_delta = None
    wish_delta = None
    wish_previous_date = None
    wish_count_previous = None
    sale_start_date = None
    sale_end_date = None

    dl = soup.find("dl", class_="info")
    if dl:
        for dt, dd in zip(dl.find_all("dt"), dl.find_all("dd")):
            k = dt.get_text(strip=True)
            v = dd.get_text(" ", strip=True)
            info_raw[k] = v

            if k == "入手方法":
                a = dd.find("a", href=True)
                if a:
                    gacha_page_url = urljoin(page_url, a["href"])

            elif k == "販売期間":
                m_sale = re.search(r"(\d{4}-\d{2}-\d{2})\s*[〜~\-]\s*(\d{4}-\d{2}-\d{2})", v)
                if m_sale:
                    sale_start_date = m_sale.group(1)
                    sale_end_date = m_sale.group(2)
                else:
                    m_one = re.search(r"(\d{4}-\d{2}-\d{2})", v)
                    if m_one:
                        sale_start_date = m_one.group(1)

            elif k == "前回の順位":
                m_pr = re.search(r"([\d,]+)\s*位", v)
                if m_pr:
                    previous_overall_rank = parse_int(m_pr.group(1))
                m_up = re.search(r"▲\s*([\d,]+)", v)
                m_dn = re.search(r"▼\s*([\d,]+)", v)
                if m_up:
                    overall_rank_delta = parse_int(m_up.group(1))
                elif m_dn:
                    overall_rank_delta = -parse_int(m_dn.group(1))
                elif "→" in v or "±0" in v or "変動なし" in v:
                    overall_rank_delta = 0

            elif k == "前回比":
                # 예: "-282 (2026-10-11 は 37,200)" 또는 "±0 (2026-10-11 は 500)" 또는 "+21 (...)"
                m_d = re.match(r"([+\-±]?\s*[\d,]+)", v)
                if m_d:
                    raw_d = m_d.group(1).replace("±", "")
                    wish_delta = parse_int(raw_d)
                m_prev = re.search(r"(\d{4}-\d{2}-\d{2})\s*は\s*([\d,]+)", v)
                if m_prev:
                    wish_previous_date = m_prev.group(1)
                    wish_count_previous = parse_int(m_prev.group(2))

    # 설명문
    desc_el = soup.select_one("section.desc p")
    description_ja = desc_el.get_text(strip=True) if desc_el else None

    # 날짜별 위시 카운트 전체 이력 (SVG)
    wish_history: List[Dict[str, Any]] = []
    svg = soup.select_one("section.trend svg")
    if svg:
        dates = [t.get_text(strip=True) for t in svg.select("text.d")]
        vals = [parse_int(t.get_text(strip=True)) for t in svg.select("text.v")]
        for d_str, val in zip(dates, vals):
            if d_str and val is not None:
                wish_history.append({"date": d_str, "wish_count": val})

    # 동일 가챠 관련 아이템 수 (참고 정보)
    related_items_count = 0
    for sec in soup.find_all("section"):
        h2 = sec.find("h2")
        if h2 and "同じガチャ" in h2.get_text():
            related_items_count = len(sec.find_all("a"))

    return {
        "name_ja_page": name_ja,
        "image_url_page": image_url,
        "wish_count_page": wish_count,
        "category_rank": category_rank,
        "category_total_items": category_total_items,
        "overall_rank": overall_rank,
        "overall_total_items": overall_total_items,
        "rarity_page": info_raw.get("レアリティ"),  # N(なし)인 경우 페이지에 미표시 -> None
        "category_path_page": info_raw.get("カテゴリ"),
        "gacha_name_page": info_raw.get("入手方法"),
        "gacha_page_url": gacha_page_url,
        "sale_period_raw": info_raw.get("販売期間"),
        "sale_start_date_page": sale_start_date,
        "sale_end_date_page": sale_end_date,
        "observed_date_page": info_raw.get("調査日"),
        "previous_overall_rank": previous_overall_rank,
        "overall_rank_delta": overall_rank_delta,
        "wish_delta_page": wish_delta,
        "wish_previous_date": wish_previous_date,
        "wish_count_previous": wish_count_previous,
        "description_ja_page": description_ja,
        "wish_count_history": wish_history,
        "same_gacha_related_count": related_items_count,
        "dl_info_raw": info_raw,
    }


def scrape_selected_details(
    selected_path: Path,
    html_cache_dir: Path,
    raw_out_path: Path,
    urls_out_path: Path,
) -> int:
    with selected_path.open("r", encoding="utf-8") as f:
        selected = json.load(f)

    html_cache_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    url_list = []
    raw_records = []
    newly_fetched = 0

    for idx_i, item in enumerate(selected, 1):
        item_id = item["item_id"]
        url = item["detail_url"]
        safe_name = item_id.replace("/", "_") + ".html"
        cache_file = html_cache_dir / safe_name

        if cache_file.exists():
            html = cache_file.read_text(encoding="utf-8")
            crawled_at = datetime.fromtimestamp(cache_file.stat().st_mtime, tz=KST).isoformat()
        else:
            time.sleep(REQUEST_DELAY_SEC)
            resp = session.get(url, timeout=25)
            if resp.status_code in (403, 429):
                raise RuntimeError(
                    f"Access restricted ({resp.status_code}) at {url}. Stopping per policy."
                )
            resp.raise_for_status()
            html = resp.text
            cache_file.write_text(html, encoding="utf-8")
            crawled_at = datetime.now(tz=KST).isoformat()
            newly_fetched += 1

        parsed = parse_detail_html(html, url)

        url_list.append(
            {
                "item_id": item_id,
                "name_ja": item["name_ja"],
                "rarity": item["rarity"],
                "acquisition_channel": item["acquisition_channel"],
                "normalized_category": item["normalized_category"],
                "detail_url": url,
            }
        )

        raw_records.append(
            {
                "item_id": item_id,
                "detail_url": url,
                "crawled_at": crawled_at,
                "from_index_and_detail_json": item,
                "from_detail_html": parsed,
            }
        )

        if idx_i % 20 == 0:
            print(f"Processed {idx_i}/{len(selected)} items (newly fetched: {newly_fetched})")

    urls_out_path.parent.mkdir(parents=True, exist_ok=True)
    with urls_out_path.open("w", encoding="utf-8") as f:
        json.dump(url_list, f, ensure_ascii=False, indent=2)

    raw_out_path.parent.mkdir(parents=True, exist_ok=True)
    with raw_out_path.open("w", encoding="utf-8") as f:
        json.dump(raw_records, f, ensure_ascii=False, indent=2)

    print(f"Completed all {len(raw_records)} items (newly fetched: {newly_fetched}).")
    return len(raw_records)


if __name__ == "__main__":
    base = Path("/working_dir/c_c572845f2cd28a12/artifacts/file_generation/ttl=63d/intermediate")
    proj = base / "livly_dataset"
    scrape_selected_details(
        selected_path=base / "selected_candidates.json",
        html_cache_dir=base / "cache" / "item_pages",
        raw_out_path=proj / "items_raw.json",
        urls_out_path=proj / "selected_item_urls.json",
    )
