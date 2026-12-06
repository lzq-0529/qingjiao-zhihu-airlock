from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .formats.docx.docx_io import extract_docx_text, redact_docx, restore_docx
from .formats.xlsx.xlsx_io import extract_xlsx_text, redact_xlsx, restore_xlsx
from .domain.models import RedactionMap
from .recognition.redactor import redact_text
from .domain.restorer import require_complete_restoration, restore_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="szzz redact desk",
        description="Local text redaction prototype.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    redact_parser = subparsers.add_parser("redact", help="Redact a .txt, .docx or .xlsx file.")
    redact_parser.add_argument("input", type=Path)
    redact_parser.add_argument("--output", type=Path)
    redact_parser.add_argument("--map", type=Path, required=True)

    restore_parser = subparsers.add_parser(
        "restore", help="Restore a redacted plain text file."
    )
    restore_parser.add_argument("input", type=Path)
    restore_parser.add_argument("--output", type=Path)
    restore_parser.add_argument("--map", type=Path, required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "redact":
        if args.input.suffix.lower() == ".docx":
            if not args.output:
                raise SystemExit("Redacting .docx requires --output.")
            redaction_map = redact_docx(args.input, args.output, source_file=str(args.input))
        elif args.input.suffix.lower() == ".xlsx":
            if not args.output:
                raise SystemExit("Redacting .xlsx requires --output.")
            redaction_map = redact_xlsx(args.input, args.output, source_file=str(args.input))
        else:
            text = args.input.read_text(encoding="utf-8")
            redacted_text, redaction_map = redact_text(text, source_file=str(args.input))

            if args.output:
                args.output.write_text(redacted_text, encoding="utf-8")
            else:
                sys.stdout.write(redacted_text)

        args.map.write_text(
            json.dumps(redaction_map.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return 0

    if args.command == "restore":
        map_data = json.loads(args.map.read_text(encoding="utf-8"))
        redaction_map = RedactionMap.from_dict(map_data)

        if args.input.suffix.lower() == ".docx":
            if not args.output:
                raise SystemExit("Restoring .docx requires --output.")
            require_complete_restoration(extract_docx_text(args.input), redaction_map)
            restore_docx(args.input, args.output, redaction_map)
        elif args.input.suffix.lower() == ".xlsx":
            if not args.output:
                raise SystemExit("Restoring .xlsx requires --output.")
            require_complete_restoration(extract_xlsx_text(args.input), redaction_map)
            restore_xlsx(args.input, args.output, redaction_map)
        else:
            redacted_text = args.input.read_text(encoding="utf-8")
            require_complete_restoration(redacted_text, redaction_map)
            restored_text = restore_text(redacted_text, redaction_map)

            if args.output:
                args.output.write_text(restored_text, encoding="utf-8")
            else:
                sys.stdout.write(restored_text)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
