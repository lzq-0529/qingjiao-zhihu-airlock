# 知乎黑客松 S3（湾区共创季）开发与演进日志

- **项目名称**：青椒智能脱敏：外贸涉密审单与合规出海 AI
- **参赛队伍**：有头脑和很高兴（Team ID: `90259`）
- **参赛赛道**：`AI × 出海`
- **在线体验**：https://hackathon.qingjiaolab.com
- **公开 MCP 端点**：https://hackathon.qingjiaolab.com/mcp
- **开源仓库**：https://github.com/lzq-0529/qingjiao-zhihu-airlock

---

## 核心工程演进节点

### 1. 五格式 × 三模式本地脱敏引擎与 PDF 视觉印签遮盖
- 打通 `PDF / Word / Excel / PPT / TXT` 五大主流外贸办公格式，实现「原件预览 / 脱敏预览」双视图同步彩色高亮。
- 构建 100% 虚构的中德双语 OEM 合同 PDF，集成 OpenCV 视觉检测管线，自动识别并原位涂黑 **红色圆形公章、2 处蓝黑手写签名、查验二维码** 及 37 处文本敏感信息；修复 macOS 字体康熙部首导致的 PDF 版面检索偏差与签名边缘外露问题。
- 为 Excel 台账接入商业级按表头整列规则（`column_rules`），8 个敏感列 + 合规备注内网 IP 共 42 处零漏遮；为 TXT 打造跨境售后与 BEC 诈骗工单日志（星号打码展示）。
- 将跨境 ISO 识别规则（IBAN Mod-97、SWIFT/BIC、EU VAT、外币单价、PO/BL/TK 单号、银行支行、法院、双语人名）统一接入标准 `detect_entities()`，确保用户自传文件与内置 5 份示例拥有 100% 同等识别能力。

### 2. 知乎数据开放平台深度集成（`developer.zhihu.com`）
- **知乎直答 SSE 流式审单**：对接 `POST /v1/chat/completions`（`zhida-thinking-1p5`），以流式 SSE 规避网关超时；对 PDF 表格进行结构化买卖方行归一化，彻底消除模型张冠李戴；增加 72 小时本地磁盘缓存以保护评审期配额。
- **涂黑/星号文档无缝兼容**：即使文档以涂黑或星号方式展示导出，进入知乎直答气闸时仍基于本地映射表自动构建可逆占位符文稿，实现全格式 0 泄漏审单与 Fail-Closed 无损还原。
- **后台审单保活 & 秒级防错演练**：前端采用常驻挂载与按文档隔离状态，审单过程切页不中断并在顶栏展示进度脉冲；「测试防错拦截」本地毫秒级演练 Fail-Closed 熔断，不消耗线上配额且可一键返回正常还原报告。
- **知乎搜索零隐私商号词干拦截**：对接 `GET /api/v1/content/zhihu_search`（`SortBy=VoteUpCount:desc`），新增 `verify_query_zero_leak()` 商号词干提取，搜索客户简称（如 `Nordlicht`、`深湾智造`、`Klaus`）实时触发 `HTTP 422` 阻断。
- **知乎 OAuth 2.0**：完整实现 `/api/zhihu/oauth/login` 与 `/api/zhihu/oauth/callback`，补齐 `HttpOnly` state CSRF 防护与优雅错误回跳。

### 3. 公开 Streamable HTTP MCP 发文隐私安检门（`POST /mcp`）
- 落地标准 JSON-RPC 2.0 Streamable HTTP MCP Server（`check_sensitive_info` / `redact_for_publish` / `redact_pdf_or_document` / `restore_ai_reply`），配备 10 MB 包体限制与 60 req/min 限流。
- 配套在线「MCP 发文体检」页，提供上下双栏彩色高亮对照与真实 JSON-RPC 在线实测面板。

### 4. 首屏零摩擦体验与全端验收
- 去掉顶栏冗余菜单，通过服务端预计算缓存端点 `POST /api/zhihu/samples/preload-all` 在首次进入工作台前毫秒级预载 5 份已脱敏 `示例-` 文件，消除冷启动竞态与重复文件。
- 补齐 `< 960px` 移动端响应式布局与 OpenGraph 社交预览卡片，确保从知乎 App 圈子点开同样流畅可用。
- 全链路自动化测试 `tests.api.test_zhihu_airlock` 9/9 通过（覆盖五格式零漏检、英文单词词边界保护、MCP 发文体检、商号词干 422 拦截、标准上传跨境规则与幂等预载）。
