---
name: weixin-article-collector
description: Search for and collect public WeChat Official Account articles with OpenCLI and a user-owned Chrome session. Use when Codex is asked to search WeChat articles, fetch one or more mp.weixin.qq.com links, recover direct article links from Sogou Weixin results, download article text and images, or run a cautious recurring collection that must stop for CAPTCHA, rate limits, or browser verification.
---

# Weixin Article Collector

Collect public articles without attempting to bypass access controls. Treat Sogou search results as discovery leads, not complete articles.

## Workflow

1. Run the environment check before the first collection on a machine:

   ```bash
   python3 <skill-dir>/scripts/check_environment.py --json
   ```

2. If the check fails, read [references/setup.md](references/setup.md). Ask the user to connect the OpenCLI Chrome extension. Never request or copy another person's browser profile, cookies, or account.

3. Prefer user-provided `mp.weixin.qq.com` article links. For direct links, run:

   ```bash
   python3 <skill-dir>/scripts/collect_articles.py \
     --url "https://mp.weixin.qq.com/s/ARTICLE_ID" \
     --output <output-dir> --json
   ```

4. For keyword discovery, run one or more `--query` arguments. Keep the default one page; use at most two pages:

   ```bash
   python3 <skill-dir>/scripts/collect_articles.py \
     --query "关键词一" --query "关键词二" \
     --pages 1 --output <output-dir> --json
   ```

5. Read the generated manifest. Report four counts in plain language: successfully collected, skipped from cache, needs a direct link, and blocked/failed.

6. Treat an item as fully collected only when a local article file exists and contains real article content. A search title, Sogou snippet, HTTP 200, or redirect link alone is not full content.

7. When the script returns exit code `3`, stop. Read [references/failure_rules.md](references/failure_rules.md), tell the user exactly what appeared, and ask them to complete the browser verification. Resume only after the user confirms it is complete:

   ```bash
   python3 <skill-dir>/scripts/collect_articles.py \
     --clear-cooldown --url "<direct-link>" \
     --output <same-output-dir> --json
   ```

## Required Rules

- Use one browser operation at a time.
- Keep at least 10 seconds between browser operations; retain the script default of 15 seconds unless the site is more restrictive.
- Search at most two result pages and download at most 20 new articles per run.
- Reuse the persistent browser session and local cache.
- Stop immediately for CAPTCHA, 403, 429, environment errors, access-frequency warnings, or explicit verification pages.
- Retry an ordinary connection failure at most once. Never retry an explicit block in the same run.
- Mark unresolved Sogou links as `needs_manual`; do not present snippets as article text.
- Do not use proxy rotation, account rotation, CAPTCHA solving, stealth browser modifications, or copied cookies.
- Do not schedule collection more frequently than once per hour. Prefer every eight hours for unattended monitoring.

## Public-Web Fallback

If a Sogou result cannot be restored to a direct WeChat link, search the public web by exact title and publisher. Only accept a matching `mp.weixin.qq.com` URL. If none is found, keep the item as `needs_manual` and ask the user for the direct link.

## User Report

Lead with the result. Tell the user what was collected, what needs their help, and whether the run stopped to protect their browser session. Do not dump command logs unless requested. Explicitly say they do not need to share credentials or repeatedly log in.
