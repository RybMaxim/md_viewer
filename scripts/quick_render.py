from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from main import MarkdownRenderer


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Quick markdown render to HTML")
    parser.add_argument("input", help="Path to markdown file")
    parser.add_argument(
        "-o",
        "--output",
        default="preview_quick.html",
        help="Output HTML path (default: preview_quick.html)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    src = Path(args.input).resolve()
    out = Path(args.output).resolve()

    if not src.exists() or not src.is_file():
        raise SystemExit(f"Input file not found: {src}")

    text = src.read_text(encoding="utf-8")
    renderer = MarkdownRenderer()
    html_page = renderer.build_page(text, src.name)

    out.write_text(html_page, encoding="utf-8")

    math_count = html_page.count("<math")
    fallback_count = html_page.count('<code class="math-error">')

    print(f"Rendered: {src}")
    print(f"Output:   {out}")
    print(f"Math tags: {math_count}")
    print(f"Fallbacks: {fallback_count}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
