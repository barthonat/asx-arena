# Security notes

## Why a public copy can't reach your computer

- The arena runs on GitHub's servers, not on your computer. Nothing in this repository connects to your machine, and your machine never connects to it unless you choose to clone and run it yourself.
- The repository holds no passwords, keys or personal data: only code, public market data and hypothetical portfolios.
- Someone who copies (forks) the project gets their own copy. They can't change yours, can't run your workflows, and can't read your secrets.

## Protections in place

| Area | Protection |
| --- | --- |
| API key | `ANTHROPIC_API_KEY` is stored as an encrypted GitHub Actions secret. GitHub masks it in logs, and it is never written to files or the dashboard. |
| Who can run workflows | Workflows run only on schedules or when started by you (`workflow_dispatch`). None run on pull requests, so outsiders can't trigger code with your secrets. |
| Workflow permissions | Each workflow asks only for what it needs: writing results, deploying the page, starting the publish workflow. |
| Dashboard | Strict Content Security Policy: only the page's own scripts can run, so a malicious headline or announcement can't inject code. All outside text is escaped, and only `http(s)` links are allowed. Links open with `noopener noreferrer`. |
| Untrusted news fed to Claude | Claude has no tools. Its answers are only accepted as fixed labels (`halt`, `bad`, `good`, `neutral`) and impact scores clipped to -2..+2. The worst a manipulated headline can do is trigger a hypothetical paper trade, and buys are limited to stocks already on a watchlist. |
| Code | No `eval`, `pickle`, shell commands built from data, or downloads that get executed. Data is parsed only as JSON, CSV or RSS. |
| Dependencies | Exact versions in `requirements.txt`, so a compromised future release can't install itself. Update deliberately and run the tests. |

## What you should do

1. **Turn on two-factor authentication** for your GitHub account (Settings → Password and authentication). Whoever controls your account controls this code.
2. **Limit the Claude GitHub app** to this repository only (github.com/settings/installations → Claude → Only select repositories).
3. **Don't merge pull requests from strangers.** You can turn off pull requests in Settings → General if you like.
4. **Keep real holdings out of this public repository.** Move to a private repository, or run locally, before adding anything personal.
5. **If you run it on your own computer,** only run code from your own repository, and read changes before running them, as with any script.
