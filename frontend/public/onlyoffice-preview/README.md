# Office 原件预览资源

Excel / Word / PPT 预览与 MinerU 相同：浏览器里的 OnlyOffice（`x2t.wasm` + DocsAPI）。

体积较大，不进 Git。第一次使用前在项目根目录执行：

```bash
python3 scripts/fetch_office_preview.py
```

会下载到本目录的 `wasm/`、`web-apps/`、`sdkjs/`。
