---
name: aio-resp-skill
description: "Collect Google AI Mode (AIO) responses and sources from a prompts.json test set. Use when a user runs /aio_resp to crawl Google AI answers, citations, and sources into per-ID JSON files with the response_template schema."
---

# AIO Response Collection Skill

## Workflow (primary)

1. **Locate prompts.json** (or ask for its path).
2. **Generate search URLs** from each prompt (udm=50, aep=11).
3. **Copy local Chrome profile** to an isolated `.chrome_profile` under the output folder.
4. **Run the crawler** to fetch AI Mode responses and related links.
5. **Auto‑retry failures** (missing answer/citations/sources).
6. **Report remaining failures** and provide rerun command with `--ids`.

## Quick Start (default)

Run from the project folder that contains `prompts.json`:

```powershell
python aio-resp-skill/scripts/aio_resp_runner.py --prompts prompts.json --out aio_resp_outputs
```

Output:

- `aio_resp_outputs/responses/response_id_<id>.json` (one file per prompt)
- `aio_resp_outputs/search_urls.txt` (generated URL list)

No bundle file, no raw HTML.

## Required Inputs

- `prompts.json` with the same schema as the provided example (id, prompt, metadata fields).

## Output Schema

See `references/response_template.jsonc` for the response format. The script:

- Uses `prompt.prompt` as `prompt.content`
- Copies all other prompt metadata into `prompt.*`
- Writes `response.final_answer` with citations appended at the end
- Populates `response.citations` and `sources.web_pages`

## Failure Definition & Retry

A response is considered failed if:

- `response.final_answer` is empty, **or**
- `response.citations` is empty, **or**
- `sources.web_pages` is empty, **or**
- an `error` field is present

The runner retries failures twice automatically. Remaining failures are printed as IDs for manual rerun:

```powershell
python aio-resp-skill/scripts/aio_resp_runner.py --prompts prompts.json --out aio_resp_outputs --ids 3,7
```

## Notes / Operational Tips

- **Captcha**: If Google shows a captcha, solve it in the opened Chrome window.
- **History**: The crawler uses a copied Chrome profile, so it will not pollute real browsing history.
- **Chrome must be closed** for best profile copy.

## Resources

- `scripts/aio_resp_runner.py` — primary runner
- `references/response_template.jsonc` — output schema
