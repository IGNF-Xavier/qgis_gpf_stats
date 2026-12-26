"""The help at the right of the window: it follows the tab being looked at."""
from __future__ import annotations

from qgis.PyQt.QtCore import QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QTextBrowser, QToolButton, QVBoxLayout

from ..core.help_texts import TOPICS

DOCUMENTATION = "https://ignf-xavier.github.io/qgis_gpf_stats/"


class HelpPanel(QFrame):
    closeRequested = pyqtSignal()
    glossaryRequested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("help")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(290)
        self.setMaximumWidth(460)
        self.topic = ""

        root = QVBoxLayout(self)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 11pt; font-weight: bold;")
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        self.btn_close = QToolButton()
        self.btn_close.setText("✕")
        self.btn_close.setAutoRaise(True)
        self.btn_close.setToolTip("Replier l'aide")
        self.btn_close.clicked.connect(lambda _checked=False: self.closeRequested.emit())
        head.addWidget(self.btn_close)
        root.addLayout(head)

        self.text = QTextBrowser()
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setOpenLinks(False)
        root.addWidget(self.text, 1)

        foot = QHBoxLayout()
        self.btn_glossary = QPushButton("Glossaire…")
        self.btn_documentation = QPushButton("Documentation")
        self.btn_documentation.setToolTip(DOCUMENTATION)
        self.btn_glossary.clicked.connect(lambda _checked=False: self.glossaryRequested.emit())
        self.btn_documentation.clicked.connect(
            lambda _checked=False: QDesktopServices.openUrl(QUrl(DOCUMENTATION)))
        for button in (self.btn_glossary, self.btn_documentation):
            button.setAutoDefault(False)
            foot.addWidget(button)
        foot.addStretch()
        root.addLayout(foot)

    def show_topic(self, key: str) -> None:
        if key == self.topic:
            return  # keep the reader's place
        self.topic = key
        title, body = TOPICS[key]
        self.title.setText(title)
        self.text.setHtml(body)
