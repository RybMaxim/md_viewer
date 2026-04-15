from __future__ import annotations

import argparse
import html
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from latex2mathml.converter import convert as latex_to_mathml
from markdown import markdown
from PySide6.QtCore import QMarginsF, QObject, QSize, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPageLayout,
    QPageSize,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QStatusBar,
    QStyle,
    QTabBar,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView

APP_NAME = "md_viewer"
APP_VERSION = "1.1.0"
APP_INSTANCE_SERVER_NAME = f"{APP_NAME}_instance_server"
WINDOW_MIN_WIDTH = 1000
WINDOW_MIN_HEIGHT = 700
RENDER_DEBOUNCE_MS = 220
IPC_CONNECT_TIMEOUT_MS = 800
IPC_WRITE_TIMEOUT_MS = 800

MARKDOWN_FILE_FILTER = "Markdown files (*.md *.markdown *.txt);;All files (*.*)"
SAVE_AS_FILTER = "Markdown (*.md);;PDF (*.pdf)"
WINDOW_TITLE_UNSAVED_MARK = "*"
READ_ENCODINGS = ("utf-8", "cp1251")
MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".txt"}

DEFAULT_PREVIEW_NOTE = """# md_viewer

Open a markdown file or start writing here.
"""

PREVIEW_CSS = """
:root {
    --bg: #ffffff;
    --fg: #1f2937;
    --muted: #6b7280;
    --code-bg: #f3f4f6;
    --border: #e5e7eb;
    --quote: #4b5563;
    --link: #0f4c81;
}

html, body {
    margin: 0;
    padding: 0;
    background: var(--bg);
    color: var(--fg);
    font-family: "Segoe UI", "Noto Sans", sans-serif;
    line-height: 1.6;
    font-size: 16px;
}

body {
    padding: 34px;
    box-sizing: border-box;
}

h1, h2, h3, h4, h5, h6 {
    margin-top: 1.35em;
    margin-bottom: 0.5em;
    line-height: 1.25;
}

h1 {
    font-size: 2em;
    border-bottom: 1px solid var(--border);
    padding-bottom: 0.3em;
}

h2 {
    font-size: 1.5em;
    border-bottom: 1px solid var(--border);
    padding-bottom: 0.25em;
}

p {
    margin: 0.8em 0;
}

a {
    color: var(--link);
    text-decoration: none;
}

a:hover {
    text-decoration: underline;
}

ul, ol {
    margin-top: 0.6em;
    margin-bottom: 0.8em;
    padding-left: 1.6em;
}

li {
    margin: 0.25em 0;
}

blockquote {
    margin: 1em 0;
    border-left: 4px solid var(--border);
    color: var(--quote);
    padding: 0.3em 1em;
    background: #fafafa;
}

code {
    font-family: "Cascadia Mono", "Consolas", monospace;
    background: var(--code-bg);
    border-radius: 5px;
    font-size: 0.93em;
    padding: 0.12em 0.35em;
}

pre {
    background: var(--code-bg);
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: auto;
    padding: 12px;
}

pre code {
    padding: 0;
    border-radius: 0;
    background: transparent;
}

table {
    border-collapse: collapse;
    width: 100%;
    margin: 1.2em 0;
}

th, td {
    border: 1px solid var(--border);
    padding: 8px 10px;
    text-align: left;
}

th {
    background: #f9fafb;
}

hr {
    border: none;
    border-top: 1px solid var(--border);
    margin: 1.8em 0;
}

img {
    max-width: 100%;
}

.note {
    margin-top: 3em;
    color: var(--muted);
    font-size: 0.9em;
}

.math-inline {
    display: inline-block;
    vertical-align: middle;
}

.math-block {
    margin: 1em 0;
    overflow: visible;
    max-width: 100%;
}

.math-block math {
    display: block;
    overflow: visible;
}

math {
    font-size: 1.06em;
}

.math-error {
    color: #9b1c1c;
    background: #fff1f2;
    border: 1px solid #fecdd3;
    border-radius: 4px;
    padding: 0.1em 0.35em;
}
"""


@dataclass
class DocumentState:
    current_path: Optional[Path] = None
    is_dirty: bool = False

    def clear(self) -> None:
        self.current_path = None
        self.is_dirty = False

    @property
    def display_name(self) -> str:
        if self.current_path is None:
            return "Untitled.md"
        return self.current_path.name


class DocumentTabBar(QTabBar):
    middleClickCloseRequested = Signal(int)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MiddleButton:
            index = self.tabAt(event.position().toPoint())
            if index != -1:
                self.middleClickCloseRequested.emit(index)
                event.accept()
                return

        super().mouseReleaseEvent(event)


def is_markdown_path(path: Path) -> bool:
    return path.suffix.lower() in MARKDOWN_SUFFIXES


def format_url_for_status(url: QUrl) -> str:
    if not url.isValid():
        return ""

    if url.isLocalFile():
        local_path = url.toLocalFile()
        if local_path:
            display = str(Path(local_path))
            if url.fragment():
                return f"{display}#{url.fragment()}"
            return display

    display = url.toDisplayString()
    return display or ""


class PreviewPage(QWebEnginePage):
    openPathRequested = Signal(object)
    openUrlRequested = Signal(object)
    hoveredLinkChanged = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._source_path: Optional[Path] = None
        self.linkHovered.connect(self._on_link_hovered)

    def set_source_path(self, source_path: Optional[Path]) -> None:
        self._source_path = source_path.resolve() if source_path is not None else None

    def acceptNavigationRequest(self, url: QUrl, navigation_type, is_main_frame: bool) -> bool:  # noqa: N802
        link_clicked = getattr(QWebEnginePage, "NavigationTypeLinkClicked", None)
        if link_clicked is None and hasattr(QWebEnginePage, "NavigationType"):
            link_clicked = QWebEnginePage.NavigationType.NavigationTypeLinkClicked

        if is_main_frame and link_clicked is not None and navigation_type == link_clicked and url.isValid():
            markdown_target = self._resolve_markdown_target(url)
            if markdown_target is not None:
                self.openPathRequested.emit(markdown_target)
                return False

            if self._is_same_document_anchor(url):
                return super().acceptNavigationRequest(url, navigation_type, is_main_frame)

            self.openUrlRequested.emit(url)
            return False

        return super().acceptNavigationRequest(url, navigation_type, is_main_frame)

    def _resolve_markdown_target(self, url: QUrl) -> Optional[Path]:
        if not url.isLocalFile():
            return None

        local_file = url.toLocalFile()
        if not local_file:
            return None

        candidate = Path(local_file).resolve()
        if self._is_same_document_anchor(url, candidate):
            return None

        if is_markdown_path(candidate):
            return candidate

        return None

    def _is_same_document_anchor(self, url: QUrl, resolved_target: Optional[Path] = None) -> bool:
        if self._source_path is None or not url.fragment() or not url.isLocalFile():
            return False

        target = resolved_target
        if target is None:
            local_file = url.toLocalFile()
            if not local_file:
                return False
            target = Path(local_file).resolve()

        return target == self._source_path

    def _on_link_hovered(self, hovered_url: str) -> None:
        if not hovered_url:
            self.hoveredLinkChanged.emit("")
            return

        self.hoveredLinkChanged.emit(format_url_for_status(QUrl(hovered_url)))


class MarkdownRenderer:
    def __init__(self) -> None:
        self._base_extensions: list[str] = [
            "nl2br",
            "sane_lists",
            "tables",
            "fenced_code",
            "codehilite",
        ]
        self._block_math_pattern = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
        self._inline_math_pattern = re.compile(r"(?<!\\)\$(?!\$)(.+?)(?<!\\)\$(?!\$)")

    def _math_placeholder(self, idx: int) -> str:
        return f"@@MDVIEW_MATH_{idx}@@"

    def _render_math(self, latex_source: str, is_block: bool) -> str:
        expr = latex_source.strip()
        if not expr:
            return ""

        def _try_convert(candidate: str) -> Optional[str]:
            try:
                return latex_to_mathml(candidate)
            except Exception:
                return None

        mathml = _try_convert(expr)

        if mathml is None:
            normalized = expr.replace("\r", " ").replace("\n", " ")
            normalized = re.sub(r"\s+", " ", normalized).strip()
            mathml = _try_convert(normalized)

        if mathml is None and "\\\\" in expr:
            unescaped = expr.replace("\\\\", "\\")
            mathml = _try_convert(unescaped)

        if mathml is None:
            safe_expr = html.escape(expr)
            return f'<code class="math-error">{safe_expr}</code>'

        if is_block:
            mathml = mathml.replace('display="inline"', 'display="block"')
            return f'<div class="math-block">{mathml}</div>'
        return f'<span class="math-inline">{mathml}</span>'

    def _extract_math(self, text: str) -> tuple[str, dict[str, str]]:
        placeholders: dict[str, str] = {}
        counter = 0

        def replace_block(match: re.Match[str]) -> str:
            nonlocal counter
            token = self._math_placeholder(counter)
            placeholders[token] = self._render_math(match.group(1), is_block=True)
            counter += 1
            return token

        text = self._block_math_pattern.sub(replace_block, text)

        def replace_inline(match: re.Match[str]) -> str:
            nonlocal counter
            token = self._math_placeholder(counter)
            placeholders[token] = self._render_math(match.group(1), is_block=False)
            counter += 1
            return token

        text = self._inline_math_pattern.sub(replace_inline, text)
        return text, placeholders

    def markdown_to_html(self, text: str) -> str:
        preprocessed, placeholders = self._extract_math(text)
        rendered = markdown(preprocessed, extensions=self._base_extensions, output_format="html5")

        for token, fragment in placeholders.items():
            rendered = rendered.replace(token, fragment)

        rendered = rendered.replace('<p><div class="math-block">', '<div class="math-block">')
        rendered = rendered.replace('</div></p>', '</div>')
        return rendered

    def build_page(self, markdown_text: str, source_name: str) -> str:
        body_html = self.markdown_to_html(markdown_text)
        escaped_title = html.escape(source_name)
        escaped_app_name = html.escape(APP_NAME)
        return f"""<!doctype html>
<html>
<head>
    <meta charset=\"utf-8\" />
    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\" />
    <title>{escaped_title}</title>
    <style>{PREVIEW_CSS}</style>
</head>
<body>
{body_html}
<div class=\"note\">Rendered by {escaped_app_name}</div>
</body>
</html>
"""


class DocumentWidget(QWidget):
    stateChanged = Signal()
    statusMessage = Signal(str, int)
    openPathRequested = Signal(object)
    openUrlRequested = Signal(object)
    hoveredLinkChanged = Signal(str)

    def __init__(self, renderer: MarkdownRenderer, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.renderer = renderer
        self.state = DocumentState()
        self._last_html: str = ""
        self._hovered_link_text = ""
        self._pending_pdf_export: Optional[Path] = None

        self._init_ui()
        self._init_render_timer()
        self._wire_events()
        self.reset_to_default()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.mode_tabs = QTabWidget(self)

        self.editor = QPlainTextEdit(self)
        self.editor.setPlaceholderText("Type markdown here...")
        editor_font = QFont("Cascadia Mono")
        editor_font.setStyleHint(QFont.Monospace)
        editor_font.setPointSize(11)
        self.editor.setFont(editor_font)

        editor_tab = QWidget(self)
        editor_layout = QVBoxLayout(editor_tab)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.addWidget(self.editor)

        self.preview = QWebEngineView(self)
        self.preview_page = PreviewPage(self.preview)
        self.preview.setPage(self.preview_page)
        preview_tab = QWidget(self)
        preview_layout = QVBoxLayout(preview_tab)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(self.preview)

        self.mode_tabs.addTab(editor_tab, "Edit")
        self.mode_tabs.addTab(preview_tab, "Render")
        layout.addWidget(self.mode_tabs)

    def _init_render_timer(self) -> None:
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.setInterval(RENDER_DEBOUNCE_MS)
        self.render_timer.timeout.connect(self._update_preview_now)

    def _wire_events(self) -> None:
        self.editor.textChanged.connect(self._on_editor_text_changed)
        self.mode_tabs.currentChanged.connect(self._on_mode_tab_changed)
        self.preview_page.openPathRequested.connect(self.openPathRequested.emit)
        self.preview_page.openUrlRequested.connect(self.openUrlRequested.emit)
        self.preview_page.hoveredLinkChanged.connect(self._on_hovered_link_changed)

        page = self.preview.page()
        if hasattr(page, "pdfPrintingFinished"):
            page.pdfPrintingFinished.connect(self._on_pdf_printing_finished)

    def reset_to_default(self) -> None:
        self.load_content(DEFAULT_PREVIEW_NOTE, current_path=None, dirty=False)

    @property
    def current_path(self) -> Optional[Path]:
        return self.state.current_path

    @property
    def is_dirty(self) -> bool:
        return self.state.is_dirty

    def tab_title(self) -> str:
        suffix = WINDOW_TITLE_UNSAVED_MARK if self.state.is_dirty else ""
        return f"{self.state.display_name}{suffix}"

    def status_file_text(self) -> str:
        if self.state.current_path is None:
            return "File: Untitled.md"
        return f"File: {self.state.current_path}"

    def status_dirty_text(self) -> str:
        return "Modified" if self.state.is_dirty else "Saved"

    def hovered_link_text(self) -> str:
        return self._hovered_link_text

    def switch_mode(self, index: int) -> None:
        self.mode_tabs.setCurrentIndex(index)

    def refresh_preview(self) -> None:
        self._update_preview_now()

    def is_pristine_empty(self) -> bool:
        return (
            self.state.current_path is None
            and not self.state.is_dirty
            and self.editor.toPlainText() == DEFAULT_PREVIEW_NOTE
        )

    def load_content(self, text: str, current_path: Optional[Path], dirty: bool) -> None:
        self.editor.blockSignals(True)
        self.editor.setPlainText(text)
        self.editor.blockSignals(False)

        self.state.current_path = current_path
        self.state.is_dirty = dirty
        self._hovered_link_text = ""
        self.hoveredLinkChanged.emit("")
        self._update_preview_now()
        self.stateChanged.emit()

    def load_from_path(self, path: Path) -> bool:
        content = self._read_text_from_path(path)
        if content is None:
            return False

        self.load_content(content, current_path=path.resolve(), dirty=False)
        self.switch_mode(1)
        return True

    def _read_text_from_path(self, path: Path) -> Optional[str]:
        last_exc: Optional[Exception] = None
        for encoding in READ_ENCODINGS:
            try:
                return path.read_text(encoding=encoding)
            except UnicodeDecodeError as exc:
                last_exc = exc
            except Exception as exc:
                self._show_error(f"Could not open file:\n{exc}")
                return None

        if last_exc is not None:
            self._show_error(f"Could not decode file:\n{last_exc}")
        return None

    def save_file(self) -> bool:
        if self.state.current_path is None:
            return self.save_file_as()
        return self._save_markdown_to_path(self.state.current_path)

    def _save_markdown_to_path(self, path: Path) -> bool:
        try:
            path.write_text(self.editor.toPlainText(), encoding="utf-8")
        except Exception as exc:
            self._show_error(f"Could not save file:\n{exc}")
            return False

        self.state.current_path = path.resolve()
        self.state.is_dirty = False
        self.stateChanged.emit()
        self.statusMessage.emit(f"Saved: {self.state.current_path}", 3500)
        return True

    def save_file_as(self) -> bool:
        start_dir = str(self.state.current_path.parent) if self.state.current_path else ""
        default_name = self.state.display_name

        selected_file, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Save As",
            str(Path(start_dir) / default_name) if start_dir else default_name,
            SAVE_AS_FILTER,
        )
        if not selected_file:
            return False

        target = Path(selected_file)
        filter_is_pdf = "PDF" in selected_filter

        if filter_is_pdf and target.suffix.lower() != ".pdf":
            target = target.with_suffix(".pdf")

        if not filter_is_pdf and target.suffix == "":
            target = target.with_suffix(".md")

        if target.suffix.lower() == ".pdf":
            return self._export_pdf(target)

        return self._save_markdown_to_path(target)

    def _export_pdf(self, target_pdf: Path) -> bool:
        try:
            target_pdf.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self._show_error(f"Could not access output folder:\n{exc}")
            return False

        self._update_preview_now()
        page = self.preview.page()
        if not hasattr(page, "printToPdf"):
            self._show_error("PDF export is not available in this build.")
            return False

        layout = QPageLayout(
            QPageSize(QPageSize.A4),
            QPageLayout.Portrait,
            QMarginsF(0, 0, 0, 0),
        )

        self._pending_pdf_export = target_pdf
        self.statusMessage.emit("Exporting PDF...", 3500)

        try:
            page.printToPdf(str(target_pdf), layout)
        except TypeError:
            try:
                page.printToPdf(str(target_pdf))
            except Exception as exc:
                self._pending_pdf_export = None
                self._show_error(f"Could not export PDF:\n{exc}")
                return False
        except Exception as exc:
            self._pending_pdf_export = None
            self._show_error(f"Could not export PDF:\n{exc}")
            return False

        return True

    def _on_pdf_printing_finished(self, file_path: str, success: bool) -> None:
        expected = self._pending_pdf_export
        self._pending_pdf_export = None

        if not success:
            self._show_error("PDF export failed.")
            return

        if expected is not None:
            self.statusMessage.emit(f"PDF saved: {expected}", 5000)
        else:
            self.statusMessage.emit(f"PDF saved: {file_path}", 5000)

    def ask_unsaved_confirmation(self) -> bool:
        if not self.state.is_dirty:
            return True

        result = QMessageBox.question(
            self,
            APP_NAME,
            f"Save changes in {self.state.display_name} before closing?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )

        if result == QMessageBox.Cancel:
            return False
        if result == QMessageBox.Discard:
            return True
        return self.save_file()

    def _on_editor_text_changed(self) -> None:
        self.state.is_dirty = True
        self.stateChanged.emit()
        self.render_timer.start()

    def _on_mode_tab_changed(self, new_index: int) -> None:
        if new_index == 1:
            self._update_preview_now()

    def _update_preview_now(self) -> None:
        html_page = self.renderer.build_page(self.editor.toPlainText(), self.state.display_name)
        self._last_html = html_page

        base_url = QUrl()
        if self.state.current_path is not None:
            resolved_path = self.state.current_path.resolve()
            self.preview_page.set_source_path(resolved_path)
            base_url = QUrl.fromLocalFile(str(resolved_path))
        else:
            self.preview_page.set_source_path(None)

        self.preview.setHtml(html_page, base_url)

    def _on_hovered_link_changed(self, hovered_link_text: str) -> None:
        self._hovered_link_text = hovered_link_text
        self.hoveredLinkChanged.emit(hovered_link_text)

    def _show_error(self, message: str) -> None:
        QMessageBox.critical(self, APP_NAME, message)


class SingleInstanceBridge(QObject):
    pathsReceived = Signal(object)

    def __init__(self, server_name: str, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.server_name = server_name
        self.server: Optional[QLocalServer] = None
        self._socket_buffers: dict[int, bytearray] = {}

    def send_to_primary(self, paths: list[Path]) -> bool:
        socket = QLocalSocket(self)
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(IPC_CONNECT_TIMEOUT_MS):
            return False

        payload = json.dumps({"activate": True, "paths": [str(path) for path in paths]}).encode("utf-8")
        socket.write(payload)
        socket.flush()
        socket.waitForBytesWritten(IPC_WRITE_TIMEOUT_MS)
        socket.disconnectFromServer()
        socket.waitForDisconnected(IPC_CONNECT_TIMEOUT_MS)
        return True

    def listen_as_primary(self) -> bool:
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_new_connection)
        QLocalServer.removeServer(self.server_name)
        return self.server.listen(self.server_name)

    def _on_new_connection(self) -> None:
        if self.server is None:
            return

        while self.server.hasPendingConnections():
            socket = self.server.nextPendingConnection()
            if socket is None:
                return

            self._socket_buffers[id(socket)] = bytearray()
            socket.readyRead.connect(lambda s=socket: self._on_socket_ready_read(s))
            socket.disconnected.connect(lambda s=socket: self._on_socket_disconnected(s))

    def _on_socket_ready_read(self, socket: QLocalSocket) -> None:
        self._socket_buffers[id(socket)].extend(bytes(socket.readAll()))

    def _on_socket_disconnected(self, socket: QLocalSocket) -> None:
        buffer = self._socket_buffers.pop(id(socket), bytearray())
        buffer.extend(bytes(socket.readAll()))
        payload = buffer
        socket.deleteLater()

        if not payload:
            self.pathsReceived.emit([])
            return

        try:
            message = json.loads(payload.decode("utf-8"))
        except Exception:
            self.pathsReceived.emit([])
            return

        resolved_paths: list[Path] = []
        for raw_path in message.get("paths", []):
            try:
                candidate = Path(raw_path)
                if candidate.exists() and candidate.is_file():
                    resolved_paths.append(candidate.resolve())
            except Exception:
                continue

        self.pathsReceived.emit(resolved_paths)


class MainWindow(QMainWindow):
    def __init__(self, startup_files: list[Path], instance_bridge: SingleInstanceBridge) -> None:
        super().__init__()
        self.instance_bridge = instance_bridge
        self.renderer = MarkdownRenderer()

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(WINDOW_MIN_WIDTH, WINDOW_MIN_HEIGHT)

        self._init_ui()
        self._wire_events()
        self._set_window_icon()

        self.instance_bridge.pathsReceived.connect(self.handle_external_open_request)

        if startup_files:
            self.open_paths(startup_files, external_request=False)
        else:
            self._create_empty_document(make_current=True)

        self._refresh_window_state()

    def _init_ui(self) -> None:
        self._create_actions()
        self._create_document_tabs()
        self._create_status_bar()
        self._create_menu_bar()

    def _create_actions(self) -> None:
        self.action_open = QAction("Open", self)
        self.action_open.setShortcut(QKeySequence.Open)
        self.action_open.setToolTip("Open markdown file in a new tab")

        self.action_save = QAction("Save", self)
        self.action_save.setShortcut(QKeySequence.Save)
        self.action_save.setToolTip("Save current tab")

        self.action_save_as = QAction("Save As", self)
        self.action_save_as.setShortcut(QKeySequence.SaveAs)
        self.action_save_as.setToolTip("Save current tab as markdown or PDF")

        self.action_close_tab = QAction("Close Tab", self)
        self.action_close_tab.setShortcut(QKeySequence.Close)
        self.action_close_tab.setToolTip("Close current file tab")

        self.action_go_edit = QAction("Go to Edit tab", self)
        self.action_go_edit.setShortcut(QKeySequence("Ctrl+1"))

        self.action_go_render = QAction("Go to Render tab", self)
        self.action_go_render.setShortcut(QKeySequence("Ctrl+2"))

        self.action_refresh_render = QAction("Refresh render", self)
        self.action_refresh_render.setShortcut(QKeySequence("F5"))

        self.action_about = QAction("About", self)

    def _create_document_tabs(self) -> None:
        self.document_tabs = QTabWidget(self)
        self.document_tabs.setDocumentMode(True)
        self.document_tabs.setTabsClosable(False)
        self.document_tabs.setMovable(True)

        tab_bar = DocumentTabBar(self.document_tabs)
        self.document_tabs.setTabBar(tab_bar)
        self.setCentralWidget(self.document_tabs)

    def _create_status_bar(self) -> None:
        status = QStatusBar(self)
        self.setStatusBar(status)

        self.status_link = QLabel("")
        self.status_file = QLabel("No file")
        self.status_dirty = QLabel("Saved")
        self.status_link.setMinimumWidth(320)
        self.status_link.setTextInteractionFlags(Qt.TextSelectableByMouse)
        status.addPermanentWidget(self.status_link, stretch=1)
        status.addPermanentWidget(self.status_file)
        status.addPermanentWidget(self.status_dirty)

    def _create_menu_bar(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("File")
        file_menu.addAction(self.action_open)
        file_menu.addAction(self.action_save)
        file_menu.addAction(self.action_save_as)
        file_menu.addSeparator()
        file_menu.addAction(self.action_close_tab)

        view_menu = menu_bar.addMenu("View")
        view_menu.addAction(self.action_go_edit)
        view_menu.addAction(self.action_go_render)
        view_menu.addSeparator()
        view_menu.addAction(self.action_refresh_render)

        help_menu = menu_bar.addMenu("Help")
        help_menu.addAction(self.action_about)

    def _wire_events(self) -> None:
        self.action_open.triggered.connect(self.open_file_dialog)
        self.action_save.triggered.connect(self.save_file)
        self.action_save_as.triggered.connect(self.save_file_as)
        self.action_close_tab.triggered.connect(self.close_current_tab)
        self.action_go_edit.triggered.connect(lambda: self.switch_active_mode(0))
        self.action_go_render.triggered.connect(lambda: self.switch_active_mode(1))
        self.action_refresh_render.triggered.connect(self.refresh_active_render)
        self.action_about.triggered.connect(self._show_about)

        self.document_tabs.currentChanged.connect(self._on_active_document_changed)
        self.document_tabs.tabBar().middleClickCloseRequested.connect(self.close_tab_at_index)

    def _set_window_icon(self) -> None:
        icon_path = self._resource_path("assets", "icon.svg")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

    def _resource_path(self, *parts: str) -> Path:
        base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        return base_dir.joinpath(*parts)

    def _connect_document_signals(self, document: DocumentWidget) -> None:
        document.stateChanged.connect(lambda doc=document: self._on_document_state_changed(doc))
        document.statusMessage.connect(self._show_info)
        document.openPathRequested.connect(self.open_path)
        document.openUrlRequested.connect(self._open_url_externally)
        document.hoveredLinkChanged.connect(
            lambda text, doc=document: self._on_hovered_link_changed(doc, text)
        )

    def _install_tab_close_button(self, index: int, document: DocumentWidget) -> None:
        close_button = QToolButton(self.document_tabs)
        close_button.setAutoRaise(True)
        close_button.setToolTip("Close tab")
        close_button.setCursor(Qt.ArrowCursor)
        close_button.setFixedSize(18, 18)
        close_button.setIcon(self.style().standardIcon(QStyle.SP_TitleBarCloseButton))
        close_button.setIconSize(QSize(10, 10))
        close_button.clicked.connect(lambda _checked=False, doc=document: self.close_document_widget(doc))
        self.document_tabs.tabBar().setTabButton(index, QTabBar.RightSide, close_button)

    def close_document_widget(self, document: DocumentWidget) -> bool:
        index = self._find_tab_index_by_widget(document)
        if index == -1:
            return False
        return self.close_tab_at_index(index)

    def active_document(self) -> Optional[DocumentWidget]:
        widget = self.document_tabs.currentWidget()
        if isinstance(widget, DocumentWidget):
            return widget
        return None

    def _find_tab_index_by_path(self, path: Path) -> int:
        resolved = path.resolve()
        for index in range(self.document_tabs.count()):
            widget = self.document_tabs.widget(index)
            if isinstance(widget, DocumentWidget) and widget.current_path == resolved:
                return index
        return -1

    def _find_tab_index_by_widget(self, document: DocumentWidget) -> int:
        return self.document_tabs.indexOf(document)

    def _create_empty_document(self, make_current: bool) -> DocumentWidget:
        document = DocumentWidget(self.renderer, self)
        self._connect_document_signals(document)
        index = self.document_tabs.addTab(document, document.tab_title())
        self._install_tab_close_button(index, document)
        self.document_tabs.setTabToolTip(index, "Untitled document")
        if make_current:
            self.document_tabs.setCurrentIndex(index)
        return document

    def open_file_dialog(self) -> None:
        active_document = self.active_document()
        start_dir = ""
        if active_document is not None and active_document.current_path is not None:
            start_dir = str(active_document.current_path.parent)

        selected_files, _ = QFileDialog.getOpenFileNames(
            self,
            "Open markdown file",
            start_dir,
            MARKDOWN_FILE_FILTER,
        )
        if not selected_files:
            return

        self.open_paths([Path(item) for item in selected_files], external_request=False)

    def open_paths(self, paths: list[Path], external_request: bool) -> None:
        for path in paths:
            self.open_path(path)

        if external_request:
            self._bring_to_front()

    def open_path(self, path: Path) -> None:
        resolved = path.resolve()
        existing_index = self._find_tab_index_by_path(resolved)
        if existing_index != -1:
            self.document_tabs.setCurrentIndex(existing_index)
            existing_document = self.document_tabs.widget(existing_index)
            if isinstance(existing_document, DocumentWidget):
                existing_document.switch_mode(1)
            self._show_info(f"Already open: {resolved}")
            return

        document = DocumentWidget(self.renderer, self)
        if not document.load_from_path(resolved):
            document.deleteLater()
            return

        self._connect_document_signals(document)
        index = self.document_tabs.addTab(document, document.tab_title())
        self._install_tab_close_button(index, document)
        self.document_tabs.setTabToolTip(index, str(resolved))
        self.document_tabs.setCurrentIndex(index)
        self._show_info(f"Opened: {resolved}")
        self._refresh_window_state()

    def save_file(self) -> bool:
        active_document = self.active_document()
        if active_document is None:
            return False
        return active_document.save_file()

    def save_file_as(self) -> bool:
        active_document = self.active_document()
        if active_document is None:
            return False
        return active_document.save_file_as()

    def switch_active_mode(self, mode_index: int) -> None:
        active_document = self.active_document()
        if active_document is None:
            return
        active_document.switch_mode(mode_index)

    def refresh_active_render(self) -> None:
        active_document = self.active_document()
        if active_document is None:
            return
        active_document.refresh_preview()

    def close_current_tab(self) -> bool:
        index = self.document_tabs.currentIndex()
        if index == -1:
            return False
        return self.close_tab_at_index(index)

    def close_tab_at_index(self, index: int) -> bool:
        widget = self.document_tabs.widget(index)
        if not isinstance(widget, DocumentWidget):
            return False

        if not widget.ask_unsaved_confirmation():
            return False

        self.document_tabs.removeTab(index)
        widget.deleteLater()

        if self.document_tabs.count() == 0:
            self._create_empty_document(make_current=True)

        self._refresh_window_state()
        return True

    def handle_external_open_request(self, paths: list[Path]) -> None:
        self.open_paths(paths, external_request=True)
        if not paths:
            self._bring_to_front()

    def _bring_to_front(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_document_state_changed(self, document: DocumentWidget) -> None:
        index = self._find_tab_index_by_widget(document)
        if index != -1:
            self.document_tabs.setTabText(index, document.tab_title())
            tooltip = str(document.current_path) if document.current_path is not None else "Untitled document"
            self.document_tabs.setTabToolTip(index, tooltip)

        if document == self.active_document():
            self._refresh_window_state()

    def _on_active_document_changed(self, _index: int) -> None:
        self._refresh_window_state()

    def _refresh_window_state(self) -> None:
        self._update_status_labels()
        self._update_window_title()

    def _update_status_labels(self) -> None:
        active_document = self.active_document()
        if active_document is None:
            self.status_link.setText("")
            self.status_link.setToolTip("")
            self.status_file.setText("No file")
            self.status_dirty.setText("Saved")
            return

        hovered_link = active_document.hovered_link_text()
        self.status_link.setText(hovered_link)
        self.status_link.setToolTip(hovered_link)
        self.status_file.setText(active_document.status_file_text())
        self.status_dirty.setText(active_document.status_dirty_text())

    def _on_hovered_link_changed(self, document: DocumentWidget, hovered_link: str) -> None:
        if document != self.active_document():
            return

        self.status_link.setText(hovered_link)
        self.status_link.setToolTip(hovered_link)

    def _open_url_externally(self, url: QUrl) -> None:
        if not QDesktopServices.openUrl(url):
            QMessageBox.warning(self, APP_NAME, f"Could not open link:\n{url.toDisplayString()}")

    def _update_window_title(self) -> None:
        active_document = self.active_document()
        if active_document is None:
            self.setWindowTitle(APP_NAME)
            return

        self.setWindowTitle(f"{active_document.tab_title()} - {APP_NAME}")

    def _show_info(self, message: str, timeout_ms: int = 3500) -> None:
        self.statusBar().showMessage(message, timeout_ms)

    def _show_about(self) -> None:
        QMessageBox.information(
            self,
            f"About {APP_NAME}",
            (
                f"{APP_NAME} {APP_VERSION}\n\n"
                "Compact markdown editor/viewer with:\n"
                "- Browser-like file tabs\n"
                "- Per-file Edit / Render switcher\n"
                "- Open, Save, Save As via menu and shortcuts\n"
                "- Save As to PDF from render output\n"
                "- Open new files into the running app instance"
            ),
        )

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        for index in range(self.document_tabs.count()):
            widget = self.document_tabs.widget(index)
            if isinstance(widget, DocumentWidget):
                self.document_tabs.setCurrentIndex(index)
                if not widget.ask_unsaved_confirmation():
                    event.ignore()
                    return

        event.accept()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME)
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional markdown files to open on startup",
    )
    return parser.parse_args(argv)


def make_app() -> QApplication:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    icon_path = Path(__file__).resolve().parent / "assets" / "icon.svg"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    return app


def resolve_startup_files(file_args: list[str]) -> list[Path]:
    startup_files: list[Path] = []
    for item in file_args:
        candidate = Path(item)
        if candidate.exists() and candidate.is_file():
            startup_files.append(candidate.resolve())
    return startup_files


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    startup_files = resolve_startup_files(args.files)

    app = make_app()

    instance_bridge = SingleInstanceBridge(APP_INSTANCE_SERVER_NAME, app)
    if instance_bridge.send_to_primary(startup_files):
        return 0

    instance_bridge.listen_as_primary()

    win = MainWindow(startup_files=startup_files, instance_bridge=instance_bridge)
    win.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
