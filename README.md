# md_viewer

Simple and convenient Markdown editor and renderer for Windows.

md_viewer is a compact desktop app for opening, editing, previewing, and exporting Markdown files without installing Python on the target PC. It is built for a straightforward Windows workflow: open `.md` files, switch between source and rendered view, and export the same rendered output to PDF.

## Features

- Browser-like file tabs with close button on each tab
- Middle mouse button closes a file tab
- Opening another `.md` while the app is already running reuses the same window and opens the file in a new tab
- Clicking a markdown link in `Render` opens that document in a new file tab
- Hovering a link in `Render` shows its target in the bottom status bar
- Two separate tabs inside each file:
  - `Edit` (markdown source)
  - `Render` (HTML preview, default mode when opening a file)
- `Save As` supports:
  - `.md`
  - `.pdf` (generated from the same render view)
- Portable build target via PyInstaller (`onedir`)
- Optional `.md` file association script for Windows (no installer)

## Stack

- Python 3.10+
- PySide6 (Qt GUI + WebEngine preview + PDF)
- Markdown (python-markdown parser)

## Run in dev mode

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Open file directly:

```powershell
python main.py "C:\path\to\file.md"
```

## Quick render (no EXE rebuild)

Render any markdown file to HTML using the same renderer as the app:

```powershell
.\scripts\quick_render.ps1 -InputPath "02_problem_and_context.md" -OutputPath "preview_quick_02_problem_and_context.html" -Open
```

This prints formula diagnostics:

- `Math tags`: number of rendered MathML nodes
- `Fallbacks`: number of formula parse fallbacks (should be `0` for valid formulas)

## Build portable EXE

```powershell
.\scripts\build_portable.ps1
```

Result:

- `dist\md_viewer\md_viewer.exe`

This is a portable app folder, copy it to any PC and run `md_viewer.exe`.

## Associate .md files in Windows

After build, run:

```powershell
.\scripts\register_md_association.ps1 -ExePath "C:\full\path\to\md_viewer.exe"
```

If you keep default build location, `-ExePath` can be omitted.

Remove association:

```powershell
.\scripts\unregister_md_association.ps1
```

## Notes

- The app tries UTF-8 first and falls back to CP1251 for older files.
- PDF export uses the same rendered HTML as preview to keep visual parity.
- Icon source: Tabler Icons (`icon-tabler-markdown`, MIT license).
