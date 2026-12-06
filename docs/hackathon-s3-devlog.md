# 知乎黑客松 S3（湾区共创季）架构与赛期开发日志

- **项目名称**：青椒智能脱敏：外贸涉密审单与合规出海AI
- **参赛赛道**：`AI × 出海`（社区 × 跨文化创新）
- **参赛队伍**：有头脑和很高兴

## 1. 端到端系统架构

![系统架构与本地隐私气闸安全边界](images/hackathon-s3-architecture.png)

本平台将 **全格式本地可逆脱敏引擎（TXT / MD / Word / Excel / PowerPoint / PDF 原位涂黑与印章识别 / 本地 OCR + 30+ 敏感字段 + 中英双语区域包）** 与 **知乎数据开放平台（`developer.zhihu.com`）隐私气闸** 无缝整合，核心满足四大代码级安全不变量：

1. **Outbound Zero-Leak Guard（出境硬阻断）**：`backend/app/zhihu/airlock.py::verify_zero_leak()` 在任何文稿发送至知乎直答、知乎搜索或生成防开盒帖前，逐条核验活跃映射原文，确保 0 处敏感原文离开本地边界。
2. **Human Judgment Monotonicity（人判定永不丢失）**：四栏人机复核工作台支持按类型确认/排除/白名单/划词补录/类型锁定，重识别绝不覆盖人工决定。
3. **Fail-Closed Strict Restoration（严格熔断还原）**：基于 `backend/app/domain/restorer.py::restoration_status()` 与 `restore_text()`，遇 AI 篡改或编造的任何未知占位符立即熔断报警，拒绝输出半还原脏稿。
4. **Zero-PII Search Isolation（检索词零隐私隔离）**：发往 `zhihu_search` 的风险检索词严格与文档客户主体隔离，自定义检索误输客户名时返回 `HTTP 422` 实时阻断。

## 2. S3 赛期创新迭代记录（2026-12-05 ~ 12-07）

- 剥离商业官网、桌面安装包与后台运营模块，构建纯净、专注 Web 脱敏与知乎生态协同的独立参赛平台，同时保留完整中英双语（`cn` + `global` `i18n/`）与全格式处理能力；
- 新增 `backend/app/zhihu/` 与 `backend/app/api/routers/zhihu.py`：接入 `developer.zhihu.com` 知乎直答 Agent（`zhida-thinking-1p5`）、知乎搜索（`zhihu_search`）与标准知乎 OAuth 2.0 授权回调；
- 新增 ISO 13616 IBAN（Mod-97 校验）、ISO 9362 SWIFT/BIC、E.164 国际电话、外贸外币报价、欧盟 VAT / PO / 提单号跨境合规补充识别，并预置 3 份 100% 虚构大湾区出海/法务样稿；
- 按 `skin.css` 静谧极简视觉体系无缝融入前端三栏知乎闭环页面（`知乎直答审单` / `知乎避坑实录` / `防开盒发知乎` + 顶栏「一键跨境样稿」与「评委 3 分钟导览」）；
- 完成中英双版本前端构建（`dist` & `dist-global`）与全量后端集成测试验证。
