"""English text for the Chinese messages the shared code raises or returns to the browser.

The global edition keeps the message call sites identical to the china edition so the two stay
easy to sync; the API layer passes every user-facing message through ``to_english`` instead.
Messages built with f-strings are matched by ``TEMPLATES``: ``{name}`` marks a variable part,
which is itself translated when it is a known message.
"""

from __future__ import annotations

import re

MESSAGES: dict[str, str] = {
    "正在读取 PDF…": "Reading PDF…",
    "页面文字提取完成，正在识别敏感信息": "Page text extracted. Identifying sensitive information…",
    "正在清理 PDF 隐藏信息": "Removing hidden PDF information…",
    "正在识别扫描页面…": "Recognizing scanned pages…",
    "正在启动文字识别…": "Starting text recognition…",
    "页内图片检查完成": "Embedded image check complete.",
    "正在保存脱敏结果…": "Saving redaction results…",
    "正在校验并整理脱敏结果…": "Checking and preparing redaction results…",

    "原文已分配其他占位符，不能保存冲突映射。": (
        "This original already has a different placeholder; the conflicting mapping can't be saved."
    ),
    "工作表预览类型无效": "Invalid sheet preview type.",
    "工作表预览暂不可用，请重试": "Sheet preview is temporarily unavailable. Please retry.",
    "授权服务暂时不可用，请稍后重试": "The licensing service is temporarily unavailable. Try again later.",
    "请求内容过大": "Request payload is too large.",
    "另一个工作台有待保存的修订，请核对后保存。": "Another workspace tab has unsaved revisions. Review and save before continuing.",
    "另一个工作台的待保存修订已变化，请核对后保存。": "The pending revisions in another workspace tab changed. Review and save again.",
    "待保存修订已变化，请刷新后核对。": "Pending revisions changed. Refresh and review.",
    "待保存的修订内容已变化，请核对后保存。": "Pending revision content changed. Review and save again.",
    "恢复记录与文件不匹配": "The recovery record does not match this document.",
    "文件在导出期间已修改或移除，请重新下载。": "The file was modified or removed during export. Download again.",
    "文件正在保存，请稍后重新下载。": "The file is still being saved. Try downloading again in a moment.",
    "无效的导出类型": "Invalid export type.",
    "服务器上的复核版本已更新，请核对后再保存。": "The reviewed version on the server was updated. Review before saving.",
    "正在保存其他文件，请稍后重试保存。": "Another file is currently being saved. Try saving again in a moment.",
    "没有可导出的文件": "No documents to export.",
    "缺少工作台修订": "Missing workspace revision.",
    "该修订已被处理，请刷新后核对。": "This revision has already been processed. Refresh and review.",
    "账号已切换，请重新打开工作台。": "Your account changed. Reopen the workspace.",
    "Word 原件不可用，请重新导入文件。": "The original Word file is unavailable. Re-import the document.",
    "无法生成此 Office 文档的 PDF 页面，请将文档另存为 PDF 后导入。": "Could not render PDF pages for this Office document. Save it as PDF and import again.",
    "此操作需要 PDF 页面。当前缺少 LibreOffice 转换器，请将 Office 文档另存为 PDF 后导入。": "This action requires PDF pages. LibreOffice isn't available here; save the Office file as PDF and import again.",
    "服务器当前并发脱敏任务较多，请稍候几秒再试": "The server is handling many redaction tasks right now. Wait a few seconds and try again.",
    "列规则字段类型无效": "Invalid column rule field type.",
    "列规则工作表范围无效": "Invalid column rule sheet scope.",
    "列规则必须为列表，最多 100 条": "Column rules must be a list of at most 100 items.",
    "列规则操作无效": "Invalid column rule action.",
    "列规则数据范围须在表头下方，且结束行不早于起始行": "Column rule data rows must be below the header and end on or after the start row.",
    "列规则标识无效或重复": "Invalid or duplicate column rule ID.",
    "列规则格式无效": "Invalid column rule format.",
    "列规则表头格式无效": "Invalid column rule header format.",
    "整列脱敏须指定字段类型": "A field type is required for full-column redaction.",
    "表头匹配内容须为 1 到 128 个字符": "Header match text must be between 1 and 128 characters.",
    "表头匹配方式无效": "Invalid header match mode.",
    "表头正则不允许重复分组或嵌套重复": "Header regex cannot use repeated groups or nested quantifiers.",
    "表头正则不支持前后查找、回溯引用或条件表达式": "Header regex does not support lookarounds, backreferences, or conditionals.",
    "表头正则最多允许一个简单重复，重复上限为 1000": "Header regex allows at most one simple quantifier up to 1000.",
    "表头正则表达式无效": "Invalid header regular expression.",
    "CAD 对象映射内容无效": "Invalid CAD object mapping content.",
    "CAD 对象映射格式无效": "Invalid CAD object mapping format.",
    "单字段输出策略格式无效": "Invalid per-field output strategy format.",
    "单字段输出策略键名无效": "Invalid per-field output strategy key.",
    "字段输出方式无效": "Invalid field output method.",
    "字段输出策略包含不支持的参数": "Field output strategy contains unsupported options.",
    "字段输出策略必须为对象": "Field output strategy must be an object.",
    "字段输出策略格式无效": "Invalid field output strategy format.",
    "文件名脱敏选项必须为布尔值": "The filename redaction option must be a boolean.",
    "文件名脱敏选项必须是布尔值": "The filename redaction option must be a boolean.",
    "日期偏移只适用于日期字段": "Date shifting only applies to date fields.",
    "输出文件扩展名无效": "Invalid output file extension.",
    "输出相对路径无效": "Invalid output relative path.",
    "输出策略包含未知字段类型": "Output strategy contains an unknown field type.",
    "输出策略格式无效": "Invalid output strategy format.",
    "遮盖字符必须为一个可见字符": "The mask character must be a single visible character.",
    "金额变换只适用于金额字段": "Amount scaling only applies to monetary amount fields.",
    "管理员已选择 MinerU，但还没有填写 Token。": "MinerU is selected, but no token has been configured.",
    "管理员已选择 PaddleOCR 官方 API，但还没有填写 Access Token。": "PaddleOCR API is selected, but no access token has been configured.",
    "图形匹配需要 OpenCV 和 NumPy": "Region matching requires OpenCV and NumPy.",
    "图形匹配需要 PyMuPDF": "Region matching requires PyMuPDF.",
    "框选区域超出页面范围": "The selected region extends outside the page bounds.",
    "页码超出文档范围": "Page number is out of range for this document.",
    "同一版本已有其他人工复核修改，请重新打开文件核对后再保存。": "Another manual review edit was saved to this version. Reopen and review before saving.",
    "存储空间不足，文件尚未保存。请释放空间后重试保存。": "Not enough storage space; the file wasn't saved. Free up space and retry.",
    "当前复核与已保存的 Word 原件版本不一致，请重新打开文件。": "This review no longer matches the saved original Word version. Reopen the file.",
    "文件内容编码无效，无法保存。": "The file content has invalid encoding and can't be saved.",
    "文件写入失败，请检查存储位置后重试保存。": "Could not write the file. Check storage availability and retry.",
    "文件名包含无效字符": "Filename contains invalid characters.",
    "文件名过长或包含控制字符，请缩短名称后重试": "Filename is too long or contains control characters. Shorten it and retry.",
    "任务优先级无效": "Invalid job priority.",
    "任务数据过大，请分批处理": "Task payload is too large. Split it into smaller batches.",
    "任务队列已满，请稍后重试": "The job queue is full. Try again shortly.",
    "该文件仍在处理中，请等待或取消任务后重新导入": "This file is still being processed. Wait for it to finish or cancel it before re-importing.",
    "该文件正在重新导入": "This file is already being re-imported.",
    "文件尚未保存，请在工作台处理待保存的修订后再下载。": "This file has unsaved changes. Review and save pending revisions in the workspace before downloading.",
    "Umami 请求失败": "Umami request failed. Try again later.",
    "源文件读取失败": "Couldn't read the original",
    "脱敏文件导出失败": "Redacted file export failed",
    "参数不正确": "Invalid request parameters.",
    "免费可用": "Free & available",
    "可用": "Available",
    "未配置密钥": "API key not configured",
    "待检查": "Pending check",
    "免费（待刷新）": "Free (refresh pending)",
    "状态待刷新": "Refresh pending",
    "已收费": "Paid",
    "免费": "Free",
    "不可用": "Unavailable",
    "正在连接模型…": "Connecting to model…",
    "正在思考…": "Thinking…",
    "已配置 Base URL（如 B.AI 兼容网关），不支持 OpenAI 官方联网工具": "A custom Base URL is set, so OpenAI's built-in web search isn't available.",
    "未安装问答 SDK（requirements-chat.txt）": "Chat SDK isn't installed (requirements-chat.txt).",
    # Server and session
    "服务器处理失败，请稍后重试": "Something went wrong on the server. Try again later.",
    "未找到界面文件": "UI files not found.",
    "请先登录": "Sign in to continue.",
    "登录已过期，请重新登录": "Your session has expired. Sign in again.",
    "账号不可用": "This account is unavailable.",
    "需要管理员权限": "You need admin permission for this.",
    "请求过于频繁，请稍后再试": "Too many requests. Try again later.",
    "数据库未初始化": "The database isn't initialized.",
    # Sign-in, registration and guest trial
    "登录失败次数过多，请稍后再试": "Too many failed sign-in attempts. Try again later.",
    "当前未开放试用，请登录": "Guest trials aren't available right now. Sign in to continue.",
    "当前未开放注册": "Sign-up is closed right now.",
    "用户名去除空格后至少两位": "Username must be at least 2 characters, not counting spaces.",
    "用户名不能以 guest- 开头": "Usernames can't start with guest-.",
    "用户名已被使用": "This username is already taken.",
    "用户名或密码错误": "Incorrect username or password.",
    "邮箱或密码错误": "Incorrect email or password.",
    "请填写邮箱": "Enter your email.",
    "请填写有效的邮箱地址": "Enter a valid email address.",
    "这个邮箱已经注册过，请直接登录": "This email is already registered. Sign in instead.",
    "账号已被禁用": "This account has been disabled.",
    "本机账号不可用": "The local account is unavailable.",
    "注册或登录后才能使用这个功能，试用期间处理的文件会一并保留": (
        "Sign up or sign in to use this feature. Files from your guest session will be kept."
    ),
    "试用次数过多，请稍后再试或直接注册": "Too many guest sessions. Try again later, or sign up.",
    # Single sign-on
    "OA 登录已取消或被拒绝": "SSO sign-in was canceled or denied.",
    "OA 单点登录未配置": "Single sign-on isn't set up.",
    "OA 身份服务缺少授权端点": "The identity provider has no authorization endpoint.",
    "OA 登录未返回授权码": "SSO sign-in didn't return an authorization code.",
    "OA 登录状态与当前浏览器不匹配": "The SSO sign-in state doesn't match this browser.",
    "OA 身份服务配置不完整": "The identity provider configuration is incomplete.",
    "OA 身份校验失败": "SSO identity verification failed.",
    "OA 身份信息缺少用户标识": "The identity provider didn't return a user ID.",
    "无法连接 OA 身份服务": "Couldn't connect to the identity provider.",
    "OA 身份服务签发方不匹配": "The identity provider issuer doesn't match.",
    "OA 登录状态已失效，请重新登录": "The SSO sign-in state has expired. Sign in again.",
    # User administration
    "用户名至少 2 个字符": "Username must be at least 2 characters.",
    "密码至少 6 位": "Password must be at least 6 characters.",
    "用户不存在": "User not found.",
    "不能禁用当前超管": "You can't disable the current super admin.",
    "角色只能是 user 或 admin": "Role must be user or admin.",
    "不能取消自己的超管身份": "You can't remove your own super admin role.",
    "至少保留一名超管": "At least one super admin is required.",
    # Production configuration
    "SZZZ_SECRET_KEY 必须设置为至少 32 位随机值": "SZZZ_SECRET_KEY must be set to a random value of at least 32 characters",
    "SZZZ_ADMIN_PASSWORD 必须设置为至少 12 位且不能使用默认值": (
        "SZZZ_ADMIN_PASSWORD must be at least 12 characters and must not be the default"
    ),
    "生产环境必须启用 Secure Cookie": "Secure cookies must be enabled in production",
    "配置 SZZZ_OIDC_ISSUER 后必须同时设置 SZZZ_OIDC_CLIENT_ID": (
        "SZZZ_OIDC_CLIENT_ID must be set when SZZZ_OIDC_ISSUER is configured"
    ),
    # Documents and downloads
    "文件不存在": "File not found.",
    "文件为空": "The file is empty.",
    "文件为空。": "The file is empty.",
    "文件不能超过 200MB": "Files can't be larger than 200 MB.",
    "不支持的文件类型": "Unsupported file type.",
    "无法识别文本编码，请保存为 UTF-8 后上传。": (
        "Couldn't detect the text encoding. Save the file as UTF-8 and upload it again."
    ),
    "尚未生成脱敏稿": "There's no redacted copy yet.",
    "没有还原稿文件": "There's no restored copy.",
    "include 只能是 source、redacted、restored 或 both": "include must be source, redacted, restored or both.",
    "没有可打包的文件": "No files to package.",
    "没有可下载的文件": "No files to download.",
    # Redaction settings
    "脱敏字段标识无效": "Invalid data type ID.",
    "个人默认脱敏字段中包含已下线或无权使用的类型": (
        "Your default data types include types that were retired or aren't available to you."
    ),
    "请至少选择一个默认脱敏字段": "Select at least one default data type.",
    "脱敏类型不存在": "Data type not found.",
    "脱敏分类不存在": "Category not found.",
    "白名单条目不存在": "Allowlist entry not found.",
    "黑名单条目不存在": "Blocklist entry not found.",
    "未知字段类型": "Unknown field type.",
    "用户自定义脱敏字段": "Custom redaction field",
    "单个示例不能超过 120 个字符": "Each example can be at most 120 characters.",
    "分类名称不能为空": "Category name can't be empty.",
    "同名脱敏分类已存在": "A category with this name already exists.",
    "请先删除或移动该分类下的脱敏类型": "Delete or move the data types in this category first.",
    "节点名称和节点定义不能为空": "Name and definition can't be empty.",
    "同名脱敏类型已存在": "A data type with this name already exists.",
    "请填写至少一条白名单内容": "Enter at least one allowlist entry.",
    "单条白名单内容不能超过 500 个字符": "Each allowlist entry can be at most 500 characters.",
    "白名单内容不能为空": "Allowlist entry can't be empty.",
    "白名单内容已存在": "This allowlist entry already exists.",
    "请选择白名单条目": "Select allowlist entries.",
    "部分白名单条目不存在": "Some allowlist entries were not found.",
    "请填写至少一条黑名单内容": "Enter at least one blocklist entry.",
    "单条黑名单内容不能超过 500 个字符": "Each blocklist entry can be at most 500 characters.",
    "黑名单内容不能为空": "Blocklist entry can't be empty.",
    "黑名单内容已存在": "This blocklist entry already exists.",
    "请选择黑名单条目": "Select blocklist entries.",
    "部分黑名单条目不存在": "Some blocklist entries were not found.",
    # Workbench
    "缺少文件编号": "Missing file ID.",
    "原文修改尚未完成识别，请重新识别一次。": "Your edits to the original haven't been detected yet. Run detection again.",
    "字段列表格式无效": "Invalid field list format.",
    "字段列表过长": "The field list is too long.",
    "缺少原文，无法把框选映射到字段": "The original is missing, so the box selection can't be mapped to data types.",
    "PDF 文件为空": "The PDF file is empty.",
    "请提供批量输入文件夹": "Enter a batch input folder.",
    "批量任务不存在": "Batch job not found.",
    "任务不存在": "Job not found.",
    "不支持的任务类型": "Unsupported job type.",
    "该文件已有进行中的任务": "This file already has a job in progress.",
    "文件已删除，无法保存识别结果": "The file was deleted, so the recognition result wasn't saved.",
    "工作表序号无效": "Invalid sheet index.",
    "工作表序号超出范围": "Sheet index is out of range.",
    "排队中": "Queued.",
    "正在处理": "Working…",
    "处理完成": "Complete.",
    "已停止": "Stopped.",
    "客户端已断开，已停止处理": "The client disconnected, so processing stopped.",
    "有一个分片过大，无法处理，请拆分后重试。": "One piece is too large to process. Split the file and try again.",
    "有一个工作表过大，无法处理，请拆分后重试。": "One sheet is too large to process. Split the file and try again.",
    "未知字段类型。": "Unknown data type.",
    # Recognition snapshots and field checks
    "当前文件还没有完整识别快照，请重新识别一次。": "This file has no complete detection snapshot yet. Run detection again.",
    "原文已发生变化，请重新识别后再应用脱敏字段。": "The original has changed. Run detection again before applying data types.",
    "当前快照不包含新选择的脱敏字段，请重新识别一次。": (
        "The current snapshot doesn't include the newly selected data types. Run detection again."
    ),
    "当前快照不包含新选择的格式规则，请重新识别一次。": (
        "The current snapshot doesn't include the newly selected format rules. Run detection again."
    ),
    "增强识别设置已变化，请重新识别一次。": "Enhanced detection settings have changed. Run detection again.",
    "扫描件解析设置已变化，请重新识别一次。": "Scanned document settings have changed. Run detection again.",
    "白名单、自定义类型或识别引擎配置已变化，请重新识别一次。": (
        "The allowlist, custom types or detection engine settings have changed. Run detection again."
    ),
    "占位符模式没有遮盖字符": "Placeholder mode has no mask character.",
    "字段位置重叠或超出原文，请重新选择字段后再导出。": (
        "Field positions overlap or fall outside the original. Select the fields again, then export."
    ),
    "字段与当前原文不一致，请重新识别，避免误替换。": (
        "Fields don't match the current original. Run detection again to avoid wrong replacements."
    ),
    "替换值不能为空；无需脱敏时请使用“不脱敏”。": (
        "The replacement can't be empty. To keep the original text, remove the redaction instead."
    ),
    # Restore
    "当前文件包含遮盖、留空或数值变换等不可逆输出策略，无法按占位符完整还原；请使用原始文件或原生项目。": (
        "This file uses irreversible output methods such as masking, blanking or numeric transformations, "
        "so placeholders cannot fully restore it. Use the original file or native project."
    ),
    "文件还原结果未通过逐字校验，已中止输出以避免生成不完整还原稿。": (
        "The restored file failed character-by-character verification. Output was stopped to avoid an "
        "incomplete restored copy."
    ),
    "当前账号还没有任何脱敏记录，无法还原。": "Your account has no redaction records yet, so there's nothing to restore.",
    "涂黑或星号 PDF 是不可逆脱敏稿，不能执行还原": "Black-box and asterisk PDFs are irreversible and can't be restored.",
    "PDF 还原结果未通过占位符数量校验，已中止输出以避免生成不完整还原稿。": (
        "The restored PDF failed the placeholder count check. Output was stopped to avoid an incomplete "
        "restored copy."
    ),
    # Office, spreadsheets and CSV
    "SZZZ_SOFFICE 指向的 LibreOffice 程序不可执行。": (
        "The LibreOffice program that SZZZ_SOFFICE points to isn't executable."
    ),
    "未找到 LibreOffice（soffice）。请先安装 LibreOffice 后再预览 Excel。": (
        "LibreOffice (soffice) was not found. Install LibreOffice to preview Excel files."
    ),
    "服务器未安装 LibreOffice。": "LibreOffice isn't installed on the server.",
    "未生成 PDF": "no PDF was produced",
    "未生成文件": "no file was produced",
    "无扩展名": "extensionless",
    "CSV/TSV 编码无法识别，请另存为 UTF-8。": "Couldn't detect the CSV/TSV encoding. Save it as UTF-8.",
    "CSV/TSV 超出 Excel 行列上限，请拆分文件。": "The CSV/TSV exceeds Excel's row or column limit. Split the file.",
    "CSV/TSV 超过 20 万单元格，请拆分后处理。": "The CSV/TSV has more than 200,000 cells. Split it first.",
    "合并单元格范围超过 200 万格，请缩小有效区域后处理。": (
        "Merged cell ranges cover more than 2,000,000 cells. Reduce the used range first."
    ),
    "表格有效区域超过 200 万格，请拆分或清理远端格式单元格后处理。": (
        "The used range of the sheet exceeds 2,000,000 cells. Split the file or clear formatting from distant cells first."
    ),
    "正在读取工作簿": "Reading workbook.",
    "工作簿读取完成": "Workbook loaded.",
    "规则扫描完成": "Rule scan complete.",
    "敏感信息识别完成": "Sensitive data detection complete.",
    "正在合并表格识别结果": "Merging spreadsheet detections.",
    "表格识别结果合并完成": "Spreadsheet detections merged.",
    "正在合并并校验识别结果": "Merging and validating detections.",
    "识别结果校验完成": "Detection validation complete.",
    "正在生成脱敏工作簿": "Building the redacted workbook.",
    "正在写入脱敏工作簿": "Writing the redacted workbook.",
    "正在清理工作簿隐藏信息": "Removing hidden workbook data.",
    "工作簿脱敏完成，正在生成预览": "Workbook redaction complete; generating previews.",
    "正在生成原文与脱敏预览": "Generating original and redacted previews.",
    "预览生成完成": "Previews generated.",
    "正在执行脱敏完整性检查": "Running redaction integrity checks.",
    "完整性检查完成，正在保存结果": "Integrity checks complete; saving results.",
    "Excel 解压后超过 256MB，请拆分文件后预览。": (
        "The Excel file is larger than 256 MB when unpacked. Split it before previewing."
    ),
    "不支持的文字文档格式": "Unsupported text document format.",
    "不支持的表格格式": "Unsupported spreadsheet format.",
    # PDF
    "生成可搜索 PDF 需要 PyMuPDF": "Creating a searchable PDF requires PyMuPDF.",
    "没有可用的 OCR 版面数据，无法生成可搜索 PDF": "No OCR layout data is available, so a searchable PDF can't be created.",
    "普通文字型 PDF 的基础依赖尚未安装。请进入项目的 backend 目录运行：.venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple": (
        "The basic dependencies for text-based PDFs aren't installed. In the project's backend folder, "
        "run: .venv/bin/python -m pip install -r requirements.txt -i "
        "https://pypi.tuna.tsinghua.edu.cn/simple"
    ),
    "PDF 已加密，当前版本不支持输入密码解密，请先在本地解密后再上传。": (
        "This PDF is encrypted, and password-protected PDFs aren't supported yet. Decrypt it locally and "
        "upload it again."
    ),
    "本机 RapidOCR 没有识别出文本": "Local RapidOCR didn't detect any text.",
    "PaddleOCR 官方 API 没有返回可用文本": "The PaddleOCR official API returned no usable text.",
    "MinerU 没有返回可用文本": "MinerU returned no usable text.",
    "在 PDF 原件上改字需要 PyMuPDF。请进入 backend 目录运行：.venv/bin/python -m pip install -r requirements-pdf.txt -i https://pypi.tuna.tsinghua.edu.cn/simple": (
        "Editing text in the original PDF requires PyMuPDF. In the backend folder, run: "
        ".venv/bin/python -m pip install -r requirements-pdf.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"
    ),
    "PDF 脱敏方式只能是 placeholder、black_box 或 asterisk": (
        "PDF redaction style must be placeholder, black_box or asterisk."
    ),
    "页面区域只能使用不可逆涂黑方式导出": "Page regions can only be exported with irreversible black boxes.",
    "页面区域不属于当前 PDF，已停止导出": "A page region doesn't belong to this PDF. Export was stopped.",
    "页面区域超出当前 PDF 页数，已停止导出": "A page region is beyond the last page of this PDF. Export was stopped.",
    "页面区域为空或超出页面": "A page region is empty or outside the page.",
    "归一化页面区域坐标必须在 0 到 1 之间": "Normalized page region coordinates must be between 0 and 1.",
    "不支持的页面区域坐标系": "Unsupported page region coordinate system.",
    "页面区域宽度与当前 PDF 不一致": "The page region width doesn't match this PDF.",
    "页面区域高度与当前 PDF 不一致": "The page region height doesn't match this PDF.",
    "PDF 字段坐标无法对齐，请重新识别后导出。": "PDF field coordinates couldn't be aligned. Run detection again, then export.",
    "PDF 原文与版面数量不一致，且包含逐处排除或复用占位符，无法安全生成可还原 PDF。": (
        "The PDF text and layout counts don't match, and the document has per-occurrence exclusions or "
        "reused placeholders, so a restorable PDF can't be created safely."
    ),
    "页码从 1 开始": "Page numbers start at 1.",
    "目前只支持归一化页面坐标": "Only normalized page coordinates are supported.",
    "框选区域无效": "Invalid box selection.",
    "框选区域超出页面": "The box selection is outside the page.",
    # OCR engines
    "本机 OCR 需要 PyMuPDF": "Local OCR requires PyMuPDF.",
    "OCR 字符坐标与文本长度不一致，已中止以免脱敏错位": (
        "OCR character coordinates don't match the text length. Stopped to avoid misplaced redactions."
    ),
    "本机 RapidOCR 未安装。请进入 backend 目录执行：.venv/bin/python -m pip install rapidocr onnxruntime -i https://pypi.tuna.tsinghua.edu.cn/simple": (
        "Local RapidOCR isn't installed. In the backend folder, run: .venv/bin/python -m pip install "
        "rapidocr onnxruntime -i https://pypi.tuna.tsinghua.edu.cn/simple"
    ),
    "手写模板提取需要 PyMuPDF 和 Pillow": "Handwriting template extraction requires PyMuPDF and Pillow.",
    "印章识别需要 PyMuPDF": "Seal detection requires PyMuPDF.",
    "印章识别需要 OpenCV 和 NumPy": "Seal detection requires OpenCV and NumPy.",
    "当前文档解析引擎不是 MinerU": "The current document parsing engine isn't MinerU.",
    "管理员已选择 MinerU，但还没有填写 Token。请到「系统管理」填写 MinerU Token，申请地址：https://mineru.net/apiManage/token": (
        "An admin selected MinerU but hasn't entered a token yet. Enter a MinerU token in Admin; get one "
        "at https://mineru.net/apiManage/token"
    ),
    "当前文档解析引擎不是 PaddleOCR 官方 API": "The current document parsing engine isn't the PaddleOCR official API.",
    "管理员已选择 PaddleOCR 官方 API，但还没有填写 Access Token。请到「系统管理」填写，申请地址：https://aistudio.baidu.com/account/accessToken": (
        "An admin selected the PaddleOCR official API but hasn't entered an access token yet. Enter it in "
        "Admin; get one at https://aistudio.baidu.com/account/accessToken"
    ),
    "MinerU 还没有返回解析进度": "MinerU hasn't returned parsing progress yet.",
    "MinerU 接口调用失败": "MinerU API call failed. Try again later.",
    "文件是空的，MinerU 无法解析": "The file is empty, so MinerU can't parse it.",
    "文件超过 MinerU 限制（200MB），请拆分后再试": "The file exceeds the MinerU limit (200 MB). Split it and try again.",
    "MinerU 没有返回上传地址，请稍后重试": "MinerU didn't return an upload URL. Try again later.",
    "MinerU Token 无效或已过期。请到 https://mineru.net/apiManage/token 创建 Token，并在系统管理里填写。": (
        "The MinerU token is invalid or expired. Create a token at https://mineru.net/apiManage/token and "
        "enter it in Admin."
    ),
    "今日 MinerU 解析额度已用完，请明天再试或更换账号 Token": (
        "Today's MinerU parsing quota is used up. Try again tomorrow or use a token from another account."
    ),
    "MinerU 返回格式异常": "MinerU returned an unexpected format.",
    "MinerU 结果包损坏，请重试": "The MinerU result package is corrupted. Try again.",
    "MinerU 返回了无法解析的内容": "MinerU returned content that can't be parsed.",
    "MinerU 解析完成但没有返回结果包": "MinerU finished parsing but returned no result package.",
    "MinerU 结果包里没有 Markdown": "The MinerU result package contains no Markdown.",
    "PaddleOCR 官方 API 调用失败": "PaddleOCR official API call failed. Try again later.",
    "文件是空的，PaddleOCR 官方 API 无法解析": "The file is empty, so the PaddleOCR official API can't parse it.",
    "PaddleOCR 官方 API 没有返回任务 ID": "The PaddleOCR official API didn't return a job ID.",
    "PaddleOCR 官方 API 完成了任务，但没有返回可用文本": "The PaddleOCR official API finished the job but returned no usable text.",
    "PaddleOCR Access Token 无效。请到 https://aistudio.baidu.com/account/accessToken 复制 Access Token。": (
        "The PaddleOCR access token is invalid. Copy an access token from https://aistudio.baidu.com/account/accessToken."
    ),
    "PaddleOCR 官方 API 返回格式异常": "The PaddleOCR official API returned an unexpected format.",
    "PaddleOCR 官方 API 返回了无法解析的内容": "The PaddleOCR official API returned content that can't be parsed.",
    # Enhanced recognition models
    "增强识别依赖未安装完整。请进入项目的 backend 目录，重新运行默认依赖安装命令：macOS/Linux 使用 .venv/bin/python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple；Windows 使用 .venv\\Scripts\\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple。": (
        "The enhanced detection dependencies are incomplete. In the project's backend folder, run the "
        "default install command again: on macOS/Linux, .venv/bin/python -m pip install -r "
        "requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple; on Windows, "
        ".venv\\Scripts\\python.exe -m pip install -r requirements.txt -i "
        "https://pypi.tuna.tsinghua.edu.cn/simple."
    ),
    'GLiNER2.5 未安装。请在 backend 目录执行：.venv/bin/python -m pip install "gliner2[local]"': (
        "GLiNER2.5 isn't installed. In the backend folder, run: .venv/bin/python -m pip install "
        '"gliner2[local]"'
    ),
    # Batch processing
    "输入文件夹不存在或不是文件夹": "The input folder doesn't exist or isn't a folder.",
    "请至少选择一种输出格式：MD 或 DOCX": "Select at least one output format: MD or DOCX.",
    "文件夹内未找到可处理文件：支持 .pdf、.doc、.docx、.xls、.xlsx、.txt、.md": (
        "No supported files were found in the folder. Supported types: .pdf, .doc, .docx, .xls, .xlsx, .txt, .md"
    ),
    "共享批处理占位符发生冲突，已中止导出以避免生成不可还原文件。": (
        "Shared batch placeholders conflict. Export was stopped to avoid files that can't be restored."
    ),
    # Chat
    "会话不存在": "Conversation not found.",
    "请填写会话标题": "Enter a conversation title.",
    "请输入要问的内容": "Enter your question.",
    "问答中断，没有收到完整回复": "The chat was interrupted before the full reply arrived.",
    "还没有可引用的脱敏文件。": "There are no redacted copies to reference yet.",
    "找不到这个文件，或它不属于你。": "File not found, or it doesn't belong to you.",
    "这份文件还没有脱敏稿，不能读取原文。请先到数据脱敏处理。": (
        "This file has no redacted copy yet, so it can't be read. Redact it first."
    ),
    "还原稿含有真实信息，不能直接发给大模型。": "Restored copies contain real data and can't be sent to the AI model.",
    "这份文件里没有读到文字，请先到「数据脱敏」识别后再引用。": (
        "No text was found in this file. Run detection in “Redact” first, then reference it."
    ),
    "正在思考…": "Thinking…",
    "正在连接模型…": "Connecting to the model…",
    "正在检索公开资料…": "Searching public sources…",
    "正在读取脱敏稿…": "Reading the redacted copy…",
    "正在查看可引用文件…": "Checking files you can reference…",
    "正在保存生成稿…": "Saving the generated draft…",
    "正在保存工具密钥…": "Saving the tool key…",
    "正在调用工具…": "Calling a tool…",
    "正在整理工具结果…": "Organizing tool results…",
    "正在分析…": "Analyzing…",
    "模型没有返回内容，请再试一次。": "The model returned no content. Try again.",
    "当前没有可用问答模型。请让管理员在「系统管理 → 模型配置」填写 Agnes AI API Key。": (
        "No chat model is available. Ask an admin to enter an Agnes AI API key in Admin → Model settings."
    ),
    "还没有配置问答密钥。请让管理员在「管理」页填写 Agnes AI API Key。": (
        "No chat API key is set. Ask an admin to enter an Agnes AI API key in Admin."
    ),
    "免费问答模型此刻请求太多（每分钟有次数上限），请等半分钟再发一次。": (
        "The free chat model is getting too many requests right now (it has a per-minute limit). "
        "Wait half a minute and send again."
    ),
    "Agnes AI API Key 格式不对，请从 Agnes 控制台复制完整密钥。": (
        "The Agnes AI API key has the wrong format. Copy the full key from the Agnes console."
    ),
    "问答依赖未安装。请在 backend 目录执行：.venv/bin/python -m pip install -r requirements-chat.txt -i https://pypi.tuna.tsinghua.edu.cn/simple": (
        "Chat dependencies aren't installed. In the backend folder, run: .venv/bin/python -m pip install "
        "-r requirements-chat.txt -i https://pypi.tuna.tsinghua.edu.cn/simple"
    ),
    "问答密钥格式不对，B.AI 无法鉴权。请到「系统管理 → 模型配置」填写以 sk- 开头的 API Key，不要填登录密码，也不要填 PaddleOCR / MinerU Token。": (
        "The chat API key has the wrong format, so B.AI can't authenticate. In Admin → Model settings, "
        "enter an API key starting with sk-, not a sign-in password or a PaddleOCR / MinerU token."
    ),
    "所选模型还没有在阿里云百炼开通。请管理员在百炼控制台开通该模型（如智谱 GLM-5.3-Flash）后再试，或先换用其他模型。": (
        "The selected model isn't enabled in Alibaba Cloud Model Studio. Ask an admin to enable it in the "
        "Model Studio console (for example Zhipu GLM-5.3-Flash) and try again, or switch to another "
        "model."
    ),
    "模型服务账户余额不足或已欠费。请管理员充值后再试，或先换用其他模型。": (
        "The model service account has insufficient balance or is overdue. Ask an admin to top it up and try "
        "again, or switch to another model."
    ),
    "问答密钥无效或已过期。请到「系统管理 → 模型配置」重新填写 Agnes AI API Key。": (
        "The chat API key is invalid or expired. Enter the Agnes AI API key again in Admin → Model "
        "settings."
    ),
    "模型调用了未挂载的工具名。本工作台走的是已绑定的 Composio 检索（请用 web_search）。请把问题再发一次。": (
        "The model called a tool that isn't attached. This workspace uses the connected Composio search "
        "(web_search). Send your question again."
    ),
    "问答 API Key 格式不对。B.AI 密钥一般以 sk- 开头，不要填写登录密码，也不要填 PaddleOCR / MinerU Token。": (
        "The chat API key has the wrong format. B.AI keys usually start with sk-; don't enter a sign-in "
        "password or a PaddleOCR / MinerU token."
    ),
    "DeepSeek API Key 格式不对，应以 sk- 开头。": "The DeepSeek API key has the wrong format. It should start with sk-.",
    "阿里云百炼 API Key 格式不对，应以 sk- 开头。": (
        "The Alibaba Cloud Model Studio API key has the wrong format. It should start with sk-."
    ),
    "阿里云百炼": "Alibaba Cloud Model Studio",
    "当前模型": "the current model",
    "管理员未开启联网检索": "An admin hasn't turned on web search.",
    "已配置 Base URL（如 B.AI 兼容网关），不支持 OpenAI 官方联网工具": (
        "A base URL is set (such as a B.AI-compatible gateway), so OpenAI's built-in web search tool "
        "isn't supported."
    ),
    "未安装问答 SDK（requirements-chat.txt）": "The chat SDK isn't installed (requirements-chat.txt).",
    "Composio Connect 消费者密钥无效。请打开 https://composio.dev → For You → 会话和 API 密钥，复制或再生 ck_ 开头的密钥。": (
        "The Composio Connect consumer key is invalid. Open https://composio.dev → For You → Sessions and API "
        "keys, then copy or regenerate a key starting with ck_."
    ),
    "Composio 项目密钥无效。请打开 https://composio.dev → Settings → Project Settings → API Keys 复制一把 ak_ 开头的项目密钥。": (
        "The Composio project key is invalid. Open https://composio.dev → Settings → Project Settings → API Keys "
        "and copy a project key starting with ak_."
    ),
    "Composio 拒绝访问。请检查项目权限，或换一把密钥后再试。": (
        "Composio denied access. Check the project permissions, or try another key."
    ),
    "连不上 Composio 服务，请检查本机网络后重试。": "Couldn't reach Composio. Check your network and try again.",
    "未安装 MCP 客户端，无法使用 ck_ 消费者密钥。": "The MCP client isn't installed, so ck_ consumer keys can't be used.",
    "Composio Connect 已连通，但未返回可调用的工具。": "Composio Connect is connected but returned no callable tools.",
    "未安装 Composio SDK（requirements-chat.txt）。": "The Composio SDK isn't installed (requirements-chat.txt).",
    "密钥无效。请打开 https://composio.dev，到「会话和 API 密钥」复制 ck_ 密钥，或到 Settings → Project Settings → API Keys 复制 ak_ 项目密钥。": (
        "Invalid key. Open https://composio.dev and copy a ck_ key from Sessions and API keys, or copy an ak_ "
        "project key from Settings → Project Settings → API Keys."
    ),
    "工具超市已由管理员开通，全体用户可直接使用，无需再提供密钥。": (
        "An admin has already enabled the tool marketplace for everyone, so no key is needed."
    ),
    "当前环境变量 COMPOSIO_API_KEY 无效。请管理员在运行环境里换成新密钥后重启；聊天无法覆盖环境变量。": (
        "The COMPOSIO_API_KEY environment variable is invalid. Ask an admin to set a new key in the "
        "runtime environment and restart. Chat can't override environment variables."
    ),
    "消费者密钥（MCP）": "consumer key (MCP)",
    "项目密钥（SDK）": "project key (SDK)",
    "请提供要搜索的关键词。": "Enter keywords to search for.",
    "未配置联网工具。请先绑定 Composio 密钥（ck_ 或 ak_）后再搜索。": (
        "No web search tool is set up. Connect a Composio key (ck_ or ak_) first, then search."
    ),
    "已绑定 Composio 消费者密钥，但这次没拿到检索结果。请把问题再发一次，助手会改用已挂载的搜索工具。": (
        "A Composio consumer key is connected, but no search results came back this time. Send your question "
        "again and the assistant will use the attached search tool."
    ),
    "联网检索没有返回结果。请换个关键词再试，或检查 Composio 密钥是否有效。": (
        "Web search returned no results. Try different keywords, or check that the Composio key is valid."
    ),
    "当前没有可列出的文件。": "There are no files to list.",
    "当前不能读取文件。": "Files can't be read right now.",
    "当前不能保存文件。": "Files can't be saved right now.",
    # Site analytics settings
    "Google 服务账号密钥要粘贴完整的 JSON 文件内容": "Paste the full JSON content of the Google service account key file.",
    "Google 服务账号密钥里缺少 client_email 或 private_key": (
        "The Google service account key is missing client_email or private_key."
    ),
    "Umami 地址要以 http:// 或 https:// 开头": "The Umami URL must start with http:// or https://.",
    "缺少 Umami 的 API token 或用户名密码": "The Umami API token, or username and password, is missing.",
    "Umami 登录没有返回 token": "Umami sign-in didn't return a token.",
    "连接不上 Umami": "Couldn't connect to Umami.",
    # Licensing
    "机器码不正确": "Invalid machine code.",
    "激活码无效或已停用": "The activation code is invalid or has been deactivated.",
    "这份授权已到期，请续费": "This license has expired. Renew it to continue.",
    "设备信息不正确": "Invalid device information.",
    "授权不存在": "License not found.",
    "这份授权已停用": "This license has been deactivated.",
    "这台电脑的授权已被释放": "The license on this computer has been released.",
    "授权文件格式不正确": "Invalid license file format.",
    "授权文件的签名密钥未知，请更新软件": "The license file is signed with an unknown key. Update the app.",
    "授权签名密钥未配置": "The license signing key is not configured.",
    "授权文件签名无效": "Invalid license file signature.",
    "另一台电脑": "another computer",
    "免费试用": "Free trial",
    "授权": "License",
    "首月体验": "First-month trial",
    "年付": "Annual",
    "买断": "Perpetual",
    "永久": "Perpetual",
    "电脑时间早于上次使用的时间，请校准时间后再打开。": (
        "This computer's clock is earlier than the last time the app was used. Correct the clock and open the app again."
    ),
    "这份授权不属于这台电脑，请重新激活。": "This license doesn't belong to this computer. Activate it again.",
    "电脑时间早于授权签发时间，请校准时间，或联网后刷新授权。": (
        "This computer's clock is earlier than the license issue time. Correct the clock, or go online and refresh "
        "the license."
    ),
    "授权需要联网刷新：请连接网络后点「刷新授权」。": (
        "The license needs an online refresh. Connect to the internet and click “Refresh license”."
    ),
    "连不上授权服务器，请检查网络后重试": "Couldn't reach the license server. Check your network and try again.",
    "这份授权不属于这台电脑": "This license doesn't belong to this computer.",
    "请输入激活码": "Enter an activation code.",
    "该离线授权文件签发于停用或暂停之前，请联网点击「同步授权状态」或联系客服获取最新签发的离线续期文件。": (
        "This offline license file was issued before the license was suspended or deactivated. Go online and click "
        "“Sync license status” or contact support for a newly issued offline renewal file."
    ),
    # Desktop updates & runtime
    "更新渠道只能是 stable 或 beta": "Update channel must be stable or beta.",
    "开发版不检查更新": "Development builds don't check for updates.",
    "连不上更新服务，请检查网络后重试": "Couldn't reach the update server. Check your network and try again.",
    "更新服务暂时不可用，请稍后再试": "The update server is temporarily unavailable. Try again later.",
    "没有可下载的新版本，请先检查更新": "No new version is ready to download. Check for updates first.",
    "这个版本的下载地址不正确，请到官网下载": "The download link for this version is invalid. Download it from the website.",
    "这个版本缺少校验值，请到官网下载": "This version is missing a checksum. Download it from the website.",
    "下载的安装包校验不通过，已删除，请重试或到官网下载": (
        "The downloaded installer failed verification and was removed. Try again or download it from the website."
    ),
    "下载中断，请检查网络后重试": "Download interrupted. Check your network and try again.",
    "安装包还没有下载完成": "The installer hasn't finished downloading yet.",
    "本地模型 + 规则引擎": "Local model + rule engine",
    "下载目录路径格式不正确": "Invalid download folder path.",
    "所选路径是文件而不是文件夹，请填写文件夹路径": "That path is a file, not a folder. Enter a folder path.",
    "出于安全保护，不允许保存或直接执行脚本与可执行程序文件": (
        "For security protection, saving or directly launching scripts or executable files is not allowed."
    ),
    "无法创建或访问该下载目录，请检查路径和读写权限": (
        "Couldn't create or access that download folder. Check the path and permissions."
    ),
    "该下载目录没有写入权限，请更换其他文件夹": "That download folder isn't writable. Choose another folder.",
    "无法访问默认下载目录，请在设置中重新指定": (
        "Couldn't access the download folder. Choose another folder in Settings."
    ),
    "保存文件到下载目录失败，请检查磁盘空间和目录权限": (
        "Couldn't save the file to the download folder. Check disk space and folder permissions."
    ),
    "不支持保存或打开可执行程序与脚本文件": "Saving or opening executable programs and script files is not allowed.",
    "本软件需凭激活码解锁使用。请输入激活码（或导入离线授权文件）后即可启用全部功能。": (
        "This app requires an activation code. Enter an activation code (or import an offline license file) to unlock all features."
    ),
    "这份授权已被管理员停用或吊销，请联系客服或输入新激活码。": (
        "This license has been deactivated or revoked by an admin. Contact support or enter a new activation code."
    ),
    "当前授权未开通「批量脱敏」功能，请联系管理员升级授权。": (
        "Your current license does not include Batch Redaction. Contact an admin to upgrade."
    ),
    "当前授权已被管理员限制「导出文件」功能。": (
        "File export has been restricted by an admin on your current license."
    ),
    "当前授权已被管理员限制「OCR 与印章识别」功能。": (
        "OCR and seal detection have been restricted by an admin on your current license."
    ),
    "未激活": "Unactivated",
    "已暂停": "Suspended",
    "已释放": "Released",
    "已停用": "Deactivated",
    "仅允许打开或定位下载目录与工作台存储目录内的文件": (
        "Only files inside the download folder and workspace storage folder can be opened or revealed."
    ),
    "当前授权已被管理员限制「AI 深度识别」功能。": "Your license doesn't allow AI deep detection.",
    "无法读取 Word 文档：文件已损坏或不是有效的 .docx 格式": "Couldn't read the Word document: the file is corrupted or not a valid .docx file.",
    "无法读取 Excel 表格：文件已损坏或不是有效的 .xlsx 格式": "Couldn't read the Excel spreadsheet: the file is corrupted or not a valid .xlsx file.",
    "无法读取 Excel 表格：文件已损坏或不包含工作表": "Couldn't read the Excel spreadsheet: the file is corrupted or has no worksheets.",
    "无法读取 PPT 演示文稿：文件已损坏或不是有效的 .pptx 格式": "Couldn't read the PowerPoint presentation: the file is corrupted or not a valid .pptx file.",
    "无法读取图片文件：文件已损坏或格式不受支持": "Couldn't read the image file: the file is corrupted or in an unsupported format.",
    "图片文件为空": "The image file is empty.",
    "文件已损坏或不是有效的 PDF 格式": "The file is corrupted or not a valid PDF.",
    "CSV/TSV 格式已损坏，无法解析。": "The CSV/TSV file is corrupted and can't be parsed.",
    "脱敏映射表格式无效": "Invalid redaction map format.",
    "脱敏映射条目格式无效": "Invalid redaction map item format.",
    "脱敏映射条目缺少必要字段": "A redaction map item is missing required fields.",
    "脱敏映射条目数值字段类型无效": "Invalid numeric field type in redaction map item.",
    "脱敏映射条目数值字段格式无效": "Invalid numeric field format in redaction map item.",
    "pdf_layout 格式无效": "Invalid pdf_layout format.",
    "锁定字段类型格式无效": "Invalid locked_types format.",
    "source_file 格式无效": "Invalid source_file format.",
    "existing_map 格式无效": "Invalid existing_map format.",
    "exclusions 格式无效": "Invalid exclusions format.",
    "items 格式无效": "Invalid items format.",
    "文件名格式无效": "Invalid filename format.",
    "文件内容格式无效": "Invalid file content format.",
    "文件编码格式无效": "Invalid file encoding format.",
    "字段类型列表格式无效": "Invalid entity_types format.",
    "扩展规则列表格式无效": "Invalid extra_rule_ids format.",
    "文本内容格式无效": "Invalid text format.",
    "待还原文本格式无效": "Invalid redacted_text format.",
    "脱敏文本格式无效": "Invalid redacted_text format.",
    "min_chars_per_page 格式无效": "Invalid min_chars_per_page format.",
    "pdf_meta 格式无效": "Invalid pdf_meta format.",
    "pages_using_ocr 格式无效": "Invalid pages_using_ocr format.",
    "remote_ocr_pages 格式无效": "Invalid remote_ocr_pages format.",
    "source_text 格式无效": "Invalid source_text format.",
    "原文格式无效": "Invalid source_text format.",
    "页码格式无效": "Invalid page number format.",
    "max_pages 格式无效": "Invalid max_pages format.",
    "标注条目列表格式无效": "Invalid manual field items format.",
    "文件内容不是有效的 PDF 文档": "The file content is not a valid PDF document.",
}

# Chinese with {name} placeholders → English. {pages} is the optional "（页码：1、2）" hint of the
# scanned-PDF messages and {plan} a license plan name used inside a sentence.
_TEMPLATE_SOURCES: tuple[tuple[str, str], ...] = (
    ("正在检查页面：已完成 {current}/{total} 页", "Checking pages: {current} of {total} completed."),
    ("页面检查完成，共 {total} 页", "Page check complete: {total} pages."),
    ("正在提取页面文字：已完成 {current}/{total} 页", "Extracting page text: {current} of {total} completed."),
    ("正在识别扫描页面：已完成 {current}/{total} 页", "Recognizing scanned pages: {current} of {total} completed."),
    ("扫描页面识别完成，共 {total} 页", "Scanned page recognition complete: {total} pages."),
    ("正在检查页内图片：已完成 {current}/{total} 页", "Checking embedded images: {current} of {total} pages completed."),
    ("正在定位敏感内容：已完成 {current}/{total} 页", "Locating sensitive content: {current} of {total} pages completed."),
    ("敏感内容定位完成，共 {total} 页；正在校验文字位置", "Sensitive content located in {total} pages. Checking text positions…"),
    ("正在应用脱敏：已完成 {current}/{total} 页", "Applying redactions: {current} of {total} pages completed."),
    ("页面脱敏已完成，共 {total} 页；正在生成文件", "Redaction complete for {total} pages. Generating file…"),

    ("在线体验版每个账号累计可上传 {count} 份文件，删除文件不会恢复额度。继续上传请下载「青椒智能脱敏」客户端；已有文件仍可查看和处理。", (
        "Each online account can upload {count} files in total. Deleting files does not reset this allowance. Download the QingJiao Redact Desktop App to upload more; existing files remain available to view and process."
    )),
    ("文件超过 {mb}MB", "Files can't be larger than {mb} MB."),
    ("文件超过 {mb}MB。", "Files can't be larger than {mb} MB."),
    ("一次最多标注 {count} 个字段。", "You can label at most {count} fields at a time."),
    ("批量文件夹必须位于当前账号目录：{root}", "The batch folder must be inside your account folder: {root}"),
    ("暂不支持的文件类型：{suffix}", "Unsupported file type: {suffix}"),
    ("试用期间单个文件不能超过 {mb}MB，注册后可上传更大的文件", (
        "Guests can upload files up to {mb} MB. Sign up to upload larger files."
    )),
    ("试用期间最多处理 {count} 个文件，注册后不限数量", "Guests can process up to {count} files. Sign up for unlimited files."),
    ("试用期间最多处理 {count} 个文件，注册后可下载结果或下载桌面端无限量使用", "Guests can process up to {count} files. Sign up to download results, or get the Desktop App for unlimited local files."),
    ("在线体验版每个账号最多处理 {count} 个文件。如需不限数量、批量脱敏与 100% 本地离线处理，请下载「青椒智能脱敏」桌面端（官网价格页可直接免费领取体验激活码）。", (
        "Online trial accounts can process up to {count} files. For unlimited files, batch redaction, and 100% offline processing, download the QingJiao Redact Desktop App (claim a free trial code on the Pricing page)."
    )),
    ("生产配置不安全：{problems}", "Unsafe production configuration: {problems}"),
    ("{count} 篇文档迁移后内容不一致：{names}", "{count} documents differ after migration: {names}"),
    ("「{name}」还没有脱敏稿。请先到「数据脱敏」处理后再引用。", (
        "“{name}” has no redacted copy yet. Redact it first, then reference it."
    )),
    ("已保存生成稿 {id} {name}", "Saved generated draft {id} {name}"),
    ("{provider}尚未配置可用的 API Key。", "No usable API key is configured for {provider}."),
    ("工具超市挂载失败：{name}", "Couldn't attach the tool marketplace: {name}"),
    ("工具超市{kind}已保存。请把刚才那句话再发一次，即可使用联网搜索等外部工具。", "Tool marketplace {kind} saved. Send your last message again to use web search and other external tools."),
    ("{problem} 请确认复制完整，不要漏字符。", "{problem} Make sure you copied the whole key without missing characters."),
    ("检测到 {count} 个占位符不在当前账号的映射表里；为避免生成不完整还原稿，本次操作已中止。", (
        "Placeholders not in your account's mapping: {count}. The operation was stopped to avoid an "
        "incomplete restored copy."
    )),
    ("占位符 {token} 已对应其他原文，不能保存冲突映射。", (
        "Placeholder {token} already maps to a different original, so this conflicting mapping can't be "
        "saved."
    )),
    ("占位符 {token} 映射冲突，请重新脱敏后保存。", (
        "Placeholder {token} has a conflicting mapping. Redact the file again before saving."
    )),
    ("原文“{original}”已分配其他占位符，不能重复编号。", (
        "The original “{original}” already has a different placeholder and can't be numbered again."
    )),
    ("LibreOffice 转 PDF 失败：{detail}", "Couldn't convert the file to PDF with LibreOffice: {detail}"),
    ("处理 {suffix} 需要本机 LibreOffice；请安装后重试。", "Processing {suffix} files requires LibreOffice on this computer. Install it and try again."),
    ("{suffix} 转 {target} 失败：{detail}", "Couldn't convert {suffix} to {target}: {detail}"),
    ("不支持预览 {suffix} 文件。", "Preview isn't supported for {suffix} files."),
    ("无法读取 PDF：{error}", "Couldn't read the PDF: {error}"),
    ("正则表达式语法无效：{error}", "Invalid regular expression syntax: {error}"),
    ("脱敏映射字段 {key} 格式无效", "Invalid format for redaction map field {key}."),
    ("脱敏映射条目字段 {key} 类型无效", "Invalid type for redaction map item field {key}."),
    ("脱敏区域字段 {key} 格式无效", "Invalid format for redaction region field {key}."),
    (
        "检测到图片型或扫描型 PDF{pages}，普通文字提取无法读取这些页面。\n\nPDF OCR 组件默认不安装。请进入项目的 backend 目录运行：\n"
        "macOS / Linux：.venv/bin/python -m pip install -r requirements-pdf.txt -i https://pypi.tuna.tsinghua.edu.cn/simple\n"
        "Windows：.venv\\Scripts\\python.exe -m pip install -r requirements-pdf.txt -i https://pypi.tuna.tsinghua.edu.cn/simple\n\n"
        "安装完成后重新启动工具，在设置中打开「PDF OCR 兜底」，再重新识别。若管理员已配置 PaddleOCR 官方 API 或 MinerU，打开 OCR 兜底后会走云端接口，不必再装本机 OCR。",
        (
            "This PDF has image-only or scanned pages{pages}, which plain text extraction can't read.\n\nThe "
            "PDF OCR component isn't installed by default. In the project's backend folder, run:\nmacOS / "
            "Linux: .venv/bin/python -m pip install -r requirements-pdf.txt -i "
            "https://pypi.tuna.tsinghua.edu.cn/simple\nWindows: .venv\\Scripts\\python.exe -m pip install -r "
            "requirements-pdf.txt -i https://pypi.tuna.tsinghua.edu.cn/simple\n\nThen restart the app, turn on "
            "“PDF OCR fallback” in Settings and run detection again. If an admin has set up the PaddleOCR "
            "official API or MinerU, OCR fallback uses that cloud service and you don't need local OCR."
        ),
    ),
    (
        "检测到图片型或扫描型 PDF{pages}。当前解析引擎是 MinerU，但管理员还没有填写 Token。请到「系统管理」配置 MinerU Token，或改用 PaddleOCR 官方 API。",
        (
            "This PDF has image-only or scanned pages{pages}. The current parsing engine is MinerU, but an "
            "admin hasn't entered a token yet. Set up a MinerU token in Admin, or switch to the PaddleOCR "
            "official API."
        ),
    ),
    (
        "检测到图片型或扫描型 PDF{pages}。当前解析引擎是 PaddleOCR 官方 API，但管理员还没有填写 Access Token。请到「系统管理」配置，申请地址：https://aistudio.baidu.com/account/accessToken",
        (
            "This PDF has image-only or scanned pages{pages}. The current parsing engine is the PaddleOCR "
            "official API, but an admin hasn't entered an access token yet. Set it up in Admin; get one at "
            "https://aistudio.baidu.com/account/accessToken"
        ),
    ),
    (
        "检测到图片型或扫描型 PDF{pages}。请在设置中打开「PDF OCR 兜底」，将使用管理员配置的 MinerU API 解析整份文档。",
        (
            "This PDF has image-only or scanned pages{pages}. Turn on “PDF OCR fallback” in Settings to parse "
            "the whole document with the MinerU API your admin set up."
        ),
    ),
    (
        "检测到图片型或扫描型 PDF{pages}。请在设置中打开「PDF OCR 兜底」，将使用管理员配置的 PaddleOCR 官方 API 解析整份文档。",
        (
            "This PDF has image-only or scanned pages{pages}. Turn on “PDF OCR fallback” in Settings to parse "
            "the whole document with the PaddleOCR official API your admin set up."
        ),
    ),
    ("MinerU 解析超时（最后状态：{state}），请稍后重试或换更小的文件", "MinerU parsing timed out (last state: {state}). Try again later or use a smaller file."),
    ("找不到要解析的文件：{source}", "File to parse not found: {source}"),
    ("无法连接 MinerU：{reason}", "Couldn't connect to MinerU: {reason}"),
    ("PaddleOCR 官方 API 解析超时（最后状态：{state}）", "The PaddleOCR official API timed out (last state: {state})."),
    ("PaddleOCR 官方 API：{message}", "PaddleOCR official API: {message}"),
    ("PaddleOCR 官方 API HTTP {code}", "PaddleOCR official API HTTP {code}"),
    ("无法连接 PaddleOCR 官方 API：{reason}", "Couldn't connect to the PaddleOCR official API: {reason}"),
    ("未知手写模板：{template}", "Unknown handwriting template: {template}"),
    ("Ollama 调用失败：{error}", "Couldn't call Ollama: {error}"),
    (
        "ERNIE 实体识别模型不在 {path}。请把模型目录（config.json、model.safetensors、vocab.txt）放到该位置，或用 SZZZ_ERNIE_NER_MODEL 指向它。",
        (
            "The ERNIE entity detection model isn't at {path}. Put the model folder (config.json, "
            "model.safetensors, vocab.txt) there, or point SZZZ_ERNIE_NER_MODEL to it."
        ),
    ),
    (
        "增强识别模型加载失败，通常是依赖版本冲突（例如 numpy 与 torch、transformers 不匹配）。请按 {requirements} 重建 {venv} 后重试。原始错误：{error}",
        (
            "The enhanced detection model failed to load, usually because of conflicting dependency versions "
            "(for example numpy not matching torch or transformers). Rebuild {venv} from {requirements} and "
            "try again. Original error: {error}"
        ),
    ),
    ("Umami 返回 {code}", "Umami returned {code}."),
    ("未知的授权类型：{plan_id}", "Unknown license type: {plan_id}"),
    ("30 天内最多释放 {count} 次，如需换机请联系客服", "A license can be released at most {count} times in 30 days. Contact support to move to a new computer."),
    ("这份授权已在「{names}」上使用。请先在那台电脑上释放授权，或加购设备。", (
        "This license is already in use on “{names}”. Release it on that computer first, or buy another "
        "device seat."
    )),
    ("{days} 天试用已结束。仍可查看、导出和还原已处理的文件；激活后即可继续处理新文件。", "The {days}-day trial has ended. You can still view, export and restore processed files; activate to process new files."),
    ("免费试用中，还剩 {days} 天。", "Free trial: {days} days left."),
    ("{error}，请重新激活。", "{error} Activate it again."),
    ("{plan}已于 {date} 到期。仍可查看、导出和还原已处理的文件；续费后即可继续处理新文件。", "Your {plan}license expired on {date}. You can still view, export and restore processed files; renew to process new files."),
    ("更新服务已于 {date} 到期，当前版本发布于其后。可以续费更新服务，或安装到期前发布的版本。", "Your update service expired on {date}, and this version was released after that. Renew the update service, or install a version released before it expired."),
    ("{plan}已激活。", "Your {plan}license is active."),
    ("授权服务器返回错误（{code}）", "The license server returned an error ({code})."),
    ("更新服务返回错误（{code}）", "The update server returned an error ({code})."),
    ("下载失败（{code}），请稍后重试", "Download failed ({code}). Try again later."),
    ("请手动打开安装包：{path}", "Open the installer manually: {path}"),
    ("识别：{name}", "Detecting: {name}"),
    ("导出：{name}", "Exporting: {name}"),
    ("正在读取第 {current}/{total} 个工作表", "Reading sheet {current} of {total}."),
    ("正在扫描单元格 {current}/{total}", "Scanning cell {current} of {total}."),
    ("正在识别第 {current}/{total} 批单元格", "Recognizing cell batch {current} of {total}."),
    ("已识别 {current}/{total} 批单元格", "Recognized {current} of {total} cell batches."),
    ("正在处理第 {current}/{total} 页", "Processing page {current} of {total}."),
    ("第 {page} 页过大，无法处理，请拆分该页后重试。", "Page {page} is too large to process. Split that page and try again."),
)

_PAGES = r"(?:（页码：(?P<pages>[\d、]+)）)?"
_PLAN_NAMES = {
    "授权": "",
    "免费试用": "free trial",
    "首月体验": "first-month trial",
    "年付": "annual",
    "买断": "perpetual",
    "永久": "perpetual",
    "Free trial": "free trial",
    "First-month trial": "first-month trial",
    "Annual": "annual",
    "Perpetual": "perpetual",
}
_LIST_SEPARATORS = ("；", "、")


def _compile(source: str) -> re.Pattern[str]:
    parts = re.split(r"\{(\w+)\}", source)
    pattern = []
    for index, part in enumerate(parts):
        if index % 2 == 0:
            pattern.append(re.escape(part))
        elif part == "pages":
            pattern.append(_PAGES)
        else:
            pattern.append(f"(?P<{part}>.+?)")
    return re.compile("".join(pattern), re.S)


TEMPLATES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (_compile(source), english) for source, english in _TEMPLATE_SOURCES
)


def _part(name: str, value: str | None) -> str:
    if not value:
        return ""
    if name == "pages":
        return " (pages " + ", ".join(value.split("、")) + ")"
    if name == "plan":
        plan = _PLAN_NAMES.get(value.strip(), value.strip())
        return plan + " " if plan else ""
    if name == "names":
        return ", ".join(to_english(item) for item in value.split("、"))
    return to_english(value)


def _translate_list(message: str) -> str | None:
    for separator in _LIST_SEPARATORS:
        if separator not in message:
            continue
        parts = message.split(separator)
        translated = [_lookup(part.strip()) for part in parts]
        if all(item is not None for item in translated):
            return ("; " if separator == "；" else ", ").join(translated)  # type: ignore[arg-type]
    return None


def _lookup(message: str) -> str | None:
    if message in MESSAGES:
        return MESSAGES[message]
    for pattern, english in TEMPLATES:
        matched = pattern.fullmatch(message)
        if matched:
            return english.format_map({name: _part(name, value) for name, value in matched.groupdict().items()})
    return _translate_list(message)


def to_english(message: str) -> str:
    """English text for a known Chinese user message; anything else comes back unchanged."""
    if not isinstance(message, str) or not message:
        return message
    stripped = message.strip()
    translated = _lookup(stripped)
    return message if translated is None else translated


def english_fields(payload: dict, *keys: str) -> dict:
    """Copy of ``payload`` with the given string fields translated."""
    out = dict(payload)
    for key in keys:
        if isinstance(out.get(key), str):
            out[key] = to_english(out[key])
    return out


def localize(message: str) -> str:
    """Translate user-facing Chinese messages to English when SZZZ_REGION=global."""
    if not isinstance(message, str) or not message:
        return message
    from . import config

    return to_english(message) if config.is_global_region() else message
