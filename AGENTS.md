# Glass Industry Intelligence Radar

## Project purpose
This is an independent, personal, public-source glass industry intelligence project.

It must not contain:
- IKEA or IKEA branding
- IKEA internal information
- IKEA supplier, cost, project, specification, email or meeting data
- company-confidential information
- wording that implies the site is an official corporate tool

The system collects and analyses only publicly accessible internet information.

## Product principle
No insight without evidence.

The evidence chain is:
Original public source → Signal → Evidence cluster → Theme / Trend → Trend assessment → Monthly intelligence report

Every Signal and Trend must remain traceable to its original public sources.

## User experience
Preserve the existing Glass / Radar V4 design and information architecture.
Do not redesign the website as a copy of Plastic Signal Weekly or another publication.

The UI should remain:
- clean
- evidence-led
- analytical
- easy to explore
- responsive on desktop and mobile

Retain:
- Overview
- Latest Signals
- Trend Map
- Watchlist
- Monthly Outlook
- 90D / 12M / 3Y switching
- Trend → Supporting Signals → Signal detail navigation
- Back-to-theme navigation
- original-source links
- distinction between fact and AI interpretation

## Signal detail structure
Every Signal must answer:
- What changed?
- Why does it matter?
- Practical implication
- What to watch next?

Also display separately:
- Fact reported by source
- AI interpretation, clearly labelled
- publication date
- organisation
- region
- source type
- source quality
- maturity
- confidence
- original source URL

Never invent a number, date, company, project or claim.
Announcements are not operating evidence. Patents are not proof of commercial readiness. Marketing claims are not independent validation.

## Dynamic theme discovery
Do not maintain a fixed list of trends.
Existing themes may be used when supported by evidence, but new Signals must be allowed to form new Candidate Themes.

A newly discovered Theme may be automatically published as Emerging only when all conditions are met:
- at least 3 independent Signals
- at least 2 distinct Organisations
- at least 2 Primary Sources
- semantic coherence >= 0.78

Independence must be based on underlying evidence families, not only different URLs.
Multiple media articles repeating one company announcement count as one evidence family.

Theme lifecycle:
Candidate → Emerging → Accelerating → Mature → Weakening → Dormant

Do not delete historical themes. Remove weak or dormant themes from the leading display while retaining their history.
The homepage must show the current top themes based on evidence, rather than a permanently fixed set.

## Evidence Strength
Trend scores must be derived from:
- independent Signal count
- organisation diversity
- primary-source quality
- commercial or operational maturity
- recency and momentum

Scores must not be invented directly by the model.
Use deterministic code for scoring wherever possible. Use AI for classification, semantic clustering and interpretation.

## AI model routing
Use Gemini free-tier models through Google's OpenAI-compatible API (with provider-agnostic environment variable overrides if switched later).

Environment variables:
- `GEMINI_API_KEY`
- `AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`
- `AI_FAST_MODEL=gemini-3.5-flash-lite`
- `AI_REASONING_MODEL=gemini-3.8-flash`

Use the fast model for:
- relevance filtering
- metadata extraction
- structured Signal classification
- first-pass summarisation
- What changed?
- source-grounded JSON extraction

Use the reasoning model for:
- candidate-theme clustering
- synonym and overlap resolution
- cross-Signal reasoning
- Why does it matter?
- Practical implication
- What to watch next?
- trend interpretation
- monthly report synthesis

All model outputs used by code must use validated structured JSON. Retry safely on empty, truncated, rate-limited (`429`) or invalid JSON. No model API key may appear in frontend code.

## Collection behaviour
Use public sources only.

Respect:
- `robots.txt`
- reasonable request rate
- source terms and access restrictions
- paywalls and login restrictions
- copyright

Do not bypass authentication, paywalls, CAPTCHAs or anti-bot controls. Do not republish full articles. Store only metadata, concise source-grounded facts, AI summaries and original links.

Prioritise:
- official company releases
- government and EU sources
- industry associations
- research institutions and papers
- patents
- reputable specialist industry media

Reject:
- job pages
- event promotion
- generic company marketing
- product pages without a new development
- duplicate stories
- undated overview pages
- unsupported claims

## Schedule
The automated collection pipeline must run:
- weekly every Monday at 08:00 CET (`0 7 * * 1` UTC; 09:00 CEST during summer DST)
- on the 1st day of every month at 08:00 CET (`0 7 1 * *` UTC; 09:00 CEST during summer DST)

GitHub Actions cron:
- `0 7 * * 1`
- `0 7 1 * *`

The weekly Monday run (when not the 1st of the month):
- discovers new public evidence
- updates Signals
- updates Themes
- recalculates Evidence Strength
- updates watch items
- does NOT generate a new formal monthly report

The 1st-day run:
- performs the same collection and trend update
- generates and publishes the report for the previous complete calendar month
- archives older reports automatically

Monthly report generation must be idempotent.

## Monthly report
The homepage displays only the latest completed monthly report.
Older reports are accessible through a report-history or archive list.

A monthly report should contain:
- Executive Summary
- most important changes during the completed month
- trend movement versus the previous period
- newly qualified Emerging Themes
- weakening or dormant Themes
- selected decision-relevant Signals
- original-source links
- what to watch in the next month

Do not force conclusions when evidence is insufficient. State uncertainty explicitly.

## Automation
The project is fully autonomous.
There is no manual approval or pending-review step.
Signals that pass validation are published automatically.
New Themes that pass all thresholds are published automatically as Emerging.

Quality controls are:
- source allowlist
- `robots.txt`
- canonical URL deduplication
- content hash deduplication
- underlying-event/evidence-family deduplication
- deterministic schema validation
- source-quality checks
- model JSON validation
- automated tests

## Security
Never commit:
- API keys
- Supabase service-role keys
- passwords
- personal tokens
- `.env` files

Store secrets only in:
- local environment variables
- GitHub Actions Secrets
- approved deployment environment variables

The Supabase service-role key must never be exposed to browser JavaScript.
The browser may only use read-only public access to published data.

## Deployment target
- Repository: GitHub private repository
- Website: Vercel (serving directly from Git-backed `data/radar.json`)
- Automation: GitHub Actions
- Discovery: Official seed pages + RSS/Atom feeds + Tavily Search API (free tier)
- AI: Gemini API (free tier)

All published intelligence is persisted in `data/radar.json` inside the repository so no external database service is required.

## Required pre-deployment checks
Before deploying:
1. Search the entire repository case-insensitively for:
   - `IKEA`
   - `宜家`
   - `Inter IKEA`
   - `Ingka`
   - `IKEA Food`
   Report and remove any matching product-facing wording or data.
   Do not modify third-party package names merely because a substring matches.
2. Verify:
   - Python syntax
   - `npm test`
   - JSON schema/data validation
   - no secrets tracked by Git
   - local HTTP loading
   - Signal drawer navigation
   - Trend → Signal → Back to Theme
   - 90D / 12M / 3Y controls
   - original-source links
   - responsive layout

Do not deploy until the tests pass.

## Change discipline
Preserve working V4 functionality.
Make targeted changes. Do not replace the established UI with a generic dashboard or publication template. Do not remove evidence traceability. Do not change thresholds without documenting the reason.
