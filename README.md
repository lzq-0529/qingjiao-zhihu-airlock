<p align="center">
  <img src="docs/images/hackathon-s3-cover-16x9.png" alt="青椒智能脱敏：外贸涉密审单与合规出海AI" width="100%">
</p>

<h1 align="center">青椒智能脱敏：外贸涉密审单与合规出海AI</h1>

<p align="center">
  <strong>知乎黑客松 S3（湾区共创季）· AI × 出海赛道参赛作品</strong><br>
  生产级全格式本地可逆脱敏平台（Word / Excel / PPT / PDF 原位涂黑与印章 / 扫描件 OCR + 30+ 中英跨境字段）× <strong>知乎直答安全审单气闸</strong> × <strong>知乎高赞避坑实录</strong> × <strong>防开盒社区回流</strong>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/License-Apache--2.0-0f766e.svg"></a>
  <img alt="Track" src="https://img.shields.io/badge/Zhihu%20Hackathon%20S3-AI%20%C3%97%20%E5%87%BA%E6%B5%B7-1a73e8.svg">
  <img alt="Bilingual" src="https://img.shields.io/badge/Region%20Packs-CN%20%2B%20Global%20EN-12a150.svg">
  <img alt="Leak" src="https://img.shields.io/badge/Outbound%20PII%20Leak-0%25-12a150.svg">
</p>

---

## 核心亮点

1. **真刀真枪的生产级全格式本地脱敏工作台**
   - 原生支持 **Word（`.docx`）、Excel（`.xlsx`）、PowerPoint（`.pptx`）、PDF（含原位替换、真涂黑、印章识别涂黑）、图片、扫描件 OCR、TXT、Markdown**；
   - 内置 **30+ 类中文与跨国敏感字段识别**（含人名、机构全简称、地址、案号、律师执业证、统一社会信用代码、身份证、银行卡、金额、IP，以及 **ISO 13616 IBAN Mod-97、ISO 9362 SWIFT/BIC、E.164 国际电话、外币底价、欧盟 VAT / PO / 提单号**）；
   - **完整中英双语区域包**：一套代码支持中文版（`SZZZ_REGION=cn`）与海外英文版（`SZZZ_REGION=global` + `i18n/`），完美贴合大湾区出海场景。
2. **四栏人机协同复核（人判定永不丢失）**
   - 静谧极简四栏工作台：左侧文件与实时日志栏、中间原文高亮与脱敏预览同步滚动、右侧按类型分组折叠确认/排除/白名单/划词补录/类型锁定。
3. **深度融合知乎开放平台（`developer.zhihu.com`）三大闭环**
   - **知乎直答安全审单 + Fail-Closed 熔断还原**：出境前 `verify_zero_leak()` 强制校验 0 处原文泄漏 → 仅发送占位符文稿给 **知乎直答 Agent（`zhida-thinking-1p5`）** 排雷（L/C 软条款、OA/D/P 拒付、BEC 诈骗、OEM 模具 IP、GDPR 跨境罚款）→ 本地 1 秒严格还原；内置 **「模拟 AI 篡改占位符」** 按钮一键演示 **Fail-Closed 熔断报警**！
   - **知乎真实避坑实录（零隐私风险词检索）**：自动抽取无隐私风险标签调用 `zhihu_search` 匹配知乎高赞一线外贸/法务答主实录（带原链回流知乎）；若误输入原合同客户名则 `422` 实时拦截。
   - **一键生成「防开盒知乎求助 / 案例复盘帖」**：自动将占位符转为自然可读代称 + 附零泄漏审计签章，让外贸/法务一线专家放心在知乎讨论真实案例。

---

## 系统架构与实机界面

<p align="center">
  <img src="docs/images/hackathon-s3-architecture.png" alt="系统架构图" width="100%">
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-1-workbench.png" alt="四栏全格式本地脱敏工作台"><br>
      <sub><b>① 生产级四栏全格式脱敏工作台（跨境 OEM 合同实时高亮与分组复核）</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-2-zhida.png" alt="知乎直答安全审单与 100% 严格还原"><br>
      <sub><b>② 安全问知乎直答 Agent + 零泄漏出境校验 + 本地 1 秒严格还原</b></sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-3-fail-closed.png" alt="Fail-Closed 篡改熔断报警"><br>
      <sub><b>②-B Fail-Closed 安全熔断：拦截 AI 篡改占位符，杜绝残缺脏合同</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/images/pro-shot-4-pitfalls.png" alt="知乎真实避坑实录"><br>
      <sub><b>③ 零隐私风险词检索知乎高赞避坑实录（带原链回流知乎）</b></sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/pro-shot-5-safepost.png" alt="一键防开盒发知乎" width="90%"><br>
  <sub><b>④ 一键生成「防开盒知乎安全求助帖」（自然代称 + 零泄漏取证签章）</b></sub>
</p>

---

## 快速启动（支持中文版 / 海外英文版）

环境要求：Python 3.11+、Node.js 20+。

```bash
# 1. 安装后端依赖
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
# 可选：启用本地中文 RaNER / 扫描件 OCR
# .venv/bin/pip install -r requirements-ner.txt -r requirements-pdf.txt

# 2. 构建前端（中文版 + 海外英文版）
cd ../frontend
npm ci
npm run build                                        # 构建中文版 -> frontend/dist
VITE_EDITION=global VITE_OUT_DIR=dist-global npm run build  # 构建英文出海版 -> frontend/dist-global

# 3. 配置环境变量并启动（不填 ZHIHU_ACCESS_SECRET 亦可免密钥离线演示）
cd ..
cp .env.example .env
chmod +x start.sh
./start.sh                                           # 默认 http://127.0.0.1:8765
# 启动英文出海版：SZZZ_REGION=global ./start.sh
```

## 运行自动化测试

```bash
cd backend
SZZZ_LEXICON_ISOLATE=1 .venv/bin/python -m unittest tests.api.test_zhihu_airlock tests.api.test_review_workflow -v
```

## 目录结构

```text
qingjiao-zhihu-airlock/
├── backend/
│   ├── app/
│   │   ├── zhihu/           # [S3 新增] 知乎直答安全气闸、零隐私避坑搜索、防开盒发帖、OAuth 2.0
│   │   ├── api/routers/     # zhihu.py + workbench.py / documents.py / chat.py / auth.py / redaction_config.py
│   │   ├── recognition/     # 中英双语 NER（RaNER / GLiNER）+ 30+ 类结构化与跨境规则引擎
│   │   ├── formats/         # Word / Excel / PPT / PDF（原位替换 & 涂黑 & 印章）/ 图片解析引擎
│   │   ├── domain/          # 映射表、词库、Fail-Closed 严格还原器、策略与高亮调色板
│   │   ├── ocr/             # 本地扫描件 OCR 与手写体解析
│   │   └── services/        # DocumentService / Engine / Batch / Jobs / ChatAgent
│   └── tests/               # 核心单测 + 知乎气闸全链路集成测试
├── frontend/                # React + Vite 生产级四栏工作台 + 知乎气闸三页闭环（skin.css）
├── i18n/                    # 完整海外英文国际化语言包与 Babel 编译翻译插件
├── docs/                    # 架构与 S3 开发日志、16:9 封面与高清实机截图
├── .env.example
├── start.sh
└── LICENSE                  # Apache-2.0
```

## License

本项目采用 [Apache License 2.0](LICENSE) 开源。
