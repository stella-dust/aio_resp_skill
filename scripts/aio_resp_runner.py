import argparse
import html
import json
import os
import random
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlparse

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright


def load_prompts(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("prompts", [])


def build_search_urls(prompts):
    items = []
    for p in prompts:
        pid = p.get("id")
        q = p.get("prompt", "")
        if pid is None or not q:
            continue
        q_enc = quote_plus(q)
        url = f"https://www.google.com/search?q={q_enc}&udm=50&aep=11"
        items.append({"id": int(pid), "url": url})
    return items


def write_search_urls(items, path: Path):
    lines = []
    lines.append(f"Total {len(items)} prompts to process")
    lines.append("")
    lines.append("=" * 80)
    lines.append("Search URL list (process in order):")
    lines.append("=" * 80)
    lines.append("")
    for i, it in enumerate(items, start=1):
        lines.append(f"{i}. ID {it['id']}:")
        lines.append(f"   URL: {it['url']}")
        lines.append("")
    lines.append("=" * 80)
    path.write_text("\n".join(lines), encoding="utf-8")


def parse_search_urls(path: Path):
    text = path.read_text(encoding="utf-8", errors="ignore")
    items = []
    id_re = re.compile(r"\bID\s+(\d+):")
    url_re = re.compile(r"\bURL:\s*(https?://\S+)")

    cur_id = None
    for line in text.splitlines():
        m_id = id_re.search(line)
        if m_id:
            cur_id = int(m_id.group(1))
            continue
        m_url = url_re.search(line)
        if m_url and cur_id is not None:
            items.append({"id": cur_id, "url": m_url.group(1)})
            cur_id = None
    return items


def hostname(url: str) -> str:
    try:
        return urlparse(url).hostname or ""
    except Exception:
        return ""


def normalize_url(url: str) -> str:
    if not url:
        return ""
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("/url?"):
        url = "https://www.google.com" + url
    try:
        parsed = urlparse(url)
    except Exception:
        return url
    if parsed.netloc.endswith("google.com") and parsed.path == "/url":
        qs = parse_qs(parsed.query)
        real = qs.get("q", [""])[0]
        if real:
            return real
    return url


def copy_profile(src_root: Path, profile_name: str, dest_root: Path, refresh: bool = False):
    dest_root.mkdir(parents=True, exist_ok=True)
    src_profile = src_root / profile_name
    dest_profile = dest_root / profile_name
    if refresh and dest_profile.exists():
        shutil.rmtree(dest_profile, ignore_errors=True)

    if not dest_profile.exists():
        ignore_dirs = {
            "Cache",
            "Code Cache",
            "GPUCache",
            "GrShaderCache",
            "ShaderCache",
            "Service Worker",
            "Media Cache",
            "Storage",
            "Crashpad",
        }

        def ignore(path, names):
            return {n for n in names if n in ignore_dirs}

        try:
            shutil.copytree(src_profile, dest_profile, ignore=ignore, dirs_exist_ok=True)
        except shutil.Error as e:
            msg = str(e)
            msg_safe = msg.encode("ascii", errors="ignore").decode("ascii")
            print(f"[profile-copy] partial copy with errors (non-ascii stripped): {msg_safe}")

    local_state = src_root / "Local State"
    if local_state.exists():
        shutil.copy2(local_state, dest_root / "Local State")


def is_captcha_page(page) -> bool:
    try:
        html_txt = page.content().lower()
    except Exception:
        return False
    signals = [
        "unusual traffic",
        "recaptcha",
        "our systems have detected",
        "verify that you are not a robot",
        "我们的系统检测到",
        "人机识别",
    ]
    return any(s in html_txt for s in signals)


def wait_for_human(page, max_wait=180):
    start = time.time()
    while time.time() - start < max_wait:
        if not is_captcha_page(page):
            return True
        time.sleep(2)
    return False


def click_if_present(page, locator, timeout_ms=1500):
    try:
        if locator.count() == 0:
            return False
        locator.first.click(timeout=timeout_ms)
        return True
    except Exception:
        return False


def dismiss_consent(page):
    candidates = [
        page.get_by_role("button", name=re.compile(r"Accept all|I agree|Agree|Accept", re.I)),
        page.get_by_role("button", name=re.compile(r"Accept.*cookies", re.I)),
        page.get_by_role("button", name=re.compile(r"I accept", re.I)),
    ]
    for loc in candidates:
        if click_if_present(page, loc):
            time.sleep(0.5)
            return True
    return False


def find_ai_root(page):
    loc = page.locator("[data-xid='aim-mars-turn-root']").first
    if loc.count() > 0:
        return loc
    return page.locator("body").first


def extract_answer_text(root_loc, prompt_text: str):
    try:
        text = root_loc.inner_text().strip()
    except Exception:
        text = ""
    if not text:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    drop = {"searching", "thinking"}
    lines = [ln for ln in lines if ln.lower() not in drop]
    if prompt_text:
        lines = [ln for ln in lines if ln.strip() != prompt_text.strip()]
    for i, ln in enumerate(lines):
        if re.match(r"^\d+\s+sites$", ln, re.I):
            lines = lines[:i]
            break
    return "\n".join(lines).strip()


def apply_citations(text: str, references):
    if not text or not references:
        return text
    ids = sorted({ref["id"] for ref in references if isinstance(ref.get("id"), int)})
    if not ids:
        return text
    if any(f"[{i}]" in text for i in ids):
        return text
    return text + " " + "".join(f"[{i}]" for i in ids)


def open_sources_panel(page, root=None):
    scope = root if root is not None else page
    btn = scope.get_by_role("button", name=re.compile(r"View related links", re.I))
    if btn.count():
        try:
            btn.first.click(timeout=2000)
            time.sleep(0.8)
            return True
        except Exception:
            return False
    btn = page.get_by_role("button", name=re.compile(r"View related links", re.I))
    if btn.count():
        try:
            btn.first.click(timeout=2000)
            time.sleep(0.8)
            return True
        except Exception:
            return False
    return False


def parse_sv6kpe_sources(raw_html: str):
    sources = []
    matches = re.findall(r"Sv6Kpe(\[.*?\])-->", raw_html, re.S)
    for m in matches:
        data_str = html.unescape(m)
        if not data_str.startswith("["):
            continue
        try:
            data = json.loads(data_str)
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for item in data:
            if not (isinstance(item, list) and len(item) >= 2 and isinstance(item[1], list)):
                continue
            details = item[1]
            if len(details) < 6:
                continue
            title = details[0] if isinstance(details[0], str) else ""
            snippet = details[1] if isinstance(details[1], str) else ""
            url = details[5] if isinstance(details[5], str) else ""
            url = normalize_url(url)
            if not url.startswith("http"):
                continue
            attribution = ""
            if isinstance(details[4], list) and details[4]:
                attribution = details[4][0]
            if not attribution:
                attribution = hostname(url)
            src_id = None
            if len(details) > 8 and isinstance(details[8], str) and details[8].isdigit():
                src_id = int(details[8])
            sources.append(
                {
                    "id": src_id,
                    "title": title or url,
                    "url": url,
                    "attribution": attribution,
                    "snippet": snippet,
                }
            )
    return sources


def extract_sources(page):
    sources = []
    candidates = page.locator("[data-crb-el]")
    if candidates.count() == 0:
        try:
            html_snip = page.content()
            sources.extend(parse_sv6kpe_sources(html_snip))
        except Exception:
            pass
    else:
        for i in range(candidates.count()):
            html_snip = candidates.nth(i).inner_html()
            sources.extend(parse_sv6kpe_sources(html_snip))
    seen = {}
    for src in sources:
        u = src.get("url")
        if not u or u in seen:
            continue
        seen[u] = src
    return list(seen.values())


def build_references_from_sources(sources):
    references = []
    used_ids = set()
    next_id = 1
    for src in sources:
        rid = src.get("id")
        if not isinstance(rid, int) or rid in used_ids:
            while next_id in used_ids:
                next_id += 1
            rid = next_id
        used_ids.add(rid)
        references.append(
            {
                "id": rid,
                "type": "webpage",
                "title": src.get("title") or src.get("url"),
                "url": src.get("url"),
                "attribution": src.get("attribution") or hostname(src.get("url", "")),
                "snippet": src.get("snippet") or "",
            }
        )
    return references


def build_prompt_block(prompt_obj):
    if not isinstance(prompt_obj, dict):
        return {"content": ""}
    out = {
        "id": prompt_obj.get("id"),
        "content": prompt_obj.get("prompt", ""),
    }
    for k, v in prompt_obj.items():
        if k in {"id", "prompt"}:
            continue
        out[k] = v
    return out


def build_response_schema(prompt_obj, answer_text: str, citations, sources, error=None, locale="en-US", country="United States", region="US"):
    now = datetime.now().astimezone()
    today = now.strftime("%Y-%m-%d")
    now_iso = now.isoformat(timespec="seconds")
    tz = now.strftime("%z")
    tz_fmt = f"{tz[:3]}:{tz[3:]}" if tz else ""
    out = {
        "run_info": {
            "title": "Google Search (AI Mode)",
            "model": "Google AIO",
            "date": today,
            "datetime_local": now_iso,
            "timezone": tz_fmt,
            "country": country,
            "region": region,
            "locale": locale,
        },
        "prompt": build_prompt_block(prompt_obj),
        "response": {
            "final_answer": answer_text,
            "citations": citations,
        },
        "sources": {
            "web_pages": sources,
        },
    }
    if error:
        out["error"] = error
    return out


def is_failure_payload(payload):
    if payload.get("error"):
        return True
    response = payload.get("response", {})
    sources = payload.get("sources", {})
    final_answer = (response.get("final_answer") or "").strip()
    citations = response.get("citations") or []
    web_pages = sources.get("web_pages") or []
    if not final_answer:
        return True
    if not citations:
        return True
    if not web_pages:
        return True
    return False


def pick_items(items, ids=None, limit=None):
    if ids:
        ids_set = {int(x) for x in ids}
        items = [it for it in items if it["id"] in ids_set]
    if limit is not None:
        items = items[: limit]
    return items


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompts", default="prompts.json")
    parser.add_argument("--out", default="aio_resp_outputs")
    parser.add_argument("--search-urls", default="")
    parser.add_argument("--user-data-dir", default=str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"))
    parser.add_argument("--profile", default="Default")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--ids", default="")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--no-profile-copy", action="store_true")
    parser.add_argument("--refresh-profile-copy", action="store_true")
    parser.add_argument("--locale", default="en-US")
    parser.add_argument("--country", default="United States")
    parser.add_argument("--region", default="US")
    args = parser.parse_args()

    prompts_path = Path(args.prompts).resolve()
    out_dir = Path(args.out).resolve()
    resp_dir = out_dir / "responses"
    profile_copy_dir = out_dir / ".chrome_profile"

    out_dir.mkdir(parents=True, exist_ok=True)
    resp_dir.mkdir(parents=True, exist_ok=True)

    prompts = load_prompts(prompts_path)
    prompts_map = {int(p.get("id")): p for p in prompts if p.get("id") is not None}

    if args.search_urls:
        items = parse_search_urls(Path(args.search_urls))
    else:
        items = build_search_urls(prompts)
        write_search_urls(items, out_dir / "search_urls.txt")

    ids = [i for i in re.split(r"[,\s]+", args.ids.strip()) if i]
    items = pick_items(items, ids=ids if ids else None, limit=args.limit)

    user_data_dir = Path(args.user_data_dir)
    if args.no_profile_copy:
        launch_user_dir = user_data_dir
    else:
        copy_profile(user_data_dir, args.profile, profile_copy_dir, refresh=args.refresh_profile_copy)
        launch_user_dir = profile_copy_dir

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(launch_user_dir),
            channel="chrome",
            headless=args.headless,
            viewport={"width": 1280, "height": 900},
            args=[
                "--disable-blink-features=AutomationControlled",
                f"--profile-directory={args.profile}",
            ],
        )
        page = context.new_page()

        def fetch_one(it):
            pid = it["id"]
            url = it["url"]
            prompt_obj = prompts_map.get(pid, {})
            prompt_text = prompt_obj.get("prompt", "")

            out_path = resp_dir / f"response_id_{pid}.json"

            err = None
            answer_text = ""
            refs = []
            sources = []

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
                time.sleep(2.5)
                dismiss_consent(page)

                if is_captcha_page(page):
                    print(f"[{pid}] CAPTCHA detected. Please solve it in the browser window.")
                    wait_for_human(page, max_wait=240)

                page.wait_for_timeout(4000)
                try:
                    page.wait_for_selector("[data-xid='aim-mars-turn-root']", timeout=5000)
                except Exception:
                    pass

                ai_root = find_ai_root(page)
                answer_text = extract_answer_text(ai_root, prompt_text)

                opened = open_sources_panel(page, ai_root)
                if opened:
                    time.sleep(1.0)
                sources_raw = extract_sources(page)
                sources = [
                    {
                        "title": s.get("title"),
                        "url": s.get("url"),
                        "attribution": s.get("attribution"),
                        "snippet": s.get("snippet"),
                    }
                    for s in sources_raw
                ]
                refs = build_references_from_sources(sources_raw)
                answer_text = apply_citations(answer_text, refs)

                time.sleep(1.0 + random.random())

            except PlaywrightTimeoutError as e:
                err = f"timeout: {e}"
            except Exception as e:
                err = f"error: {type(e).__name__}: {e}"

            payload = build_response_schema(
                prompt_obj=prompt_obj,
                answer_text=answer_text,
                citations=refs,
                sources=sources,
                error=err,
                locale=args.locale,
                country=args.country,
                region=args.region,
            )

            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[{pid}] wrote {out_path}{' (error)' if err else ''}")
            return payload

        failed = []
        for it in items:
            payload = fetch_one(it)
            if is_failure_payload(payload):
                failed.append(it)

        max_retries = 2
        for attempt in range(max_retries):
            if not failed:
                break
            print(f"[retry] attempt {attempt + 1} for {len(failed)} failures")
            still_failed = []
            for it in failed:
                payload = fetch_one(it)
                if is_failure_payload(payload):
                    still_failed.append(it)
            failed = still_failed

        if failed:
            ids_left = ",".join(str(it["id"]) for it in failed)
            print(f"[retry] remaining failures: {ids_left}")

        context.close()


if __name__ == "__main__":
    main()
