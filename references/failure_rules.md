# Failure Rules

## Stop Immediately

Stop the whole run when any page or command reports:

- CAPTCHA or security verification
- HTTP 403 or 429
- environment abnormality
- requests are too frequent
- access denied
- a request to verify in the browser

Save the manifest, set a two-hour cooldown, and ask the user to open Chrome and complete the visible verification. Do not retry in the same run.

## Retry Once

Retry once only for an ordinary timeout, temporary connection reset, or browser command failure that contains no blocking signal. Wait at least 30 seconds before retrying. Two consecutive ordinary failures pause the run and require inspection.

## Needs Manual Link

Use `needs_manual` when:

- Sogou returns only a redirect or snippet and it cannot be restored to `mp.weixin.qq.com`.
- The user provides only a screenshot, mini-program code, title, or account name.
- Public search finds no matching direct article link.

Keep the title, publisher, date, snippet, and Sogou link as leads. Never label them as full article content.

## Invalid or Deleted

Do not retry a page that clearly says the article was deleted or does not exist. Record it as `failed` with the visible reason.

## Safe Resume

Resume only after the user says browser verification is complete. Use `--clear-cooldown` once, keep the same output directory, and process a direct article link first. If the block appears again, stop and extend the pause rather than changing accounts or networks.

## Prohibited Workarounds

Do not rotate proxies, accounts, browser fingerprints, or cookies. Do not automate CAPTCHA solving, copy another user's session, or increase concurrency to compensate for failures.
