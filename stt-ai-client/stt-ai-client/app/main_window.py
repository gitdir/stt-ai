from datetime import datetime
import json
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QRectF, QSize
from PySide6.QtGui import QColor, QPainter, QPainterPath, QFont
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QCheckBox,
    QApplication,
    QProgressDialog,
)

from app.api_client import ApiClient
from app.workers import AnalysisWorker


SERVER_URL = "http://192.168.22.228:8000"



class ChatBubble(QWidget):
    """텍스트 길이에 맞는 메신저형 말풍선."""

    def __init__(self, text, role, parent=None):
        super().__init__(parent)
        self.role = role

        self.bubble_color = QColor(
            "#e8f1ff" if role == "agent" else "#ffffff"
        )
        self.border_color = QColor(
            "#c7daf8" if role == "agent" else "#d9dde3"
        )

        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.label.setStyleSheet(
            "QLabel {"
            "background: transparent;"
            "font-size: 13px;"
            "color: #222222;"
            "}"
        )

        self.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Minimum,
        )

    def resizeEvent(self, event):
        tail_width = 7
        padding_x = 11
        padding_y = 7

        if self.role == "agent":
            left = padding_x
            right = tail_width + padding_x
        else:
            left = tail_width + padding_x
            right = padding_x

        label_width = max(
            20,
            self.width() - left - right,
        )

        self.label.setFixedWidth(label_width)

        label_height = self.label.heightForWidth(
            label_width
        )

        if label_height < 0:
            label_height = self.label.sizeHint().height()

        self.label.setGeometry(
            left,
            padding_y,
            label_width,
            label_height,
        )

        self.setMinimumHeight(
            label_height + (padding_y * 2)
        )

        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        tail_width = 7

        rect = QRectF(
            0 if self.role == "agent" else tail_width,
            1,
            self.width() - tail_width - 1,
            self.height() - 2,
        )

        path = QPainterPath()
        path.addRoundedRect(
            rect,
            10,
            10,
        )

        # 참고 이미지처럼 모서리에 짧게 붙는 뾰족한 꼬리
        tail = QPainterPath()

        if self.role == "agent":
            tail.moveTo(rect.right() - 3, 8)
            tail.lineTo(self.width() - 1, 13)
            tail.lineTo(rect.right() - 4, 17)
        else:
            tail.moveTo(rect.left() + 3, 8)
            tail.lineTo(1, 13)
            tail.lineTo(rect.left() + 4, 17)

        tail.closeSubpath()
        path.addPath(tail)

        painter.setPen(self.border_color)
        painter.setBrush(self.bubble_color)
        painter.drawPath(path)


class ChatMessage(QWidget):
    """상담원 오른쪽 / 고객 왼쪽, 시간은 말풍선 옆 아래에 표시."""

    def __init__(
        self,
        speaker_text,
        message,
        role,
        parent=None,
    ):
        super().__init__(parent)

        # "상담원 · 00:03" 형태에서 이름/시간 분리
        parts = speaker_text.rsplit(" · ", 1)
        speaker_name = parts[0]
        time_text = parts[1] if len(parts) == 2 else ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 8)
        outer.setSpacing(3)

        speaker_label = QLabel(speaker_name)
        speaker_label.setStyleSheet(
            "QLabel {"
            "color:#666666;"
            "font-size:11px;"
            "}"
        )

        bubble = ChatBubble(
            message,
            role,
        )

        # 텍스트가 짧으면 짧게, 길면 최대 360px까지
        font_metrics = bubble.label.fontMetrics()
        natural_width = (
            font_metrics.horizontalAdvance(message)
            + 38
        )

        bubble_width = max(
            58,
            min(360, natural_width),
        )

        bubble.setFixedWidth(bubble_width)

        time_label = QLabel(time_text)
        time_label.setStyleSheet(
            "QLabel {"
            "color:#999999;"
            "font-size:10px;"
            "}"
        )
        time_label.setAlignment(
            Qt.AlignmentFlag.AlignBottom
        )

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        if role == "agent":
            # 상담원은 현재 사용자인 것처럼 오른쪽에 표시
            speaker_label.setAlignment(
                Qt.AlignmentFlag.AlignRight
            )

            row.addStretch(1)
            row.addWidget(
                time_label,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addWidget(
                bubble,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )

        else:
            # 고객은 상대방이므로 왼쪽에 표시
            speaker_label.setAlignment(
                Qt.AlignmentFlag.AlignLeft
            )

            row.addWidget(
                bubble,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addWidget(
                time_label,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addStretch(1)

        outer.addWidget(speaker_label)
        outer.addLayout(row)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.api_client = ApiClient(SERVER_URL)

        # 선택된 실제 로컬 파일 경로
        self.selected_files = []

        # customer_key -> table row
        self.customer_rows = {}

        self.analysis_worker = None

        self.setWindowTitle("STT AI 상담분석")
        self.resize(1400, 850)

        self.create_ui()

        # 서버 처리 상태를 2초마다 확인
        self._stage_tracking = {}
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(
            self.refresh_status
        )

        # 프로그램 재실행 시 이 PC(client_key)의 서버 작업 목록을 복원한다.
        QTimer.singleShot(
            0,
            self.restore_server_files,
        )

    def create_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(
            central_widget
        )
        main_layout.setContentsMargins(
            20,
            20,
            20,
            20,
        )
        main_layout.setSpacing(12)

        # --------------------------------------------------
        # 제목
        # --------------------------------------------------
        title = QLabel("STT AI 상담분석")
        title.setStyleSheet(
            "font-size: 24px;"
            "font-weight: bold;"
        )

        description = QLabel(
            "상담 음성파일을 업로드하여 "
            "STT 및 AI 분석을 진행합니다."
        )

        main_layout.addWidget(title)
        main_layout.addWidget(description)

        # --------------------------------------------------
        # 상단 버튼
        # --------------------------------------------------
        button_layout = QHBoxLayout()

        self.select_button = QPushButton(
            "음성파일 선택"
        )
        self.select_button.setMinimumHeight(36)
        self.select_button.clicked.connect(
            self.select_files
        )

        self.delete_button = QPushButton(
            "선택 삭제"
        )
        self.delete_button.setMinimumHeight(36)
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(
            self.delete_selected_files
        )

        self.analysis_button = QPushButton(
            "분석 시작"
        )
        self.analysis_button.setMinimumHeight(36)
        self.analysis_button.setEnabled(False)
        self.analysis_button.clicked.connect(
            self.start_analysis
        )

        button_layout.addWidget(
            self.select_button
        )

        button_layout.addWidget(
            self.delete_button
        )

        button_layout.addWidget(
            self.analysis_button
        )

        button_layout.addStretch()

        self.file_count_label = QLabel(
            "선택된 파일: 0개"
        )

        button_layout.addWidget(
            self.file_count_label
        )

        main_layout.addLayout(
            button_layout
        )

        # --------------------------------------------------
        # 파일 목록
        # --------------------------------------------------
        self.table = QTableWidget()
        self.table.setColumnCount(7)

        self.table.setHorizontalHeaderLabels([
            "",
            "파일명",
            "업로드",
            "STT",
            "AI 분석",
            "상태",
            "재분석",
        ])

        self.select_all_checkbox = QCheckBox()
        self.select_all_checkbox.setToolTip("전체 선택 / 전체 해제")
        self.select_all_checkbox.setFixedSize(24, 24)
        self.select_all_checkbox.stateChanged.connect(
            self.toggle_all_checkboxes
        )

        self.table.horizontalHeader().setMinimumHeight(32)

        # 행 단위 선택
        self.table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )

        # Ctrl + 클릭 복수 선택
        self.table.setSelectionMode(
            QTableWidget.SelectionMode.ExtendedSelection
        )

        self.table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        header = self.table.horizontalHeader()

        header.setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Fixed,
        )
        self.table.setColumnWidth(0, 42)

        header.setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.Stretch,
        )

        for column in range(2, 7):
            header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents,
            )

        self.table.itemSelectionChanged.connect(
            self.on_row_selected
        )

        # 첫 번째 헤더의 "선택" 자리에 전체 선택 체크박스를 배치
        self.select_all_checkbox.setParent(
            self.table.horizontalHeader()
        )
        self.select_all_checkbox.show()
        QTimer.singleShot(
            0,
            self.position_select_all_checkbox
        )
        self.table.horizontalHeader().sectionResized.connect(
            lambda *args: self.position_select_all_checkbox()
        )

        # 파일 목록은 기본적으로 약 5줄 높이로 시작한다.
        # 아래 경계선을 드래그하면 파일 목록과 분석 결과 높이가 서로 조절된다.
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setMinimumHeight(90)
        self.table.setMaximumHeight(16777215)

        # --------------------------------------------------
        # 결과 영역
        # --------------------------------------------------
        result_widget = QWidget()

        result_layout = QVBoxLayout(
            result_widget
        )

        result_layout.setContentsMargins(
            0,
            0,
            0,
            0,
        )

        result_title = QLabel(
            "분석 결과"
        )

        result_title.setStyleSheet(
            "font-size: 17px;"
            "font-weight: bold;"
        )

        self.result_customer_label = QLabel(
            "완료된 파일을 선택하면 "
            "분석 결과가 표시됩니다."
        )

        # 분석 결과 제목 영역은 고정 높이
        result_title.setFixedHeight(24)
        self.result_customer_label.setFixedHeight(22)

        self.transcript_text = QTextEdit()
        self.transcript_text.setReadOnly(True)
        self.transcript_text.setPlaceholderText(
            "STT 원문"
        )

        self.analysis_text = QTextEdit()
        self.analysis_text.setReadOnly(True)
        self.analysis_text.setPlaceholderText(
            "AI 분석"
        )

        # 상담 품질평가: 가로 스크롤 가능한 점수표
        self.evaluation_table = QTableWidget()
        self.evaluation_table.setRowCount(4)
        self.evaluation_table.setColumnCount(25)
        self.evaluation_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.evaluation_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.evaluation_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.evaluation_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.evaluation_table.setWordWrap(True)
        self.evaluation_table.verticalHeader().setVisible(False)
        self.evaluation_table.horizontalHeader().setVisible(False)
        self.evaluation_table.setStyleSheet(
            "QTableWidget { background:white; gridline-color:#b7c0d2; font-size:12px; }"
        )
        self.evaluation_table.setMinimumHeight(130)
        self._setup_evaluation_headers()

        # 기존 결과 영역 오른쪽에 추가되는 상담 대화 패널
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setStyleSheet(
            "QScrollArea { background:#f7f8fa; border:1px solid #d9dde3; border-radius:6px; }"
        )

        self.chat_container = QWidget()
        self.chat_container.setStyleSheet("background:#f7f8fa;")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(12, 12, 12, 12)
        self.chat_layout.setSpacing(2)

        self.chat_title = QLabel("상담 대화")
        self.chat_title.setStyleSheet(
            "font-size:17px; font-weight:700; color:#222222; padding-bottom:8px;"
        )
        self.chat_layout.addWidget(self.chat_title)
        self.chat_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_container)

        # STT 원문 / AI 분석은 기존처럼 좌우 배치
        result_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        result_splitter.addWidget(
            self.transcript_text
        )

        result_splitter.addWidget(
            self.analysis_text
        )

        result_splitter.setSizes([
            400,
            400,
        ])

        result_layout.addWidget(
            result_title
        )

        result_layout.addWidget(
            self.result_customer_label
        )

        result_layout.addWidget(result_splitter, 1)

        # 파일 목록 / 분석 결과 영역은 세로 splitter로 구성한다.
        # 파일 목록 아래 경계선을 드래그하면:
        # - 파일 영역이 작아질수록 STT 원문 + AI 분석 영역이 커지고
        # - 파일 영역이 커질수록 분석 결과 영역이 작아진다.
        main_splitter = QSplitter(
            Qt.Orientation.Vertical
        )
        main_splitter.setChildrenCollapsible(False)
        main_splitter.setHandleWidth(6)

        main_splitter.addWidget(
            self.table
        )
        main_splitter.addWidget(
            result_widget
        )

        # 최초 화면에서는 파일 목록이 약 5줄 보이도록 시작한다.
        main_splitter.setSizes([
            185,
            500,
        ])

        # --------------------------------------------------
        # 좌측: 파일 목록 + 기존 분석 결과
        # 우측: 세로로 길게 사용하는 상담 대화
        # --------------------------------------------------
        content_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        content_splitter.addWidget(
            main_splitter
        )

        content_splitter.addWidget(
            self.chat_scroll
        )

        # 파일 선택/결과 영역의 가로폭을 줄이고
        # 오른쪽 채팅 영역을 넉넉하게 확보
        content_splitter.setSizes([
            720,
            480,
        ])

        content_splitter.setStretchFactor(
            0,
            3,
        )
        content_splitter.setStretchFactor(
            1,
            2,
        )

        # 상담 품질평가는 채팅 패널까지 포함한 전체 가로폭을 사용한다.
        evaluation_panel = QWidget()
        evaluation_panel_layout = QVBoxLayout(evaluation_panel)
        evaluation_panel_layout.setContentsMargins(0, 0, 0, 0)
        evaluation_panel_layout.setSpacing(4)
        evaluation_title = QLabel("상담 품질평가")
        evaluation_title.setStyleSheet("font-size:17px; font-weight:bold;")
        evaluation_header = QHBoxLayout()
        evaluation_header.addWidget(evaluation_title)
        evaluation_header.addStretch(1)
        self.export_evaluation_button = QPushButton("엑셀 저장")
        self.export_evaluation_button.setToolTip("분석 완료된 모든 파일의 상담 품질평가를 엑셀로 저장")
        self.export_evaluation_button.clicked.connect(self.export_completed_evaluations)
        evaluation_header.addWidget(self.export_evaluation_button)
        evaluation_panel_layout.addLayout(evaluation_header)
        evaluation_panel_layout.addWidget(self.evaluation_table, 1)

        self.bottom_splitter = QSplitter(Qt.Orientation.Vertical)
        self.bottom_splitter.setChildrenCollapsible(False)
        self.bottom_splitter.setHandleWidth(8)
        self.bottom_splitter.addWidget(content_splitter)
        self.bottom_splitter.addWidget(evaluation_panel)
        self.bottom_splitter.setStretchFactor(0, 3)
        self.bottom_splitter.setStretchFactor(1, 1)
        self.bottom_splitter.setSizes([480, 190])
        main_layout.addWidget(self.bottom_splitter, 1)

        # --------------------------------------------------
        # 전체 진행률
        # --------------------------------------------------
        progress_layout = QHBoxLayout()

        progress_layout.addWidget(
            QLabel("전체 진행률")
        )

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(
            0,
            100,
        )
        self.progress_bar.setValue(0)

        progress_layout.addWidget(
            self.progress_bar,
            1,
        )

        main_layout.addLayout(
            progress_layout
        )

        # 하단 상태 메시지
        self.status_label = QLabel(
            "대기 중"
        )

        main_layout.addWidget(
            self.status_label
        )

    # ======================================================
    # 프로그램 시작 시 서버 작업 목록 복원
    # ======================================================
    def restore_server_files(self):
        try:
            result = self.api_client.get_all_status()
        except Exception as error:
            self.status_label.setText(
                f"서버 상태 조회 실패: {error}"
            )
            return

        items = result.get("items", [])

        if not isinstance(items, list) or not items:
            return

        # 서버에 남아 있는 이 PC의 작업만 화면에 복원한다.
        self.selected_files = []
        self.customer_rows = {}

        self.table.clearContents()
        self.table.setRowCount(len(items))

        has_processing = False

        for row, status in enumerate(items):
            customer_key = str(
                status.get("customer_key", "")
            ).strip()

            filename = str(
                status.get("filename", "")
            ).strip()

            if not filename:
                filename = (
                    f"{customer_key}.mp3"
                    if customer_key
                    else "알 수 없는 파일"
                )

            if not customer_key:
                customer_key = Path(filename).stem

            # 복원된 항목은 로컬 파일 경로가 없으므로 파일명을 보관한다.
            # 서버 작업의 customer_key 매핑은 별도로 유지한다.
            self.selected_files.append(filename)
            self.customer_rows[customer_key] = row

            checkbox = QCheckBox()
            checkbox.setProperty(
                "customer_key",
                customer_key,
            )
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(
                self.on_row_checkbox_changed
            )

            checkbox_container = QWidget()
            checkbox_layout = QHBoxLayout(
                checkbox_container
            )
            checkbox_layout.setContentsMargins(
                0, 0, 0, 0
            )
            checkbox_layout.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            checkbox_layout.addWidget(checkbox)

            self.table.setCellWidget(
                row,
                0,
                checkbox_container,
            )

            values = [
                filename,
                "완료",
                "대기",
                "대기",
                "처리 대기",
            ]

            for offset, value in enumerate(values):
                column = offset + 1
                item = QTableWidgetItem(value)

                if column > 1:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )

                self.table.setItem(
                    row,
                    column,
                    item,
                )

            self.set_retry_button(
                row,
                customer_key,
                False,
            )

            status_code = str(
                status.get("status", "")
            ).strip()

            self.apply_status(
                row,
                status_code,
                status,
            )

            if status_code not in (
                "COMPLETED",
                "FAILED",
            ):
                has_processing = True

        file_count = len(items)

        self.file_count_label.setText(
            f"선택된 파일: {file_count}개"
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(
            file_count > 0
        )
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()
        self.update_progress()

        # WAITING/처리 중인 작업이 있으면 계속 서버 상태를 조회한다.
        if has_processing:
            self.status_timer.start()
            self.analysis_button.setEnabled(False)
            self.status_label.setText(
                "서버에서 진행 중인 작업을 복원했습니다."
            )
        else:
            self.analysis_button.setEnabled(False)
            self.status_label.setText(
                f"이 PC의 기존 작업 {file_count}개를 복원했습니다."
            )

    # ======================================================
    # 음성파일 선택
    # ======================================================
    def select_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "상담 음성파일 선택",
            "",
            (
                "Audio Files "
                "(*.mp3 *.wav *.m4a *.flac *.ogg *.aac)"
            ),
        )

        if not files:
            return

        # 현재 선택 목록을 새 선택 목록으로 교체
        self.selected_files = files

        self.customer_rows = {}

        self.table.clearContents()
        self.table.setRowCount(
            len(files)
        )

        for row, file_path in enumerate(files):
            path = Path(file_path)

            customer_key = path.stem

            self.customer_rows[
                customer_key
            ] = row

            checkbox = QCheckBox()
            checkbox.setProperty("customer_key", customer_key)
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(
                self.on_row_checkbox_changed
            )

            checkbox_container = QWidget()
            checkbox_layout = QHBoxLayout(
                checkbox_container
            )
            checkbox_layout.setContentsMargins(
                0, 0, 0, 0
            )
            checkbox_layout.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            checkbox_layout.addWidget(checkbox)

            self.table.setCellWidget(
                row, 0, checkbox_container
            )

            values = [
                path.name,
                "대기",
                "대기",
                "대기",
                "업로드 대기",
            ]

            for offset, value in enumerate(values):
                column = offset + 1
                item = QTableWidgetItem(value)

                if column > 1:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )

                self.table.setItem(
                    row,
                    column,
                    item,
                )

            self.set_retry_button(
                row,
                customer_key,
                False,
            )

        self.file_count_label.setText(
            f"선택된 파일: {len(files)}개"
        )

        self.progress_bar.setValue(0)

        self.analysis_button.setEnabled(
            True
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(True)
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()

        self.clear_result()

        self.status_label.setText(
            "분석할 파일을 확인한 후 "
            "'분석 시작'을 눌러주세요."
        )

    # ======================================================
    # 선택 파일 삭제
    # ======================================================
    def position_select_all_checkbox(self):
        header = self.table.horizontalHeader()
        section_x = header.sectionViewportPosition(0)
        section_width = header.sectionSize(0)

        widget_width = self.select_all_checkbox.width()
        widget_height = self.select_all_checkbox.height()

        x = section_x + (
            section_width - widget_width
        ) // 2
        y = (
            header.height() - widget_height
        ) // 2

        self.select_all_checkbox.move(x, y)

    def toggle_all_checkboxes(self, state):
        checked = (
            state == Qt.CheckState.Checked.value
        )

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if checkbox is None:
                continue

            checkbox.blockSignals(True)
            checkbox.setChecked(checked)
            checkbox.blockSignals(False)

        self.update_delete_button_state()

    def on_row_checkbox_changed(self):
        checkboxes = []

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if checkbox is not None:
                checkboxes.append(checkbox)

        all_checked = bool(checkboxes) and all(
            checkbox.isChecked()
            for checkbox in checkboxes
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(all_checked)
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()

    def delete_selected_files(self):
        rows = self.get_checked_rows()

        if not rows:
            return

        answer = QMessageBox.question(
            self,
            "선택 삭제",
            f"선택한 {len(rows)}개 파일을 삭제하시겠습니까?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        failed_messages = []

        for row in sorted(rows, reverse=True):
            filename_item = self.table.item(row, 1)

            if filename_item is None:
                continue

            filename = filename_item.text()
            customer_key = Path(filename).stem
            status_item = self.table.item(row, 5)
            status_text = (
                status_item.text()
                if status_item is not None
                else ""
            )

            # 아직 서버에 올리지 않은 로컬 선택 파일은
            # 서버 API 호출 없이 목록에서만 제거한다.
            if status_text == "업로드 대기":
                self.table.removeRow(row)
                if 0 <= row < len(self.selected_files):
                    del self.selected_files[row]
                continue

            try:
                self.api_client.delete_files(
                    [customer_key]
                )
            except Exception as error:
                failed_messages.append(
                    f"{filename}: {error}"
                )
                continue

            self.table.removeRow(row)
            if 0 <= row < len(self.selected_files):
                del self.selected_files[row]

        self.rebuild_customer_rows()
        self.on_row_checkbox_changed()

        file_count = len(self.selected_files)
        self.file_count_label.setText(
            f"선택된 파일: {file_count}개"
        )
        self.update_delete_button_state()
        self.clear_result()

        if file_count == 0:
            self.analysis_button.setEnabled(False)
            self.progress_bar.setValue(0)
            self.status_label.setText("대기 중")
        else:
            self.status_label.setText(
                f"파일 {file_count}개가 목록에 있습니다."
            )

        if failed_messages:
            QMessageBox.warning(
                self,
                "삭제 실패",
                "\n".join(failed_messages),
            )

    def get_checked_rows(self):
        rows = []

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if (
                checkbox is not None
                and checkbox.isChecked()
            ):
                rows.append(row)

        return rows

    def update_delete_button_state(self):
        self.delete_button.setEnabled(
            bool(self.get_checked_rows())
        )

    # ======================================================
    # customer_key -> row 재생성
    # ======================================================
    def rebuild_customer_rows(self):
        self.customer_rows = {}

        for row, file_path in enumerate(
            self.selected_files
        ):
            customer_key = Path(
                file_path
            ).stem

            self.customer_rows[
                customer_key
            ] = row

    # ======================================================
    # 분석 시작
    # ======================================================
    def start_analysis(self):
        if not self.selected_files:
            return

        # 처리 중에는 목록 변경 금지
        self.analysis_button.setEnabled(
            False
        )

        self.select_button.setEnabled(
            False
        )

        self.delete_button.setEnabled(
            False
        )

        self.table.clearSelection()

        self.progress_bar.setValue(0)

        for row in range(
            self.table.rowCount()
        ):
            self.set_table_text(
                row,
                2,
                "업로드 중",
            )

            self.set_table_text(
                row,
                3,
                "대기",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "업로드 중",
            )

        # 업로드와 분석 요청은
        # 별도 QThread에서 처리
        self.analysis_worker = AnalysisWorker(
            self.api_client,
            self.selected_files.copy(),
        )

        self.analysis_worker.status_message.connect(
            self.status_label.setText
        )

        self.analysis_worker.success.connect(
            self.on_analysis_started
        )

        self.analysis_worker.error.connect(
            self.on_analysis_error
        )

        self.analysis_worker.finished.connect(
            self.on_worker_finished
        )

        self.analysis_worker.start()

    # ======================================================
    # 업로드 + 분석 요청 성공
    # ======================================================
    def on_analysis_started(
        self,
        result,
    ):
        for row in range(
            self.table.rowCount()
        ):
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                5,
                "처리 대기",
            )

        self.status_label.setText(
            "서버에서 상담 분석을 "
            "진행하고 있습니다."
        )

        # 서버 상태 조회 시작
        self.status_timer.start()

    # ======================================================
    # 업로드/분석 요청 오류
    # ======================================================
    def on_analysis_error(
        self,
        message,
    ):
        self.status_timer.stop()

        self.analysis_button.setEnabled(
            True
        )

        self.select_button.setEnabled(
            True
        )

        self.status_label.setText(
            "처리 중 오류가 발생했습니다."
        )

        QMessageBox.critical(
            self,
            "오류",
            message,
        )

    # ======================================================
    # QThread 종료
    # ======================================================
    def on_worker_finished(self):
        self.analysis_worker = None

    # ======================================================
    # 서버 상태 자동 조회
    # ======================================================
    def refresh_status(self):
        try:
            result = (
                self.api_client
                .get_all_status()
            )

        except Exception as error:
            self.status_label.setText(
                f"상태 조회 실패: {error}"
            )
            return

        items = result.get(
            "items",
            [],
        )

        for status in items:
            customer_key = str(
                status.get(
                    "customer_key",
                    "",
                )
            )

            # 현재 화면에서 처리 중인
            # 고객키만 반영
            if (
                customer_key
                not in self.customer_rows
            ):
                continue

            row = self.customer_rows[
                customer_key
            ]

            status_code = status.get(
                "status",
                "",
            )

            self.apply_status(
                row,
                status_code,
                status,
            )

        self.update_progress()

    def _update_stage_tracking(self, row, status_code, status_data=None):
        """상태 변경과 경과시간을 표시한다. 경과시간은 서버 작업 생존 신호가 아니다."""
        active = {"WAITING", "STT_PROCESSING", "STT_DONE",
                  "DIARIZATION_PROCESSING", "DIARIZATION_DONE", "LLM_PROCESSING"}
        now = time.monotonic()
        tracking = self._stage_tracking.get(row)
        if tracking is None or tracking["code"] != status_code:
            tracking = {"code": status_code, "since": now}
            self._stage_tracking[row] = tracking
        if status_code not in active:
            self._stage_tracking.pop(row, None)
            return
        elapsed = int(now - tracking["since"])
        stage_names = {
            "WAITING": "처리 대기", "STT_PROCESSING": "STT처리중",
            "STT_DONE": "화자분리 대기", "DIARIZATION_PROCESSING": "화자분리 중",
            "DIARIZATION_DONE": "AI 분석 대기", "LLM_PROCESSING": "AI분석중",
        }
        status_item = self.table.item(row, 5)
        if status_item is not None:
            stage = stage_names.get(status_code, status_code)
            status_item.setToolTip(
                f"{stage} · 현재 단계 관측 경과 {elapsed // 60}분 {elapsed % 60}초\n"
                "서버 작업 진행 여부를 확인하는 신호는 아닙니다."
            )

    # ======================================================
    # 서버 상태 -> 화면 상태 변환
    # ======================================================
    def apply_status(
        self,
        row,
        status_code,
        status_data=None,
    ):
        self._update_stage_tracking(row, status_code, status_data)
        if status_code == "WAITING":
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "대기")
            self.set_table_text(row, 4, "대기")
            self.set_table_text(row, 5, "처리 대기")
            self.set_retry_button(
                row,
                Path(self.table.item(row, 1).text()).stem,
                False,
            )

        elif status_code == "STT_PROCESSING":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "처리 중",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "STT처리중",
            )

        elif status_code == "STT_DONE":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "완료",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "AI 분석 대기",
            )

        elif status_code in (
            "DIARIZATION_PROCESSING",
            "DIARIZATION_DONE",
        ):
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "완료")
            self.set_table_text(row, 4, "대기")

            if status_code == "DIARIZATION_PROCESSING":
                self.set_table_text(
                    row,
                    5,
                    "화자분리중",
                )
            else:
                self.set_table_text(
                    row,
                    5,
                    "AI 분석 대기",
                )

        elif status_code == "LLM_PROCESSING":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "완료",
            )

            self.set_table_text(
                row,
                4,
                "처리 중",
            )

            self.set_table_text(
                row,
                5,
                "AI분석중",
            )

        elif status_code == "COMPLETED":
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "완료")
            self.set_table_text(row, 4, "완료")
            self.set_table_text(
                row,
                5,
                "완료",
                "#16a34a",
            )

            filename_item = self.table.item(row, 1)
            if filename_item is not None:
                self.set_retry_button(
                    row,
                    Path(filename_item.text()).stem,
                    True,
                )

        elif status_code == "FAILED":
            self.set_table_text(row, 5, "실패")

            filename_item = self.table.item(row, 1)
            if filename_item is not None:
                self.set_retry_button(
                    row,
                    Path(filename_item.text()).stem,
                    True,
                )

        self._display_elapsed(row, status_code)

    def _display_elapsed(self, row, status_code):
        tracking = self._stage_tracking.get(row)
        if not tracking:
            return
        item = self.table.item(row, 5)
        if item is None:
            return
        elapsed = int(time.monotonic() - tracking["since"])
        # 진행 중인 단계에만 공백 없는 '단계명(MM:SS)' 형식을 적용한다.
        stage_labels = {
            "STT_PROCESSING": "STT처리중",
            "DIARIZATION_PROCESSING": "화자분리중",
            "LLM_PROCESSING": "AI분석중",
        }
        base = stage_labels.get(status_code)
        if base is None:
            return
        item.setText(f"{base}({elapsed // 60:02d}:{elapsed % 60:02d})")
        if elapsed >= 180 and status_code != "WAITING":
            item.setToolTip("처리가 오래 걸리고 있습니다. 서버 로그를 확인하세요.\n"
                            "경과시간만으로 멈춤 여부를 판단할 수 없습니다.")

    def set_retry_button(
        self,
        row,
        customer_key,
        enabled,
    ):
        if not enabled:
            self.table.removeCellWidget(row, 6)
            return

        button = QPushButton("↻")
        button.setFixedSize(34, 26)
        button.setToolTip("재분석")
        button.setStyleSheet(
            "QPushButton { font-size:21px; font-weight:bold; padding:0px; }"
        )
        button.clicked.connect(
            lambda checked=False, key=customer_key:
            self.retry_analysis(key)
        )

        self.table.setCellWidget(
            row,
            6,
            button,
        )

    def retry_analysis(self, customer_key):
        try:
            result = self.api_client.retry_analysis(
                customer_key
            )
        except Exception as error:
            QMessageBox.critical(
                self,
                "재분석 오류",
                str(error),
            )
            return

        row = self.customer_rows.get(customer_key)

        if row is not None:
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "대기")
            self.set_table_text(row, 4, "대기")
            self.set_table_text(row, 5, "처리 대기")
            self.set_retry_button(
                row,
                customer_key,
                False,
            )

        self.clear_result()
        self.status_label.setText(
            f"{customer_key} 재분석을 시작했습니다."
        )
        self.status_timer.start()

    # ======================================================
    # 전체 진행률 계산
    # ======================================================
    def update_progress(self):
        total = self.table.rowCount()

        if total == 0:
            self.progress_bar.setValue(
                0
            )
            return

        completed = 0

        for row in range(total):
            item = self.table.item(
                row,
                5,
            )

            if (
                item
                and item.text()
                in ("완료", "실패")
            ):
                completed += 1

        progress = int(
            completed
            / total
            * 100
        )

        self.progress_bar.setValue(
            progress
        )

        # 모든 파일 처리 완료
        if completed == total:
            self.status_timer.stop()

            self.status_label.setText(
                "전체 분석이 완료되었습니다."
            )

            self.analysis_button.setEnabled(
                True
            )

            self.select_button.setEnabled(
                True
            )

    # ======================================================
    # 테이블 행 선택
    # ======================================================
    def on_row_selected(self):
        selected = (
            self.table.selectedItems()
        )

        # 실제 분석이 진행 중인지 확인
        processing = (
            self.status_timer.isActive()
            or (
                self.analysis_worker
                is not None
            )
        )

        self.update_delete_button_state()

        if not selected:
            return

        # 복수 선택이면 결과조회하지 않음
        selected_rows = {
            item.row()
            for item in selected
        }

        if len(selected_rows) != 1:
            self.clear_result()
            return

        row = next(
            iter(selected_rows)
        )

        status_item = self.table.item(
            row,
            5,
        )

        # 완료된 파일만 결과조회
        if (
            status_item is None
            or status_item.text()
            != "완료"
        ):
            self.clear_result()
            return

        filename_item = self.table.item(
            row,
            1,
        )

        if filename_item is None:
            return

        filename = filename_item.text()

        customer_key = Path(
            filename
        ).stem

        try:
            result = (
                self.api_client
                .get_result(
                    customer_key
                )
            )

        except Exception as error:
            self.result_customer_label.setText(
                f"결과 조회 실패: {error}"
            )
            return

        self.result_customer_label.setText(
            f"고객키: {customer_key}"
        )

        self.transcript_text.setPlainText(
            result.get(
                "transcript",
                "",
            )
        )

        analysis = result.get(
            "analysis",
            {},
        )

        # analysis가 dict/list면
        # 보기 좋은 JSON 형태로 표시
        if isinstance(
            analysis,
            (dict, list),
        ):
            analysis_text = json.dumps(
                analysis,
                ensure_ascii=False,
                indent=2,
            )
        else:
            analysis_text = str(
                analysis
            )

        self.analysis_text.setPlainText(
            analysis_text
        )

        # 상담 품질평가 결과 표시
        self.render_evaluation(
            result.get("evaluation", {}), result
        )

        # 서버 결과의 dialogue를 오른쪽 채팅 패널에 표시
        self.render_chat(
            result.get("dialogue", []), result
        )

    @staticmethod
    def _write_qa_xlsx(path, rows):
        """추가 패키지 없이 표준 라이브러리로 Excel .xlsx 파일을 생성한다."""
        from zipfile import ZipFile, ZIP_DEFLATED
        from xml.sax.saxutils import escape
        from numbers import Number

        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

        def column_name(index):
            result = ""
            while index:
                index, remainder = divmod(index - 1, 26)
                result = chr(65 + remainder) + result
            return result

        total_column = rows[0].index("총점") + 1

        def cell_xml(value, reference, header=False, total=False):
            style = ' s="1"' if header else (' s="3"' if total else ' s="2"')
            if isinstance(value, Number) and not isinstance(value, bool):
                return f'<c r="{reference}"{style}><v>{value}</v></c>'
            value = str(value if value is not None else "")
            value = "".join(
                char for char in value
                if char in "\t\n\r" or ord(char) >= 32
            )[:32767]
            # inlineStr prevents spreadsheet-formula injection.
            return (
                f'<c r="{reference}" t="inlineStr"{style}>'
                f'<is><t xml:space="preserve">{escape(value)}</t></is></c>'
            )

        last_col = column_name(len(rows[0]))
        xml_rows = []
        for row_index, values in enumerate(rows, 1):
            cells = "".join(
                cell_xml(value, f"{column_name(col_index)}{row_index}",
                         header=row_index == 1,
                         total=col_index == total_column and row_index > 1)
                for col_index, value in enumerate(values, 1)
            )
            height = 26 if row_index == 1 else min(
                240, max(24, 16 * (str(values[-1] or "").count("\\n") + 1))
            )
            xml_rows.append(f'<row r="{row_index}" ht="{height}" customHeight="1">{cells}</row>')

        widths = "".join(
            f'<col min="{i}" max="{i}" width="{55 if i == len(rows[0]) else 18}" customWidth="1"/>'
            for i in range(1, len(rows[0]) + 1)
        )
        sheet_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0">'
            '<pane xSplit="6" ySplit="1" topLeftCell="G2" activePane="bottomRight" state="frozen"/>'
            '</sheetView></sheetViews>'
            f'<cols>{widths}</cols><sheetData>{"".join(xml_rows)}</sheetData>'
            f'<autoFilter ref="A1:{last_col}{len(rows)}"/></worksheet>'
        )
        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<styleSheet xmlns="{ns}">'
            '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/></font>'
            '<font><b/><sz val="11"/><name val="맑은 고딕"/></font></fonts>'
            '<fills count="4"><fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFD9E2F3"/>'
            '<bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFFF00"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyAlignment="1">'
            '<alignment horizontal="center" vertical="center"/></xf>'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
            '<alignment vertical="top" wrapText="1"/></xf><xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf></cellXfs></styleSheet>'
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>'
        )
        with ZipFile(path, "w", ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", content_types)
            archive.writestr("_rels/.rels", (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                '</Relationships>'
            ))
            archive.writestr("xl/workbook.xml", (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="상담 품질평가" sheetId="1" r:id="rId1"/></sheets></workbook>'
            ))
            archive.writestr("xl/_rels/workbook.xml.rels", (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                '</Relationships>'
            ))
            archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
            archive.writestr("xl/styles.xml", styles_xml)

    def export_completed_evaluations(self):
        """현재 목록에서 분석 완료된 파일의 QA 결과를 하나의 엑셀로 저장한다."""
        completed = []
        for row in range(self.table.rowCount()):
            status = self.table.item(row, 5)
            filename = self.table.item(row, 1)
            if status and status.text() == "완료" and filename:
                completed.append(filename.text())

        if not completed:
            QMessageBox.information(self, "엑셀 저장", "분석 완료된 파일이 없습니다.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "상담 품질평가 엑셀 저장",
            str(Path.home() / f"상담품질평가_{datetime.now().strftime('%Y%m%d%H%M%S')}.xlsx"),
            "Excel 파일 (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"

        headers = (
            ["평가자", "QC날짜", "상담원명", "유형", "코드", "고객명"]
            + list(self.eval_basic_names)
            + ["칭찬", "공감표현(가점)", "불만케어", "총점", "요약 / 감점사유"]
        )
        export_rows = [headers]

        progress = QProgressDialog("완료된 상담 결과를 조회하고 있습니다.", "취소", 0, len(completed), self)
        progress.setWindowTitle("엑셀 저장")
        progress.setMinimumDuration(0)
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        failures = []
        saved = 0
        try:
            for index, filename in enumerate(completed):
                progress.setValue(index)
                progress.setLabelText(f"결과 조회 중 ({index + 1}/{len(completed)})")
                QApplication.processEvents()
                if progress.wasCanceled():
                    break
                customer_key = Path(filename).stem
                try:
                    result = self.api_client.get_result(customer_key)
                    evaluation = result.get("evaluation") or {}
                    if not isinstance(evaluation, dict) or evaluation.get("error") or not evaluation:
                        failures.append(f"{filename}: 평가 결과 없음")
                        continue
                    sources = [
                        evaluation, evaluation.get("metadata"), result,
                        result.get("metadata"), result.get("info")
                    ]
                    fields = [
                        ("evaluator", "evaluator_name", "qc_evaluator", "평가자"),
                        ("qc_date", "evaluation_date", "evaluated_at", "qcDate", "QC날짜"),
                        ("agent_name", "consultant_name", "counselor_name", "상담원명"),
                        ("consultation_type", "call_type", "type", "유형"),
                        ("customer_code", "code", "consultation_code", "코드"),
                        ("customer_name", "client_name", "고객명"),
                    ]
                    values = [self._qa_field(sources, *keys) for keys in fields]
                    items = evaluation.get("evaluations") or []
                    by_name = {
                        str(item.get("item_name", "")).replace(" ", ""): item
                        for item in items if isinstance(item, dict)
                    }
                    reasons = []
                    for name in self.eval_basic_names:
                        item = by_name.get(name.replace(" ", ""), {})
                        values.append(item.get("score", ""))
                        for deduction in item.get("deductions") or []:
                            if isinstance(deduction, dict) and deduction.get("reason"):
                                reason = f"{name}: {deduction['reason']}"
                                if deduction.get("evidence"):
                                    reason += f" (근거: {deduction['evidence']})"
                                reasons.append(reason)
                    bonus = evaluation.get("bonus") or {}
                    bonus_items = bonus.get("items") or [] if isinstance(bonus, dict) else []
                    if isinstance(bonus_items, dict):
                        bonus_items = list(bonus_items.values())
                    for label in ["칭찬", "공감표현", "불만케어"]:
                        item = next((
                            item for item in bonus_items
                            if isinstance(item, dict)
                            and label in str(item.get("item_name", item.get("name", "")))
                        ), {})
                        values.append(item.get("score", 0))
                    values.append(evaluation.get("total_score", evaluation.get("base_score", "")))
                    qa_summary = result.get("qa_summary") or evaluation.get("qa_summary") or {}
                    if not isinstance(qa_summary, dict):
                        qa_summary = {}
                    analysis = result.get("analysis") or {}
                    if not isinstance(analysis, dict):
                        analysis = {}
                    summary = self._format_qa_text(
                        qa_summary.get("consultation_summary")
                        or analysis.get("summary")
                        or evaluation.get("summary") or ""
                    )
                    deduction_text = self._format_qa_text(qa_summary.get("deduction_summary") or "")
                    if not deduction_text and reasons:
                        deduction_text = "\\n".join(reasons)
                    if deduction_text:
                        summary = (summary + "\\n\\n" if summary else "") + "감점사유:\\n" + deduction_text
                    values.append(summary.replace("\\n", "\n"))
                    # Excel 수식으로 해석되지 않도록 텍스트 필드의 선행 기호를 보호한다.
                    row_values = values
                    export_rows.append(row_values)
                    saved += 1
                except Exception as error:
                    failures.append(f"{filename}: {error}")
            progress.setValue(len(completed))
            if not saved:
                QMessageBox.warning(self, "엑셀 저장", "저장할 평가 결과가 없습니다.\n" + "\n".join(failures[:5]))
                return
            self._write_qa_xlsx(path, export_rows)
            message = f"{saved}개 파일의 평가 결과를 저장했습니다.\n{path}"
            if failures:
                message += f"\n\n조회 실패 {len(failures)}건:\n" + "\n".join(failures[:5])
            QMessageBox.information(self, "엑셀 저장 완료", message)
        except Exception as error:
            QMessageBox.critical(self, "엑셀 저장 오류", str(error))
        finally:
            progress.close()

    # ======================================================
    # 상담 품질평가 표시
    # ======================================================
    def _setup_evaluation_headers(self):
        """참고 이미지의 정보/평가항목 3단 헤더를 구성한다."""
        self._rebuild_evaluation_columns()

    def _rebuild_evaluation_columns(self):
        table = self.evaluation_table
        self.eval_basic_names = [
            "첫인사", "끝인사", "고객정보확인", "문의내용파악", "경청", "공감표현",
            "음성", "친절/상냥한응대", "언어표현", "고객대기표현",
            "중립적/정중한태도유지", "적극적 문제 해결 의지", "신속성", "필수안내사항",
        ]
        # 평가자 + 정보 5열 + 기본 14열 + 가점 3열 + 총점 + 요약 = 25열
        table.clearSpans()
        table.setColumnCount(25)
        table.setSpan(0, 0, 3, 1)
        self._set_eval_cell(0, 0, "평가자", "#d9e2f3")
        table.setSpan(0, 1, 1, 5)
        self._set_eval_cell(0, 1, "정보", "#d9e2f3")
        for col, label in enumerate(["QC날짜", "상담원명", "유형", "코드", "고객명"], 1):
            table.setSpan(1, col, 2, 1)
            self._set_eval_cell(1, col, label, "#d9e2f3")

        for start, count, name in [
            (6, 2, "인사/예절"), (8, 2, "정확도"),
            (10, 7, "응대태도"), (17, 3, "업무처리"), (20, 3, "가점"),
        ]:
            table.setSpan(0, start, 1, count)
            self._set_eval_cell(0, start, name, "#fff0c9" if name == "가점" else "#d9e2f3")

        for col, name in enumerate(self.eval_basic_names, 6):
            self._set_eval_cell(1, col, name, "#d9e2f3")
            self._set_eval_cell(2, col, "", "#d9e2f3")
        for col, name in enumerate(["칭찬", "공감표현", "불만케어"], 20):
            self._set_eval_cell(1, col, name, "#fff0c9")
            self._set_eval_cell(2, col, "0/1", "#fff0c9")
        for col, name in [(23, "총점"), (24, "요약 / 감점사유")]:
            table.setSpan(0, col, 3, 1)
            self._set_eval_cell(0, col, name, "#fff200" if col == 23 else "#d9e2f3")

#         for col in range(25):
#             table.setColumnWidth(col, 70)
        # 열 너비 설정 (단위: px)
        column_widths = {
            0: 45,    # 평가자
            1: 76,    # QC 날짜
            2: 66,    # 상담원명
            3: 52,    # 유형
            4: 88,    # 코드
            5: 68,    # 고객명

            6: 55,    # 첫인사
            7: 55,    # 끝인사
            8: 85,    # 고객정보확인
            9: 85,    # 문의내용파악
            10: 50,   # 경청
            11: 65,   # 공감표현
            12: 48,   # 음성
            13: 118,   # 친절/상냥한응대
            14: 65,   # 언어표현
            15: 95,   # 고객대기표현
            16: 150,  # 중립적/정중한태도유지
            17: 140,  # 적극적 문제 해결 의지
            18: 55,   # 신속성
            19: 80,   # 필수안내사항

            20: 55,   # 칭찬
            21: 65,   # 공감표현 가점
            22: 65,   # 불만케어

            23: 55,   # 총점
            24: 420,  # 요약 / 감점사유
        }

        for col, width in column_widths.items():
            table.setColumnWidth(col, width)

        # 행 높이 설정
        table.setRowHeight(0, 17)  # 그룹 헤더
        table.setRowHeight(1, 17)  # 평가항목명
        table.setRowHeight(2, 17)  # 배점
        table.setRowHeight(3, 22)  # 평가 결과

        # print("16번 열 실제 너비:", table.columnWidth(16))

    def _set_eval_cell(self, row, col, value, background=None, tooltip=None):
        cell = QTableWidgetItem(str(value))
        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if background:
            cell.setBackground(QColor(background))
        if tooltip:
            cell.setToolTip(tooltip)
        self.evaluation_table.setItem(row, col, cell)

    @staticmethod
    def _qa_field(sources, *keys):
        """서버 JSON에서 값이 있는 첫 필드를 사용하며, 없는 값은 비워둔다."""
        for source in sources:
            if not isinstance(source, dict):
                continue
            for key in keys:
                value = source.get(key)
                if value is not None and value != "":
                    return str(value)
        return ""

    @staticmethod
    def _format_qa_text(value):
        """Extract readable summary from dict/JSON text; preserve real line breaks."""
        if isinstance(value, dict):
            value = value.get("summary") or value.get("consultation_summary") or ""
        if not isinstance(value, str):
            value = str(value or "")
        value = value.strip()
        # Some server versions return the entire analysis JSON as a string.
        candidate = value
        if candidate.startswith("```"):
            candidate = candidate.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        try:
            parsed = json.loads(candidate)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict):
            value = str(parsed.get("summary") or parsed.get("consultation_summary") or value)
        elif isinstance(parsed, str):
            value = parsed
        # JSON escape sequences may remain after one decoding layer.
        return value.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n")

    def render_evaluation(self, evaluation, result=None):
        table = self.evaluation_table
        table.setRowCount(4)
        for col in range(25):
            self._set_eval_cell(3, col, "")
        result = result if isinstance(result, dict) else {}
        evaluation = evaluation if isinstance(evaluation, dict) else {}
        # 메타데이터는 서버에서 수신한 값만 표시한다. 미수신 값은 공란.
        sources = [evaluation, evaluation.get("metadata"), result,
                   result.get("metadata"), result.get("info")]
        fields = [
            ("evaluator", "evaluator_name", "qc_evaluator", "평가자"),
            ("qc_date", "evaluation_date", "evaluated_at", "qcDate", "QC날짜"),
            ("agent_name", "consultant_name", "counselor_name", "상담원명"),
            ("consultation_type", "call_type", "type", "유형"),
            ("code", "consultation_code", "customer_code", "코드"),
            ("customer_name", "client_name", "고객명"),
        ]
        for col, keys in enumerate(fields):
            self._set_eval_cell(3, col, self._qa_field(sources, *keys))

        if not evaluation:
            self._set_eval_cell(3, 24, "상담 품질평가 결과가 없습니다.")
            return
        if evaluation.get("error"):
            self._set_eval_cell(3, 24, str(evaluation["error"]))
            return

        items = evaluation.get("evaluations", [])
        by_name = {str(x.get("item_name", "")).replace(" ", ""): x
                   for x in items if isinstance(x, dict)} if isinstance(items, list) else {}
        reasons = []
        for col, name in enumerate(self.eval_basic_names, 6):
            item = by_name.get(name.replace(" ", ""), {})
            maximum = item.get("max_score", 0)
            score = item.get("score", "-")
            self._set_eval_cell(2, col, str(maximum), "#d9e2f3")
            self._set_eval_cell(3, col, str(score))
            # 최고점보다 낮은 실제 감점 점수만 빨간색 굵은 글씨로 강조한다.
            # 평가 결과가 없는 '-' 등의 값은 감점으로 판단하지 않는다.
            try:
                is_deducted = float(score) < float(maximum)
            except (TypeError, ValueError):
                is_deducted = False
            if is_deducted:
                score_cell = table.item(3, col)
                score_cell.setForeground(QColor("#d32f2f"))
                score_font = score_cell.font()
                score_font.setBold(True)
                score_cell.setFont(score_font)
            for deduction in item.get("deductions", []):
                if isinstance(deduction, dict) and deduction.get("reason"):
                    reasons.append(f"{name}: {deduction['reason']}" +
                                   (f" (근거: {deduction['evidence']})" if deduction.get("evidence") else ""))
        bonus = evaluation.get("bonus", {})
        if not isinstance(bonus, dict):
            bonus = {}
        bonus_items = bonus.get("items", [])
        if isinstance(bonus_items, dict):
            bonus_items = list(bonus_items.values())
        for index, label in enumerate(["칭찬", "공감표현", "불만케어"]):
            item = next((x for x in bonus_items if isinstance(x, dict) and
                         label in str(x.get("item_name", x.get("name", "")))), {}) if isinstance(bonus_items, list) else {}
            score = item.get("score", 0)
            self._set_eval_cell(3, 20 + index, f"+{score}", "#fffdf0")
        total = evaluation.get("total_score", evaluation.get("base_score", 0))
        self._set_eval_cell(3, 23, total, "#fff200")
        # 신규 서버의 qa_summary를 우선 사용하고, 구버전 결과도 지원한다.
        qa_summary = result.get("qa_summary") or evaluation.get("qa_summary") or {}
        if not isinstance(qa_summary, dict):
            qa_summary = {}
        analysis = result.get("analysis") or {}
        if not isinstance(analysis, dict):
            analysis = {}
        consultation = self._format_qa_text(
            qa_summary.get("consultation_summary") or
            analysis.get("summary") or evaluation.get("summary") or ""
        )
        deduction_text = self._format_qa_text(qa_summary.get("deduction_summary") or "")
        if not deduction_text and reasons:
            deduction_text = "; ".join(reasons)
        summary_parts = []
        if consultation:
            summary_parts.append(consultation)
        if deduction_text:
            summary_parts.append("감점사유: " + deduction_text)
        # JSON 문자열의 실제 개행과 이스케이프된 \n 모두 화면에서 줄바꿈한다.
        summary = "\n\n".join(summary_parts).replace("\\r\\n", "\n").replace("\\n", "\n")
        self._set_eval_cell(3, 24, summary, tooltip=summary)
        summary_cell = table.item(3, 24)
        summary_cell.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        # 내용 전체를 표시하도록 행 높이를 텍스트의 줄 수와 줄바꿈 폭에 맞춘다.
        # 표 전체 높이보다 길면 기존 세로 스크롤바로 확인할 수 있다.
        table.resizeRowToContents(3)
        table.setRowHeight(3, max(22, table.rowHeight(3)))

    # ======================================================
    # 상담 대화 채팅 표시
    # ======================================================
    def render_chat(self, dialogue, result=None):
        self.clear_chat_messages()
        result = result if isinstance(result, dict) else {}
        metadata = result.get("metadata") or {}
        agent_name = result.get("agent_name") or metadata.get("agent_name") or ""
        customer_name = result.get("customer_name") or metadata.get("customer_name") or ""

        if not isinstance(dialogue, list) or not dialogue:
            empty_label = QLabel("표시할 상담 대화가 없습니다.")
            empty_label.setStyleSheet("color:#777777; padding:12px 4px;")
            self.chat_layout.insertWidget(self.chat_layout.count() - 1, empty_label)
            return

        for item in dialogue:
            if not isinstance(item, dict):
                continue

            role = str(item.get("role", "unknown")).strip()
            message = str(item.get("text", "")).strip()
            if not message:
                continue

            try:
                start_seconds = float(item.get("start", 0))
            except (TypeError, ValueError):
                start_seconds = 0

            minutes = int(start_seconds // 60)
            seconds = int(start_seconds % 60)
            time_text = f"{minutes:02d}:{seconds:02d}"

            if role == "agent":
                speaker_text = f"{agent_name or '상담원'}(상담원) · {time_text}"
                bubble_role = "agent"
            elif role == "customer":
                speaker_text = f"{customer_name or '고객'}(고객) · {time_text}"
                bubble_role = "customer"
            else:
                speaker_text = f"{item.get('speaker', '화자')} · {time_text}"
                bubble_role = "agent"

            message_widget = ChatMessage(
                speaker_text,
                message,
                bubble_role,
            )
            self.chat_layout.insertWidget(
                self.chat_layout.count() - 1,
                message_widget,
            )

        QTimer.singleShot(
            0,
            lambda: self.chat_scroll.verticalScrollBar().setValue(
                self.chat_scroll.verticalScrollBar().minimum()
            ),
        )

    def clear_chat_messages(self):
        # 제목과 마지막 stretch는 유지하고 대화만 제거
        while self.chat_layout.count() > 2:
            item = self.chat_layout.takeAt(1)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    # ======================================================
    # 결과 영역 초기화
    # ======================================================
    def clear_result(self):
        self.result_customer_label.setText(
            "완료된 파일을 선택하면 "
            "분석 결과가 표시됩니다."
        )

        self.transcript_text.clear()
        self.analysis_text.clear()
        self.render_evaluation({})
        self.clear_chat_messages()

    # ======================================================
    # 테이블 값 변경 공통 함수
    # ======================================================
    def set_table_text(
        self,
        row,
        column,
        text,
        color=None,
    ):
        item = self.table.item(
            row,
            column,
        )

        if item is None:
            item = QTableWidgetItem()

            self.table.setItem(
                row,
                column,
                item,
            )

        item.setText(text)

        if color:
            item.setForeground(QColor(color))
        else:
            item.setForeground(QColor("#222222"))

        if column > 0:
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter
            )

