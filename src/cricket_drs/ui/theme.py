"""Modern dark broadcast-room theme stylesheet for Box Cricket Mini-DRS."""

DARK_QSS = """
QMainWindow, QDialog, QWidget#root {
    background-color: #0e1116;
    color: #e6edf3;
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 12px;
}

QFrame#topBar {
    background-color: #151a22;
    border-bottom: 1px solid #262e3b;
}

QFrame#bottomBar {
    background-color: #151a22;
    border-top: 1px solid #262e3b;
}

QScrollArea#sideScroll {
    background-color: #12161d;
    border-left: 1px solid #262e3b;
}

QWidget#sideContainer {
    background-color: #12161d;
}

QGroupBox {
    background-color: #181e27;
    border: 1px solid #273140;
    border-radius: 8px;
    margin-top: 14px;
    padding: 10px 10px 10px 10px;
    font-weight: 600;
    color: #9fb0c7;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    color: #cbd5e1;
    font-size: 11px;
    letter-spacing: 0.4px;
}

QLabel {
    color: #d7e0ea;
    background: transparent;
}

QLabel#appTitle {
    color: #f8fafc;
    font-size: 14px;
    font-weight: 700;
    letter-spacing: 0.3px;
}

QLabel#muted {
    color: #8b9bb0;
    font-size: 11px;
}

QLabel#pillLive {
    background-color: #123322;
    color: #4ade80;
    border: 1px solid #1f6b43;
    border-radius: 10px;
    padding: 3px 10px;
    font-weight: 700;
    font-size: 11px;
}

QLabel#pillReview {
    background-color: #2b2410;
    color: #facc15;
    border: 1px solid #8c6d14;
    border-radius: 10px;
    padding: 3px 10px;
    font-weight: 700;
    font-size: 11px;
}

QLabel#pillRec {
    background-color: #4c1118;
    color: #fda4af;
    border: 1px solid #ef4444;
    border-radius: 10px;
    padding: 3px 10px;
    font-weight: 800;
    font-size: 11px;
}

QLabel#pillWarn {
    background-color: #3a1a1d;
    color: #fb7185;
    border: 1px solid #8f2a35;
    border-radius: 10px;
    padding: 3px 10px;
    font-weight: 700;
    font-size: 11px;
}

QLabel#pillInfo {
    background-color: #1c2430;
    color: #cbd5e1;
    border: 1px solid #2e3b4e;
    border-radius: 10px;
    padding: 3px 9px;
    font-size: 11px;
    font-family: "Consolas", "Cascadia Mono", monospace;
}

QPushButton {
    background-color: #232c3a;
    color: #e6edf3;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 8px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #2d3849;
    border-color: #475569;
}

QPushButton:pressed {
    background-color: #1b222e;
}

QPushButton:checked {
    background-color: #1e3a5f;
    border-color: #3b82f6;
    color: #93c5fd;
}

QPushButton:disabled {
    background-color: #1a2029;
    color: #5b6778;
    border-color: #242d3a;
}

QPushButton#btnRecord {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #4ade80;
    border-radius: 7px;
    padding: 8px 20px;
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 0.4px;
}

QPushButton#btnRecord:hover {
    background-color: #22c55e;
}

QPushButton#btnRecordStop {
    background-color: #dc2626;
    color: #ffffff;
    border: 1px solid #fca5a5;
    border-radius: 7px;
    padding: 8px 20px;
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 0.4px;
}

QPushButton#btnRecordStop:hover {
    background-color: #ef4444;
}

QPushButton#btnFreeze {
    background-color: #d97706;
    color: #0b0e12;
    border: 1px solid #f59e0b;
    border-radius: 7px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#btnFreeze:hover {
    background-color: #f59e0b;
}

QPushButton#btnLegal {
    background-color: #15803d;
    color: #ffffff;
    border: 1px solid #22c55e;
    border-radius: 7px;
    padding: 10px 8px;
    font-size: 13px;
    font-weight: 800;
}

QPushButton#btnLegal:hover {
    background-color: #16a34a;
}

QPushButton#btnNoBall {
    background-color: #b91c1c;
    color: #ffffff;
    border: 1px solid #ef4444;
    border-radius: 7px;
    padding: 10px 8px;
    font-size: 13px;
    font-weight: 800;
}

QPushButton#btnNoBall:hover {
    background-color: #dc2626;
}

QPushButton#btnPrimary {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #3b82f6;
}

QPushButton#btnPrimary:hover {
    background-color: #3b82f6;
}

QPushButton#speedBtn {
    padding: 4px 8px;
    font-size: 11px;
    min-width: 38px;
}

QPushButton#speedBtn:checked {
    background-color: #b45309;
    border-color: #f59e0b;
    color: #fef3c7;
}

QPushButton#viewTab {
    padding: 4px 9px;
    font-size: 11px;
    font-weight: 700;
    background-color: #1c2430;
    border: 1px solid #2e3b4e;
    border-radius: 5px;
}

QPushButton#viewTab:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #0f131a;
    color: #e6edf3;
    border: 1px solid #2e3b4e;
    border-radius: 5px;
    padding: 4px 7px;
    selection-background-color: #2563eb;
}

QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: #475569;
}

QComboBox::drop-down {
    border: none;
    width: 18px;
}

QComboBox QAbstractItemView {
    background-color: #181e27;
    color: #e6edf3;
    border: 1px solid #334155;
    selection-background-color: #2563eb;
}

QCheckBox {
    color: #cbd5e1;
    spacing: 6px;
}

QSlider::groove:horizontal {
    height: 4px;
    background: #2b3545;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #60a5fa;
    border: 1px solid #93c5fd;
    width: 12px;
    margin: -5px 0;
    border-radius: 6px;
}

QTabWidget::pane {
    border: 1px solid #273140;
    border-radius: 6px;
    background-color: #141921;
    top: -1px;
}

QTabBar::tab {
    background-color: #1c2430;
    color: #9fb0c7;
    padding: 7px 14px;
    border: 1px solid #273140;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}

QTabBar::tab:selected {
    background-color: #141921;
    color: #f8fafc;
    font-weight: 600;
}

QStatusBar {
    background-color: #0b0e13;
    color: #8b9bb0;
    border-top: 1px solid #1e2632;
    font-size: 11px;
}

QScrollBar:vertical {
    background: #12161d;
    width: 8px;
    margin: 0;
}

QScrollBar::handle:vertical {
    background: #2d3849;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
"""
