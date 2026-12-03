#!/usr/bin/python3
"""Dennis: the CR8OS assistant window.

Open it from the dock, the app launcher, or press Meta+Space anywhere.
Pressing Meta+Space again hides it. Only one window runs at a time.
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import assistant  # noqa: E402  (system prompt, snapshot, name)
import dennis_engine as engine  # noqa: E402
import dennis_voice as voice  # noqa: E402

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon, QKeySequence, QShortcut, QTextDocument  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

APP_ID = "cr8-dennis"
CHAT_DIR = os.path.join(engine.DATA_HOME, "cr8", "dennis", "chats")
LOGO = "/usr/share/pixmaps/cr8os-logo.svg"

BG = "#0E1116"
SIDEBAR = "#11151C"
SURFACE = "#161B24"
RAISED = "#1E2430"
BORDER = "#2A3242"
ACCENT = "#4C8DFF"
TEXT = "#E6E8EC"
MUTED = "#8A94A6"
USER_BUBBLE = "#1B2B47"
CODE_BG = "#0A0D12"
GOOD = "#50D28C"

STARTERS = [
    "Why is my PC slow right now?",
    "How much disk space do I have left?",
    "Install VLC for me",
    "Set up a Python project in a dev container",
]

STYLE = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 10pt; }}
#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
#brand {{ font-size: 15pt; font-weight: 600; background: transparent; }}
#tagline, #hint, #status {{ color: {MUTED}; background: transparent; font-size: 9pt; }}
#chatTitle {{ font-size: 12pt; font-weight: 600; background: transparent; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 8px 10px; border-radius: 8px; color: {TEXT}; }}
QListWidget::item:selected {{ background: {RAISED}; }}
QListWidget::item:hover {{ background: {SURFACE}; }}
QPushButton {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #6A9FFF; }}
QPushButton#danger {{ background: #3A1F26; border-color: #FF6B6B; color: #FFB3B3; font-weight: 600; }}
#composer {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
#composer:focus-within {{ border-color: {ACCENT}; }}
QPlainTextEdit {{ background: transparent; border: none; font-size: 11pt; }}
QToolButton {{ background: transparent; border: none; border-radius: 16px; padding: 6px; font-size: 13pt; color: {MUTED}; }}
QToolButton:hover {{ background: {RAISED}; color: {TEXT}; }}
QToolButton:checked {{ background: {RAISED}; color: {ACCENT}; }}
QToolButton#send {{ background: {ACCENT}; color: white; min-width: 32px; min-height: 32px; }}
QToolButton#send:disabled {{ background: {RAISED}; color: {MUTED}; }}
QToolButton#stop {{ background: {TEXT}; color: {BG}; min-width: 32px; min-height: 32px; }}
QToolButton#mic:checked {{ background: #FF6B6B; color: white; }}
#banner {{ background: #2A2213; border: 1px solid #FFC457; border-radius: 10px; }}
#banner QLabel {{ background: transparent; color: #FFE2A8; }}
#confirm {{ background: {SURFACE}; border: 1px solid {ACCENT}; border-radius: 12px; }}
#confirm QLabel {{ background: transparent; }}
QComboBox, QLineEdit {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px 8px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; selection-background-color: {RAISED}; }}
QTextBrowser {{ background: {BG}; border: none; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {BORDER}; border-radius: 4px; background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

DOC_CSS = f"""
a {{ color: {ACCENT}; text-decoration: none; }}
code {{ font-family: 'JetBrains Mono', monospace; color: #B9D1FF; }}
h1, h2, h3 {{ color: {TEXT}; }}
"""


# ---------------------------------------------------------------- chat storage

class Chat:
    def __init__(self, chat_id=None, title="New chat", messages=None):
        self.id = chat_id or uuid.uuid4().hex[:12]
        self.title = title
        self.messages = messages or []  # {"role": user|assistant|action, "content": str}

    @property
    def path(self):
        return os.path.join(CHAT_DIR, f"{self.id}.json")

    def history(self):
        """Messages the model sees: user and assistant only."""
        return [{"role": m["role"], "content": m["content"]} for m in self.messages if m["role"] in ("user", "assistant") and m["content"]]

    def save(self):
        if not self.messages:
            return
        os.makedirs(CHAT_DIR, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"id": self.id, "title": self.title, "messages": self.messages}, fh)

    def delete(self):
        try:
            os.remove(self.path)
        except OSError:
            pass

    @staticmethod
    def load_all():
        chats = []
        if not os.path.isdir(CHAT_DIR):
            return chats
        files = sorted(
            (os.path.join(CHAT_DIR, f) for f in os.listdir(CHAT_DIR) if f.endswith(".json")),
            key=os.path.getmtime,
            reverse=True,
        )
        for path in files[:200]:
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                chats.append(Chat(data["id"], data.get("title", "Chat"), data.get("messages", [])))
            except (OSError, ValueError, KeyError):
                continue
        return chats


# ---------------------------------------------------------------- rendering

FENCE = re.compile(r"```([^\n`]*)\n?(.*?)(?:```|\Z)", re.S)


def prose_html(text):
    if not text.strip():
        return ""
    doc = QTextDocument()
    doc.setMarkdown(text)
    body = re.search(r"<body[^>]*>(.*)</body>", doc.toHtml(), re.S)
    return body.group(1) if body else html.escape(text)


def markdown_html(text, code_blocks):
    out, pos = [], 0
    for match in FENCE.finditer(text):
        out.append(prose_html(text[pos:match.start()]))
        code = match.group(2).rstrip("\n")
        index = len(code_blocks)
        code_blocks.append(code)
        out.append(
            f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{CODE_BG}" '
            f'style="border:1px solid {BORDER}; margin-top:6px; margin-bottom:6px;"><tr><td>'
            f'<pre style="font-family:\'JetBrains Mono\',monospace; font-size:10pt; color:{TEXT}; white-space:pre-wrap;">'
            f"{html.escape(code)}</pre>"
            f'<p align="right" style="margin:0;"><a href="cr8:copy/{index}">Copy</a>'
            f' &nbsp;&nbsp; <a href="cr8:run/{index}">Run in Konsole</a></p></td></tr></table>'
        )
        pos = match.end()
    out.append(prose_html(text[pos:]))
    return "".join(out)


def transcript_html(chat, name, streaming_text=None, thinking=False):
    blocks = []
    code_blocks = []
    if not chat.messages and streaming_text is None:
        starters = "".join(
            f'<p style="margin:6px 0;"><a href="cr8:prompt/{i}">→ &nbsp;{html.escape(s)}</a></p>'
            for i, s in enumerate(STARTERS)
        )
        blocks.append(
            f'<table width="100%" cellpadding="24"><tr><td align="center">'
            f'<p style="font-size:22pt; font-weight:600; margin-bottom:4px;">Hi, I\'m {html.escape(name)}</p>'
            f'<p style="color:{MUTED}; font-size:11pt; margin-top:0;">Your CR8OS assistant. Ask me about your PC, '
            f"or ask me to install an app.</p><br/>{starters}</td></tr></table>"
        )
        return "".join(blocks), code_blocks
    for msg in chat.messages:
        content = msg["content"]
        if msg["role"] == "user":
            blocks.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px;"><tr>'
                f'<td width="22%"></td><td><table align="right" cellpadding="10" bgcolor="{USER_BUBBLE}">'
                f'<tr><td style="font-size:11pt;">{html.escape(content).replace(chr(10), "<br/>")}</td></tr></table>'
                f"</td></tr></table>"
            )
        elif msg["role"] == "assistant":
            blocks.append(f'<p style="color:{ACCENT}; font-weight:600; margin-top:16px; margin-bottom:2px;">{html.escape(name)}</p>')
            blocks.append(f'<div style="font-size:11pt;">{markdown_html(content, code_blocks)}</div>')
        elif msg["role"] == "action":
            colour = GOOD if content.startswith(("Installed", "Added", "Opened")) else MUTED
            blocks.append(f'<p style="color:{colour}; font-size:9.5pt; margin:4px 0 4px 0;">⚙&nbsp; {html.escape(content)}</p>')
    if streaming_text is not None:
        blocks.append(f'<p style="color:{ACCENT}; font-weight:600; margin-top:16px; margin-bottom:2px;">{html.escape(name)}</p>')
        if streaming_text:
            blocks.append(f'<div style="font-size:11pt;">{markdown_html(streaming_text, code_blocks)}</div>')
        if thinking or not streaming_text:
            blocks.append(f'<p style="color:{MUTED};">● ● ●</p>')
    return "".join(blocks), code_blocks


# ---------------------------------------------------------------- background work

class TurnWorker(QThread):
    text = Signal(str)
    action = Signal(str, bool)
    ask = Signal(str, dict)
    done = Signal(str, bool)  # reply, stopped
    failed = Signal(str)

    def __init__(self, provider, system_fn, history):
        super().__init__()
        self.provider = provider
        self.system_fn = system_fn
        self.history = history
        self.stop = threading.Event()
        self._decided = threading.Event()
        self._decision = False
        self._parts = []

    def confirm(self, name, args):
        self._decided.clear()
        self.ask.emit(name, args)
        while not self._decided.wait(0.2):
            if self.stop.is_set():
                return False
        return self._decision

    def decide(self, ok):
        self._decision = ok
        self._decided.set()

    def _text(self, piece):
        self._parts.append(piece)
        self.text.emit(piece)

    def run(self):
        try:
            system = self.system_fn()
            reply = engine.run_turn(
                self.provider,
                system,
                self.history,
                self._text,
                self.confirm,
                lambda text, progress=False: self.action.emit(text, progress),
                self.stop,
            )
            self.done.emit(reply, False)
        except engine.Stopped:
            self.done.emit("".join(self._parts), True)
        except Exception as exc:  # show any model, network or API error in the chat
            self.failed.emit(str(exc) or exc.__class__.__name__)


class Call(QObject):
    """Run a function in a thread and deliver its result on the UI thread."""

    finished = Signal(object)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self):
        try:
            result = self.fn(*self.args)
        except Exception as exc:  # delivered to the caller to show
            result = exc
        self.finished.emit(result)


# ---------------------------------------------------------------- widgets

class Composer(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class SettingsDialog(QDialog):
    def __init__(self, parent, speak_aloud):
        super().__init__(parent)
        self.setWindowTitle("Dennis settings")
        self.setMinimumWidth(520)
        conf = engine.read_config()
        keys = engine.read_keys()
        form = QFormLayout()
        form.setSpacing(10)

        self.provider = QComboBox()
        for key, label in engine.PROVIDERS.items():
            self.provider.addItem(label, key)
        self.provider.setCurrentIndex(list(engine.PROVIDERS).index(engine.current_provider()))
        form.addRow("Answer with", self.provider)

        self.local_model = QLineEdit(engine.model_for("local"))
        form.addRow("Local model", self.local_model)

        self.anthropic_model = QComboBox()
        self.anthropic_model.addItems(engine.ANTHROPIC_MODELS)
        self.anthropic_model.setEditable(True)
        self.anthropic_model.setCurrentText(conf.get("anthropic_model", engine.ANTHROPIC_MODELS[0]))
        form.addRow("Claude model", self.anthropic_model)
        self.anthropic_key = QLineEdit(keys.get("anthropic", ""))
        self.anthropic_key.setEchoMode(QLineEdit.Password)
        self.anthropic_key.setPlaceholderText("sk-ant-…  (from console.anthropic.com)")
        form.addRow("Anthropic API key", self.anthropic_key)

        self.openai_model = QComboBox()
        self.openai_model.addItems([engine.OPENAI_DEFAULT_MODEL, "gpt-5-mini"])
        self.openai_model.setEditable(True)
        self.openai_model.setCurrentText(conf.get("openai_model", engine.OPENAI_DEFAULT_MODEL))
        form.addRow("OpenAI model", self.openai_model)
        self.openai_key = QLineEdit(keys.get("openai", ""))
        self.openai_key.setEchoMode(QLineEdit.Password)
        self.openai_key.setPlaceholderText("sk-…  (from platform.openai.com)")
        form.addRow("OpenAI API key", self.openai_key)

        note = QLabel(
            "Keys are stored only on this PC, readable by you alone. Cloud answers send your question and a short "
            "system summary to the provider and are billed to your API account. "
            "A Claude Pro or ChatGPT Plus subscription does not include API use."
        )
        note.setWordWrap(True)
        note.setObjectName("hint")
        form.addRow(note)

        cloud_row = QHBoxLayout()
        self.cloud_btn = QPushButton("Install cloud support")
        self.cloud_btn.clicked.connect(lambda: open_terminal("cr8 ai cloud"))
        cloud_row.addWidget(self.cloud_btn)
        self.voice_btn = QPushButton("Set up voice")
        self.voice_btn.clicked.connect(lambda: open_terminal("cr8 ai voice"))
        cloud_row.addWidget(self.voice_btn)
        cloud_row.addStretch(1)
        form.addRow("One-time setup", cloud_row)

        self.speak = QCheckBox("Read answers aloud")
        self.speak.setChecked(speak_aloud)
        form.addRow("Voice", self.speak)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def save(self):
        engine.write_config(
            {
                "provider": self.provider.currentData(),
                "model": self.local_model.text().strip() or engine.DEFAULT_LOCAL_MODEL,
                "anthropic_model": self.anthropic_model.currentText().strip() or engine.ANTHROPIC_MODELS[0],
                "openai_model": self.openai_model.currentText().strip() or engine.OPENAI_DEFAULT_MODEL,
                "speak": "on" if self.speak.isChecked() else "off",
            }
        )
        engine.write_key("anthropic", self.anthropic_key.text())
        engine.write_key("openai", self.openai_key.text())
        self.accept()


def open_terminal(command):
    if shutil.which("konsole"):
        subprocess.Popen(["konsole", "--hold", "-e", "bash", "-c", command], start_new_session=True)
    else:
        QMessageBox.information(None, "Dennis", f"Open a terminal and run:\n\n{command}")


# ---------------------------------------------------------------- main window

class DennisWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.name = assistant.load_name()
        self.setWindowTitle(self.name)
        self.setWindowIcon(QIcon.fromTheme("cr8os-logo", QIcon(LOGO)))
        self.resize(1000, 720)
        self.chats = Chat.load_all()
        self.chat = Chat()
        self.code_blocks = []
        self.worker = None
        self.streaming = None
        self.systems = {}
        self.recorder = voice.Recorder()
        self.player = None
        self.speak_aloud = engine.read_config().get("speak", "off") == "on"
        self.render_timer = QTimer(self, singleShot=True, interval=40, timeout=self.render)
        self.calls = []

        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._sidebar())
        outer.addWidget(self._main(), 1)
        self.setCentralWidget(root)

        QShortcut(QKeySequence("Ctrl+N"), self, self.new_chat)
        QShortcut(QKeySequence("Escape"), self, self.escape)
        QShortcut(QKeySequence("Ctrl+,"), self, self.open_settings)

        self.refresh_list()
        self.refresh_provider()
        self.render()

    # ---- layout
    def _sidebar(self):
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(250)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(QIcon.fromTheme("cr8os-logo", QIcon(LOGO)).pixmap(28, 28))
        logo.setStyleSheet("background: transparent;")
        top.addWidget(logo)
        brand = QLabel(self.name)
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addStretch(1)
        lay.addLayout(top)
        tag = QLabel("CR8OS assistant")
        tag.setObjectName("tagline")
        lay.addWidget(tag)
        new = QPushButton("＋  New chat")
        new.setObjectName("primary")
        new.clicked.connect(self.new_chat)
        lay.addWidget(new)
        self.chat_list = QListWidget()
        self.chat_list.itemClicked.connect(self.open_chat)
        self.chat_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat_list.setTextElideMode(Qt.ElideRight)
        lay.addWidget(self.chat_list, 1)
        delete = QPushButton("Delete chat")
        delete.clicked.connect(self.delete_chat)
        lay.addWidget(delete)
        settings = QPushButton("⚙  Settings")
        settings.clicked.connect(self.open_settings)
        lay.addWidget(settings)
        return side

    def _main(self):
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setContentsMargins(28, 16, 28, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        self.title = QLabel("New chat")
        self.title.setObjectName("chatTitle")
        head.addWidget(self.title)
        head.addStretch(1)
        self.status = QLabel()
        self.status.setObjectName("status")
        head.addWidget(self.status)
        self.provider_box = QComboBox()
        for key, label in engine.PROVIDERS.items():
            self.provider_box.addItem(label, key)
        self.provider_box.currentIndexChanged.connect(self.provider_changed)
        head.addWidget(self.provider_box)
        lay.addLayout(head)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 8, 8, 8)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        bl.addWidget(self.banner_text, 1)
        self.banner_btn = QPushButton("Set up now")
        bl.addWidget(self.banner_btn)
        self.banner.hide()
        self.banner_cmd = None
        self.banner_btn.clicked.connect(lambda: self.banner_cmd and open_terminal(self.banner_cmd))
        lay.addWidget(self.banner)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self.link_clicked)
        self.view.document().setDefaultStyleSheet(DOC_CSS)
        self.view.document().setDocumentMargin(4)
        lay.addWidget(self.view, 1)

        self.confirm = QFrame()
        self.confirm.setObjectName("confirm")
        cl = QHBoxLayout(self.confirm)
        cl.setContentsMargins(14, 10, 10, 10)
        self.confirm_text = QLabel()
        self.confirm_text.setWordWrap(True)
        cl.addWidget(self.confirm_text, 1)
        self.confirm_no = QPushButton("Cancel")
        self.confirm_yes = QPushButton("Install")
        self.confirm_yes.setObjectName("primary")
        cl.addWidget(self.confirm_no)
        cl.addWidget(self.confirm_yes)
        self.confirm_no.clicked.connect(lambda: self.answer_confirm(False))
        self.confirm_yes.clicked.connect(lambda: self.answer_confirm(True))
        self.confirm.hide()
        lay.addWidget(self.confirm)

        composer = QFrame()
        composer.setObjectName("composer")
        row = QHBoxLayout(composer)
        row.setContentsMargins(14, 8, 8, 8)
        row.setSpacing(4)
        self.input = Composer()
        self.input.setPlaceholderText(f"Message {self.name}…")
        self.input.setFixedHeight(48)
        self.input.textChanged.connect(self.input_changed)
        self.input.submitted.connect(self.send)
        row.addWidget(self.input, 1)
        self.mic = QToolButton(text="🎤", checkable=True, toolTip="Talk to Dennis (click to start, click again to send)")
        self.mic.setObjectName("mic")
        self.mic.toggled.connect(self.mic_toggled)
        row.addWidget(self.mic, 0, Qt.AlignBottom)
        self.speaker = QToolButton(text="🔊", checkable=True, toolTip="Read answers aloud")
        self.speaker.setChecked(self.speak_aloud)
        self.speaker.toggled.connect(self.speaker_toggled)
        row.addWidget(self.speaker, 0, Qt.AlignBottom)
        self.send_btn = QToolButton(text="↑", toolTip="Send (Enter)")
        self.send_btn.setObjectName("send")
        self.send_btn.clicked.connect(self.send_or_stop)
        row.addWidget(self.send_btn, 0, Qt.AlignBottom)
        lay.addWidget(composer)

        hint = QLabel("Enter to send · Shift+Enter for a new line · Meta+Space shows or hides Dennis")
        hint.setObjectName("hint")
        hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(hint)
        self.input_changed()
        return main

    # ---- state
    def refresh_list(self):
        self.chat_list.clear()
        for chat in self.chats:
            item = QListWidgetItem(chat.title)
            item.setData(Qt.UserRole, chat.id)
            self.chat_list.addItem(item)
            if chat.id == self.chat.id:
                item.setSelected(True)

    def refresh_provider(self):
        provider = engine.current_provider()
        self.provider_box.blockSignals(True)
        self.provider_box.setCurrentIndex(list(engine.PROVIDERS).index(provider))
        self.provider_box.blockSignals(False)
        model = engine.model_for(provider)
        if provider == "local":
            self.status.setText(f"{model} · runs on this PC, private")
        else:
            self.status.setText(f"☁ {model} · cloud")
        self.calls.append(Call(engine.provider_problem, provider).start())
        self.calls[-1].finished.connect(self.show_problem)

    def show_problem(self, problem):
        if isinstance(problem, Exception):
            problem = str(problem)
        if not problem:
            self.banner.hide()
            return
        cmd = re.search(r"(cr8 ai \w+)", problem)
        self.banner_cmd = cmd.group(1) if cmd else None
        self.banner_btn.setVisible(bool(self.banner_cmd) or "Settings" in problem)
        if "Settings" in problem:
            self.banner_btn.setText("Open Settings")
            self.banner_btn.clicked.disconnect()
            self.banner_btn.clicked.connect(self.open_settings)
        else:
            self.banner_btn.setText("Set up now")
            self.banner_btn.clicked.disconnect()
            self.banner_btn.clicked.connect(lambda: self.banner_cmd and open_terminal(self.banner_cmd))
        self.banner_text.setText(problem)
        self.banner.show()

    def provider_changed(self):
        engine.write_config({"provider": self.provider_box.currentData()})
        self.refresh_provider()

    def input_changed(self):
        lines = max(1, min(6, self.input.document().blockCount()))
        self.input.setFixedHeight(28 + 20 * lines)
        if not self.worker:
            self.send_btn.setEnabled(bool(self.input.toPlainText().strip()))

    def render(self):
        bar = self.view.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 40
        body, self.code_blocks = transcript_html(self.chat, self.name, self.streaming, thinking=bool(self.worker))
        self.view.setHtml(f'<body style="color:{TEXT};">{body}</body>')
        if at_bottom or self.worker:
            bar.setValue(bar.maximum())
        self.title.setText(self.chat.title)

    @staticmethod
    def repolish(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    # ---- chats
    def new_chat(self):
        if self.worker:
            return
        self.chat = Chat()
        self.refresh_list()
        self.render()
        self.input.setFocus()

    def open_chat(self, item):
        if self.worker:
            return
        chat_id = item.data(Qt.UserRole)
        self.chat = next((c for c in self.chats if c.id == chat_id), self.chat)
        self.render()

    def delete_chat(self):
        if self.worker or not self.chat.messages:
            return
        self.chat.delete()
        self.chats = [c for c in self.chats if c.id != self.chat.id]
        self.new_chat()

    # ---- sending
    def system_prompt(self):
        if self.chat.id not in self.systems:
            prompt = assistant.SYSTEM_PROMPT.format(name=self.name)
            self.systems[self.chat.id] = prompt + "\n\nSYSTEM SNAPSHOT:\n" + assistant.snapshot()
        return self.systems[self.chat.id]

    def send_or_stop(self):
        if self.worker:
            self.worker.stop.set()
            self.worker.decide(False)
        else:
            self.send()

    def send(self, text=None):
        text = (text or self.input.toPlainText()).strip()
        if not text or self.worker:
            return
        self.stop_speaking()
        self.input.clear()
        if not self.chat.messages:
            self.chat.title = text[:42] + ("…" if len(text) > 42 else "")
            self.chats.insert(0, self.chat)
            self.refresh_list()
        self.chat.messages.append({"role": "user", "content": text})
        if assistant.is_goodbye(text):
            self.chat.messages.append({"role": "assistant", "content": "You're welcome! Built to Cr8. 👋"})
            self.chat.save()
            self.render()
            return
        self.streaming = ""
        self.worker = TurnWorker(engine.current_provider(), self.system_prompt, self.chat.history())
        self.worker.text.connect(self.on_text)
        self.worker.action.connect(self.on_action)
        self.worker.ask.connect(self.on_ask)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.send_btn.setText("■")
        self.send_btn.setObjectName("stop")
        self.send_btn.setToolTip("Stop")
        self.send_btn.setEnabled(True)
        self.repolish(self.send_btn)
        self.worker.start()
        self.render()

    def on_text(self, piece):
        self.streaming += piece
        if not self.render_timer.isActive():
            self.render_timer.start()

    def on_action(self, text, progress):
        if progress:
            self.status.setText(text[:80])
            return
        if self.streaming.strip():
            self.chat.messages.append({"role": "assistant", "content": self.streaming.strip()})
        self.streaming = ""
        self.chat.messages.append({"role": "action", "content": text})
        self.render()

    def on_ask(self, name, args):
        self.confirm_text.setText(f"<b>{html.escape(self.name)} would like to:</b><br/>{html.escape(engine.actions.describe(name, args))}")
        self.confirm_yes.setText("Install" if name == "install_app" else "Add app" if name == "add_web_app" else "Allow")
        self.confirm.show()
        self.confirm_yes.setFocus()
        self.render()

    def answer_confirm(self, ok):
        self.confirm.hide()
        if self.worker:
            self.worker.decide(ok)

    def finish(self):
        self.worker = None
        self.streaming = None
        self.confirm.hide()
        self.send_btn.setText("↑")
        self.send_btn.setObjectName("send")
        self.send_btn.setToolTip("Send (Enter)")
        self.repolish(self.send_btn)
        self.input_changed()
        self.refresh_provider()
        self.chat.save()
        self.render()
        self.input.setFocus()

    def on_done(self, reply, stopped):
        text = (self.streaming or "").strip()
        if stopped:
            text = (text + "\n\n*(stopped)*").strip()
        if text:
            self.chat.messages.append({"role": "assistant", "content": text})
        self.finish()
        if self.speak_aloud and text and not stopped:
            self.say(text)

    def on_failed(self, error):
        self.chat.messages.append({"role": "assistant", "content": f"Sorry, something went wrong: {error}"})
        self.finish()

    # ---- links
    def link_clicked(self, url):
        target = url.toString()
        kind, _, index = target.partition(":")[2].partition("/")
        if kind == "prompt":
            self.send(STARTERS[int(index)])
        elif kind == "copy":
            QGuiApplication.clipboard().setText(self.code_blocks[int(index)])
            self.status.setText("Copied to clipboard")
        elif kind == "run":
            command = self.code_blocks[int(index)]
            box = QMessageBox(self)
            box.setWindowTitle("Run this command?")
            box.setText("Dennis will open Konsole and run:")
            box.setInformativeText(command)
            box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Ok)
            box.button(QMessageBox.Ok).setText("Run in Konsole")
            if box.exec() == QMessageBox.Ok:
                open_terminal(command)
        elif target.startswith("http"):
            subprocess.Popen(["xdg-open", target], start_new_session=True)

    # ---- voice
    def mic_toggled(self, on):
        if on:
            if not voice.can_listen():
                self.mic.setChecked(False)
                self.show_problem(voice.setup_hint())
                return
            self.stop_speaking()
            self.recorder.start()
            self.input.setPlaceholderText("Listening… click the microphone again when you're done")
            return
        path = self.recorder.stop()
        self.input.setPlaceholderText("Transcribing…")
        if path:
            call = Call(voice.transcribe, path).start()
            call.finished.connect(self.heard)
            self.calls.append(call)

    def heard(self, text):
        self.input.setPlaceholderText(f"Message {self.name}…")
        if isinstance(text, Exception):
            self.show_problem(f"Couldn't understand the recording: {text}")
            return
        if text:
            self.send(text)

    def speaker_toggled(self, on):
        if on and not voice.can_speak():
            self.speaker.setChecked(False)
            self.show_problem(voice.setup_hint())
            return
        self.speak_aloud = on
        engine.write_config({"speak": "on" if on else "off"})
        if not on:
            self.stop_speaking()

    def say(self, text):
        call = Call(voice.speak, text).start()
        call.finished.connect(lambda proc: setattr(self, "player", None if isinstance(proc, Exception) else proc))
        self.calls.append(call)

    def stop_speaking(self):
        if self.player and self.player.poll() is None:
            self.player.terminate()
        self.player = None

    # ---- misc
    def escape(self):
        if self.worker:
            self.send_or_stop()
        else:
            self.hide()

    def open_settings(self):
        dialog = SettingsDialog(self, self.speak_aloud)
        if dialog.exec():
            self.speak_aloud = dialog.speak.isChecked()
            self.speaker.setChecked(self.speak_aloud)
            self.refresh_provider()

    def summon(self):
        if self.isVisible() and self.isActiveWindow():
            self.hide()
            return
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def closeEvent(self, event):
        self.chat.save()
        self.stop_speaking()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Dennis")
    app.setDesktopFileName("cr8-assistant")
    server_name = f"{APP_ID}-{os.getuid()}"
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(300):
        sock.write(b"summon")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.listen(server_name)

    if "Inter" in QFontDatabase.families():
        app.setFont(QFont("Inter", 10))
    app.setStyleSheet(STYLE)
    window = DennisWindow()

    def incoming():
        conn = server.nextPendingConnection()
        conn.readyRead.connect(lambda: (conn.readAll(), window.summon()))

    server.newConnection.connect(incoming)
    window.show()
    window.input.setFocus()
    if os.environ.get("DENNIS_SCREENSHOT"):
        QTimer.singleShot(int(os.environ.get("DENNIS_SCREENSHOT_DELAY", "800")), lambda: (window.grab().save(os.environ["DENNIS_SCREENSHOT"]), app.quit()))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
