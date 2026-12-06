from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


_SOFFICE_CANDIDATES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/opt/homebrew/bin/soffice",
    "/usr/local/bin/soffice",
    "/usr/bin/soffice",
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
)


_SOFFICE_CACHE: tuple[str, str | None] | None = None


def find_soffice() -> str | None:
    global _SOFFICE_CACHE
    configured = os.environ.get("SZZZ_SOFFICE", "").strip()
    if configured:
        if Path(configured).is_file() and os.access(configured, os.X_OK): return configured
        raise RuntimeError("SZZZ_SOFFICE 指向的 LibreOffice 程序不可执行。")
    if _SOFFICE_CACHE is not None and _SOFFICE_CACHE[0] == "":
        return _SOFFICE_CACHE[1]
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/libreoffice-headless/libreoffice/LibreOfficeDev.app/Contents/MacOS/soffice"
    if bundled.is_file() and os.access(bundled, os.X_OK):
        _SOFFICE_CACHE = ("", str(bundled))
        return _SOFFICE_CACHE[1]
    found = shutil.which("soffice")
    if found:
        _SOFFICE_CACHE = ("", found)
        return found
    for candidate in _SOFFICE_CANDIDATES:
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            _SOFFICE_CACHE = ("", candidate)
            return candidate
    _SOFFICE_CACHE = ("", None)
    return None


def convert_to_pdf(
    input_path: Path,
    output_dir: Path,
    *,
    timeout: int = 180,
    profile_dir: Path | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    soffice = find_soffice()
    if not soffice:
        raise RuntimeError("未找到 LibreOffice（soffice）。请先安装 LibreOffice 后再预览 Excel。")

    output_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = profile_dir or output_dir / "lo-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    suffix = input_path.suffix.lower()
    output_path = output_dir / f"{input_path.stem}.pdf"
    convert_targets = (
        (
            'pdf:calc_pdf_Export:{"SinglePageSheets":{"type":"boolean","value":"true"}}',
            "pdf:calc_pdf_Export",
            "pdf",
        )
        if suffix in {".xls", ".xlsx"}
        else ("pdf:writer_pdf_Export", "pdf")
    )
    last_detail = ""
    for convert_to in convert_targets:
        if output_path.exists():
            output_path.unlink()
        result = subprocess.run(
            [
                soffice,
                "--headless",
                "--norestore",
                "--nolockcheck",
                f"-env:UserInstallation={profile_dir.resolve().as_uri()}",
                "--convert-to",
                convert_to,
                "--outdir",
                str(output_dir),
                str(input_path.resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
        if result.returncode == 0 and output_path.exists() and output_path.stat().st_size > 0:
            return output_path
        last_detail = (result.stderr or result.stdout or "").strip()
    raise RuntimeError(f"LibreOffice 转 PDF 失败：{last_detail or '未生成 PDF'}")


def convert_office(input_path: Path, output_dir: Path, target: str, *, timeout=120) -> Path:
    """Isolated LibreOffice profile allows concurrent conversions without lock races."""
    if input_path.suffix.lower() == '.' + target: return input_path
    if target == 'xlsx' and input_path.suffix.lower() in {'.csv', '.tsv'}:
        from ..xlsx.delimited_io import to_xlsx
        return to_xlsx(input_path, output_dir / (input_path.stem + '.xlsx'))
    soffice = find_soffice()
    if not soffice: raise RuntimeError(f'处理 {input_path.suffix} 需要本机 LibreOffice；请安装后重试。')
    output_dir.mkdir(parents=True, exist_ok=True)
    profile = output_dir / 'lo-profile'
    result = subprocess.run([soffice, '--headless', '--norestore', '--nolockcheck',
                            f'-env:UserInstallation={profile.resolve().as_uri()}',
                            '--convert-to', target, '--outdir', str(output_dir), str(input_path.resolve())],
                           capture_output=True, text=True, timeout=timeout, check=False)
    output = output_dir / f'{input_path.stem}.{target}'
    if result.returncode or not output.exists() or not output.stat().st_size:
        raise RuntimeError(f'{input_path.suffix} 转 {target} 失败：{(result.stderr or result.stdout or "未生成文件")[:500]}')
    return output
