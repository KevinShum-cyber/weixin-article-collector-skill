# Setup

## User-installed requirements

The following do not travel with the Skill and must be installed on each machine:

1. Node.js and OpenCLI:

   ```bash
   npm install -g @jackwener/opencli
   ```

   The bundled scripts also require Python 3.9 or newer.

2. Chrome or Chromium.

3. The OpenCLI Browser Bridge extension. Download it from the official OpenCLI releases page:

   `https://github.com/jackwener/opencli/releases`

   Open `chrome://extensions/`, enable Developer Mode, choose **Load unpacked**, and select the downloaded extension folder.

4. Confirm the connection:

   ```bash
   opencli doctor
   ```

   Continue only when the daemon, extension, and connectivity checks pass.

## Install the Skill

Copy the complete `weixin-article-collector` folder to:

```text
~/.codex/skills/weixin-article-collector
```

Restart Codex after installation. Do not copy another person's Chrome profile, browser cookies, or login data.

## Quick Test

Check the machine without opening any website:

```bash
python3 ~/.codex/skills/weixin-article-collector/scripts/check_environment.py
```

Preview a run without making network requests:

```bash
python3 ~/.codex/skills/weixin-article-collector/scripts/collect_articles.py \
  --query "测试关键词" --output ./weixin-test --dry-run --json
```

## What the Skill Produces

- `articles/`: article files and downloaded images created by OpenCLI.
- `manifests/`: a timestamped record for every run.
- `state.json`: successful-link cache and temporary cooldown state.
- `collector.lock`: prevents two collections from running at the same time; it is removed when the run ends.

The Skill does not create a recurring task by itself. Configure Codex automation or the operating system scheduler separately, with an interval of at least one hour and preferably eight hours.
