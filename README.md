<p align="center">
  <img src="docs/images/qingjiao-logo.png" alt="青椒智能脱敏 Logo" width="88">
</p>

<h1 align="center">青椒智能脱敏：外贸涉密审单与合规出海 AI</h1>

<p align="center">
  <strong>知乎黑客松 S3（湾区共创季）· AI × 出海赛道参赛作品</strong><br>
  五格式 × 三模式本地脱敏工作台（PDF 红章/手写签名/二维码涂黑 · Word/Excel 占位符 · PPT 涂黑 · TXT 星号）× <strong>知乎直答安全审单与 Fail-Closed 还原</strong> × <strong>标准 Streamable HTTP MCP 发文隐私安检门</strong>
</p>

<p align="center">
  <a href="https://hackathon.qingjiaolab.com"><img alt="Live Demo" src="https://img.shields.io/badge/Live%20Demo-hackathon.qingjiaolab.com-1a73e8.svg"></a>
  <a href="https://hackathon.qingjiaolab.com/demo-video.html"><img alt="Demo Video" src="https://img.shields.io/badge/Demo%20Video-1080p%20%E9%85%8D%E9%9F%B3%E5%AD%97%E5%B9%95-2563eb.svg"></a>
  <a href="https://hackathon.qingjiaolab.com/mcp"><img alt="MCP" src="https://img.shields.io/badge/MCP-Streamable%20HTTP%20%2Fmcp-0f766e.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/License-Apache--2.0-12a150.svg"></a>
  <img alt="Leak" src="https://img.shields.io/badge/Outbound%20PII%20Leak-0%25-12a150.svg">
</p>

<p align="center">
  <img src="docs/images/hackathon-s3-cover-16x9.png" alt="青椒智能脱敏：外贸涉密审单与合规出海AI" width="100%">
</p>

- **免登录在线体验**：https://hackathon.qingjiaolab.com （首次打开即自动预载 5 份已脱敏多格式示例文件，已直连知乎开放平台实时 API）
- **1080p 配音+字幕演示视频**：https://hackathon.qingjiaolab.com/demo-video.html （MP4 直链：https://hackathon.qingjiaolab.com/demo-s3.mp4 ）
- **公开 MCP 端点**：`POST https://hackathon.qingjiaolab.com/mcp`（标准 JSON-RPC 2.0 Streamable HTTP，支持 Claude / Cursor / Codex / OpenClaw 直接接入）

---

## 核心能力与四大工作区

### 1. 文件脱敏（五格式 × 三模式 × 视觉印签原位遮盖）
- **开箱即用**：首次进入工作台自动在左侧文件列表预载 5 份 100% 虚构的已脱敏跨境业务文件（均带 `示例-` 前缀），点击即看「原件预览 / 脱敏预览」双视图对照：
  - **`示例-PDF涂黑-跨境OEM合同(含红章签名).pdf`**：默认 **涂黑 (`black_box`)**，同步识别并原位遮盖 37 处文本敏感项 + **红色圆形公章 + 2 处蓝黑手写签名 + 查验二维码**；
  - **`示例-Word占位符-跨境代理保密协议.docx`**：默认 **占位符 (`placeholder`)**，完整保留双语表格排版，支持一键「还原当前文件」；
  - **`示例-Excel占位符-跨境客户底价表.xlsx`**：默认 **占位符 (`placeholder`)**，启用商业级**按表头整列规则 + 备注 IP 识别**，5 行 × 8 个敏感列共 42 处零漏遮；
  - **`示例-PPT涂黑-出海Q4大客户复盘.pptx`**：默认 **涂黑 (`black_box`)**，3 页商业复盘幻灯片 22 处敏感项原位涂黑；
  - **`示例-TXT星号-跨境售后风控日志.txt`**：默认 **星号 (`asterisk`)**，27 处客户姓名、手机、邮箱、地址、身份证、英国诈骗 IBAN/SWIFT 与服务器 IP 精准打码。
- **全管线统一跨境识别**：无论是预载示例还是用户直接点「文件脱敏」上传的自定义文档，均自动启用 **30+ 类中英字段 + 跨境 ISO 校验**（IBAN Mod-97、SWIFT/BIC、欧盟 VAT、E.164 国际电话、外币报价、PO/BL/TK 单号、银行支行、法院、IPv4）。

### 2. 知乎直答审单（零泄漏出境 + Fail-Closed 还原 + 商号词干拦截）
- **任意模式无缝审单**：即便文件在工作台展示为涂黑（PDF/PPT）或星号（TXT），发往知乎直答时也会在本地自动构造可逆 `{{类型_编号}}` 气闸文本，出境前 `verify_zero_leak()` 强制核验 **0 处原文泄漏**。
- **实时流式审单 & 后台保活**：直连知乎开放平台 `POST /v1/chat/completions`（`zhida-thinking-1p5` SSE 流式 + 72 小时磁盘持久化缓存），审单过程中切换其他标签页绝不中断，顶栏实时显示后台进度脉冲。
- **秒级 Fail-Closed 防错熔断**：内置 **「测试防错拦截（秒级演练）」** 按钮，本地毫秒级注入被篡改占位符（`{{机构_9999}}`、`{{银行账号_8888}}`），不烧配额立即演示严格校验熔断，并支持一键切回正常还原报告。
- **零隐私知乎同行避坑实录**：调用 `GET /api/v1/content/zhihu_search` 匹配高赞外贸/涉外法务实战回答；若在搜索框输入原合同客户名或其商号词干（如 `Nordlicht`、`深湾智造`、`Klaus`），隐私气闸实时返回 **`HTTP 422` 拦截**。
- **一键防开盒发知乎**：弹窗将脱敏文档转为自然可读化名（`某合作企业A / 对接人甲`）并附零泄漏取证签章，方便一线从业者放心在知乎公开求助。

### 3. MCP 发文体检（写知乎 / 接 AI Agent 前的隐私安检门）
- **在线双栏高亮去敏**：粘贴知乎文章/想法草稿，点击扫描后上方原稿与下方去敏稿均彩色高亮全部敏感词，支持「自然化名 / 星号遮盖 / 可逆占位符」三档切换。
- **公开标准 MCP Server（`POST /mcp`）**：实现 `initialize` / `tools/list` / `tools/call` / `ping`，暴露 4 个可直接被 Agent 调用的工具（已加 10 MB 包体限制与 60 req/min 限流）：
  1. `check_sensitive_info` — 发文/发 AI 前扫描 30+ 类敏感信息
  2. `redact_for_publish` — 一键自然化名 / 星号 / 占位符去敏
  3. `redact_pdf_or_document` — Base64 PDF/文本文档全要素脱敏（含红章/签名/二维码）
  4. `restore_ai_reply` — Fail-Closed 严格还原 AI 回复

```json
{
  "mcpServers": {
    "qingjiao-redact": {
      "type": "http",
      "url": "https://hackathon.qingjiaolab.com/mcp"
    }
  }
}
```

### 4. 知乎 OAuth 2.0 & 移动端响应式适配
- 完整对接 `openapi.zhihu.com` OAuth 2.0 授权流程（含 `HttpOnly` state CSRF 防护与优雅降级提示），同时在黑客松评审期支持免登录一键体验。
- 完整适配桌面端（`1280px+`）与移动端（`390×844`），在知乎 App 内点击链接可无横向溢出流畅浏览。

---

## 系统架构与实机界面

<p align="center">
  <img src="docs/images/hackathon-s3-architecture.png" alt="系统架构与全格式隐私气闸安全边界" width="100%">
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-1-workbench.png" alt="文件脱敏首屏五份已脱敏示例与PDF红章签名高亮"><br>
      <sub><b>① 文件脱敏工作台：首屏自动就绪 5 份已脱敏示例，PDF 红章/双签名/二维码精准标定</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-1b-pdf-blackbox.png" alt="PDF原位涂黑脱敏预览"><br>
      <sub><b>①-B PDF 脱敏预览：37 处文本敏感项 + 红章/手写签名/二维码 100% 原位涂黑 0 残留</b></sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-2-zhida.png" alt="知乎直答实时审单与本地无损还原"><br>
      <sub><b>② 知乎直答审单：实时调用 zhida-thinking-1p5，绿色高亮展示本地自动还原的真实名称</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-3-fail-closed.png" alt="秒级Fail-Closed防错熔断演练"><br>
      <sub><b>②-B Fail-Closed 秒级防错拦截：AI 改坏占位符立即熔断，支持一键返回正常报告</b></sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-4-pitfalls.png" alt="知乎高赞避坑实录与商号词干422拦截"><br>
      <sub><b>③ 知乎同行避坑实录：输入原合同商号简称（如 Nordlicht）实时触发 422 拦截</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-5-mcp.png" alt="MCP发文体检上下双栏高亮与JSON-RPC实测"><br>
      <sub><b>④ MCP 发文体检：上下双栏高亮去敏 + 右侧在线实测标准 JSON-RPC POST /mcp</b></sub>
    </td>
  </tr>
</table>

---

## 本地一键复现

### 方式 A：Docker Compose（推荐）

```bash
git clone https://github.com/lzq-0529/qingjiao-zhihu-airlock.git
cd qingjiao-zhihu-airlock
cp .env.example .env   # 可选：填入 ZHIHU_ACCESS_SECRET 开启知乎实时 API；留空即可免密钥体验完整闭环
docker compose up --build
# 访问 http://127.0.0.1:8768
```

### 方式 B：本地 Python + Node 快速运行（轻量依赖，无需 GPU）

环境要求：Python 3.11+、Node.js 20+（如需本地 Word/PPT 版式转 PDF 预览，可选装 LibreOffice）。

```bash
# 1. 安装轻量后端依赖
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# 可选：启用本地中文 NER 模型（RaNER）
# .venv/bin/pip install -r requirements-ner.txt

# 2. 构建前端
cd ../frontend
npm ci
npm run build

# 3. 启动服务（默认开放演示模式 SZZZ_HACKATHON_OPEN_DEMO=1）
cd ..
cp .env.example .env
chmod +x start.sh
./start.sh
```

### 运行自动化测试（10 项后端集成测试 + 6 项 i18n 校验）

```bash
cd backend
SZZZ_LEXICON_ISOLATE=1 .venv/bin/python -m unittest tests.api.test_zhihu_airlock -v
cd .. && node --test i18n/coverage.test.mjs
```

### 客观量化评测基准（透明披露能力边界）

| 评测维度 / 数据集 | 规模 | 核心指标 | 工程边界说明 |
| :--- | :---: | :--- | :--- |
| **自建冻结综合语料（15 类）** | 302 条实体 | RaNER+规则：**100% 召回 / 0% 泄漏 / 100% 还原一致**；纯规则：92.4% 召回（0.1s） | 纯规则漏检集中在无上下文人名，产品配套三栏人工复核闭环 |
| **自建高难粘连语料** | 322 条实体 | RaNER+规则：**98.8% 召回 / 100% 精确率 / 机构 30/30 零泄漏** | 覆盖复姓、嵌套机构与无标点粘连 |
| **CLUENER2020 dev（第三方公开集）** | 1,343 句 | RaNER `base-news`：**人名 F1=0.790 / 机构 F1=0.713** | 域外公开检验，诚实披露自由叙述文本需人工复核 |
| **独立对抗反例集（IP/MAC/车牌/URL）** | 80 金标 + 80 反例 | 纯规则：**100% 召回 / 100% 精确率 / 0% 泄漏** | 严格上下文校验，拦截裸数字与非法格式 |
| **S3 五格式全链路实测** | 5 格式 × 152 敏感项 + 4 视觉区域 | **0 泄漏**；5/5 直连 `zhida-thinking-1p5` 累计无损还原 **329 处**，Fail-Closed 误匹配 **0** | 72h 持久化缓存防雪崩；公开 `/mcp` 独立内存词表零落盘 |

---

## 环境变量说明

| 变量名 | 是否必填 | 说明 |
| :--- | :---: | :--- |
| `SZZZ_HACKATHON_OPEN_DEMO` | 推荐设为 `1` | 开启黑客松免登录体验模式并自动预载 5 份已脱敏多格式示例 |
| `SZZZ_DATA_DIR` | 可选 | 本地 SQLite、脱敏文档与知乎 API 磁盘缓存目录（默认 `./data`） |
| `ZHIHU_ACCESS_SECRET` | 可选 | 知乎数据开放平台（`developer.zhihu.com`）密钥；留空时自动启用离线演示回放 |
| `ZHIHU_ZHIDA_MODEL` | 可选 | 直答模型名，默认 `zhida-thinking-1p5` |
| `ZHIHU_OAUTH_APP_ID` / `ZHIHU_OAUTH_APP_KEY` / `ZHIHU_OAUTH_REDIRECT_URI` | 可选 | 知乎 OAuth 2.0 登录凭据 |

---

## 开源许可与第三方组件合规声明

本项目源码（青椒自研脱敏引擎、知乎安全气闸、Streamable HTTP MCP 服务与 React 前端）采用 **[Apache License 2.0](LICENSE)** 开源。项目中集成的关键第三方开源组件许可证透明披露如下：

| 组件 | 用途 | 许可证 |
| :--- | :--- | :--- |
| FastAPI / Uvicorn / HTTPX / SQLAlchemy / React / Vite | Web 服务与前端界面 | MIT / BSD-3-Clause |
| `python-docx` / `pypdf` / `Pillow` / `opencv-python-headless` | Office 解析、图像处理与印章/签名检测 | MIT / BSD / Apache-2.0 |
| `PyMuPDF` (`fitz`) & `PyMuPDF4LLM` | PDF 原位涂黑改写与文本版面提取 | **AGPL-3.0**（商用闭源分发需遵守 AGPL-3.0 或获取 Artifex 商业授权） |
| `PDF.js` | 浏览器端 PDF 预览渲染 | Apache-2.0 |
| `ModelScope RaNER`（可选本地模型） | 中文命名实体识别增强（默认未强制安装） | Apache-2.0 |
