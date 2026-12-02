# SEO Pipeline

The SEO pipeline turns your page, competitor pages and the search results for
your queries into a **publication-ready page draft** plus a plan of concrete
edits for your existing page.

::: warning Availability
As of **2 December 2026** the SEO pipeline is available to a limited number of
accounts; access is enabled by the Unihra team. `seo_access()` shows whether it
is enabled for your key. Credits are reserved when a run starts and charged
only for a fully completed run; failed, cancelled and partial runs are free.
:::

## Quick start

```python
from unihra import UnihraClient

client = UnihraClient(api_key="YOUR_KEY")
print(client.seo_access())          # {'enabled': True, 'cost': 25}

report = client.seo_run(
    own_page="https://example.com/coffee-beans",
    competitors=["https://rival-1.com/beans", "https://rival-2.com/coffee"],
    queries=["coffee beans", "buy coffee beans"],
    lang="en",
    verbose=True,                    # progress bar with the current stage
)

print(report["document"]["title"])
print(report["document"]["text"])    # full draft in Markdown
```

A run usually takes **10–40 minutes**. `seo_run()` starts the task and waits
for it; for long-running jobs prefer the non-blocking flow below.

## Non-blocking flow

```python
task_id = client.seo_start(
    own_page="https://example.com/coffee-beans",
    competitors=["https://rival-1.com/beans"],
    queries=["coffee beans"],
    page_type="auto",                # 'auto' | 'niche' | 'pillar' | 'hub'
    gsc_csv="search_console.csv",    # optional Search Console export
)

status = client.seo_status(task_id)
# {'status': 'PROGRESS', 'progress': 64,
#  'stage': {'stage_index': 6, 'stage_total': 8,
#            'stage_label': 'Target document composition',
#            'activity': 'Writing the main sections'}, ...}

report = client.seo_wait(task_id, timeout=3600)
markdown = client.seo_markdown(task_id)
```

Live progress is also available as a stream:

```python
for event in client.seo_stream(task_id):
    print(event["state"], event.get("progress"), (event.get("details") or {}).get("activity"))
```

Stop a run you no longer need (nothing is charged):

```python
client.seo_cancel(task_id)
```

List your runs:

```python
client.seo_list(limit=10)
```

## Inputs

| Parameter | Description |
| --- | --- |
| `own_page` | URL of the page to write or improve. |
| `competitors` | Competitor page URLs, up to 20 (3–10 recommended). |
| `queries` | Target search queries, up to 30. |
| `page_type` | `auto` (recommended) detects the scope from the pages. |
| `lang` | `ru` or `en`. |
| `url_cookies` | Optional `{url: "cookie header"}` for pages behind age gates or login. |
| `gsc_csv` | Optional Search Console performance export (CSV path or bytes, up to 20 MB). |

## Report

| Key | Content |
| --- | --- |
| `execution.state` | `complete` or `partial`. |
| `readiness` | `ready_to_publish`, plus issues with a severity and an explanation. |
| `document` | `title`, `meta_description`, `h1`, `lead`, `sections`, `faq`, `text` (Markdown), `word_count`. |
| `changes` | Concrete edits for your current page: action, location, instruction, reason, priority, source URLs. |
| `comparison` | Topics with excerpts from your page and from competitor pages. |
| `questions` | Questions to clarify with the page owner. |
| `coverage` | Entities and topics the document covers. |
| `outline` | Section plan of the document. |
| `evidence.facts` | Statements the document relies on, with their source page. |
| `sources` | Which pages were read and which could not be fetched. |

## Save as tables

Every report section can be turned into a table:

```python
df = client.get_seo_dataframe(report, "changes")       # pandas DataFrame
print(df[["action", "location", "instruction", "priority"]])

client.save_seo_report(report, "seo_report.xlsx")       # one Excel sheet per section
client.save_seo_report(report, "page.md")               # the page draft only
```

| Section | Columns |
| --- | --- |
| `document` | `field`, `value` — title, meta description, H1, lead, word count, status |
| `sections` | `position`, `h2`, `text`, `h3` |
| `faq` | `question`, `answer` |
| `changes` | `action`, `location`, `instruction`, `reason`, `priority`, `source_urls` |
| `comparison` | `topic`, `url`, `is_own_page`, `state`, `excerpt` |
| `questions` | `question`, `location` |
| `facts` | `statement`, `source`, `verified_at` |
| `sources` | `url`, `is_own_page`, `included`, `status_code`, `content_words`, `reason` |
| `issues` | `severity`, `title`, `detail` |
| `topics` | `topic`, `priority`, `search_share`, `competitor_coverage`, `coverage_known` |
| `entities` | `name`, `role`, `variants` |

Excel export needs `pip install "unihra[report]"`.

## Errors

| Exception | When |
| --- | --- |
| `InsufficientCreditsError` (402) | The balance does not cover a run. |
| `UnihraApiError` (403) | The pipeline is not enabled for the account. |
| `UnihraApiError` (429) | Too many runs in progress or too many requests. |
| `UnihraApiError` | The run failed or was cancelled (`seo_wait`). |
