# Glass / Radar Autonomous

独立、公开来源驱动的玻璃行业情报雷达（参见根目录 [AGENTS.md](AGENTS.md)）：

- **极简零费用架构**：GitHub（代码 + Actions 定时采集）+ Vercel（前端展示，GitHub 一键登录即可）+ Gemini API 免费层 + 官网直抓 / RSS + Tavily Search（免绑卡免费额度），**无需 Supabase 数据库**，全量数据直接保存在仓库 `data/radar.json` 中。
- **Collection Agent**：定时从官方页面、行业 RSS 与 Tavily 搜索发现公开来源，完成规范化 URL / 内容哈希 / 证据家族去重。
- **Trend Agent**：Signal 关联 Theme、自动发现新 Theme、Evidence Strength 与 lifecycle。
- **Monthly Agent**：每月 1 日自动生成上个完整自然月的正式月报，并自动归档历史月报。

> 核心原则：**No insight without evidence.** 事实、AI 解释和原始来源分开显示；满足门槛的内容由系统自动发布，不设人工审核步骤。

## 本地预览（2 分钟）

```bash
cd Glass_Radar_Autonomous
python -m http.server 8000
```

打开 `http://localhost:8000`。不要直接双击 `index.html`，浏览器会阻止本地 JSON 加载。

## 仅需 3 步免费上线（无需绑信用卡）

1. **GitHub**：新建 **Private repository** 并推送本项目。
2. **获取免费 API Key**：
   - `GEMINI_API_KEY`：访问 Google AI Studio（`https://aistudio.google.com/`）免费创建（免绑卡）。
   - `TAVILY_API_KEY`：访问 Tavily（`https://app.tavily.com/`）邮箱注册领取每月 1,000 次免费搜索（免绑卡；如不配置也可仅靠官网页与 RSS 运行）。
   - 把上述两个 Key 添加到 GitHub 仓库 **Settings → Secrets and variables → Actions → Secrets**。
3. **Vercel**：用 GitHub 账号登录 Vercel → **Add New → Project** 导入该私有仓库 → Framework 选 **`Other`**（Build Command 留空）→ **Deploy**。

工作流 `.github/workflows/radar.yml`：

- **每周一 `07:00 UTC`（08:00 CET / 09:00 CEST）** 自动收集更新信号与趋势，不生成正式月报。
- **每月 1 日 `07:00 UTC`（08:00 CET / 09:00 CEST）** 运行收集并生成**上个完整自然月**的正式月报，旧月报自动归档。
- 也可以随时在 GitHub Actions 页面手动触发（`workflow_dispatch`）。
- 数据通过校验后自动 commit 到 `data/radar.json`，Vercel 自动更新网站。

## 本地试运行与验证

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r agent/requirements.txt
cp .env.example .env
python agent/pipeline.py
npm test
python -m py_compile agent/pipeline.py
```
