"""Cross-platform desktop interface for the NeuTTS voice workflow."""

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QSettings, QTimer, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from voice_core import Engine, SAMPLE, export_reader, load_project, measure, reference_text, save_project


class Studio(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("NeuTTS 音色工作室")
        self.resize(760, 730)
        self.engine = Engine()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.sample_dir = tempfile.TemporaryDirectory()
        self.player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.errorOccurred.connect(lambda _, reason: self.status.setText(reason))
        self.settings = QSettings("CloudyBao", "NeuTTS Voice Studio")
        self.reference = None
        self.voice = None
        self.voice_transcript = ""
        self.profile = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = QLabel("音色工作室")
        font = title.font()
        font.setPointSize(22)
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(10)
        self.models = QLineEdit(self.settings.value("models", "", str))
        self.models.setPlaceholderText("使用官方模型，首次运行需要下载")
        form.addRow("模型目录", self.row(self.models, self.button("选择…", self.choose_models)))
        self.reference_label = QLabel("请选择参考录音或已有 .mtv")
        self.reference_label.setWordWrap(True)
        form.addRow("参考文件", self.row(self.reference_label, self.button("选择…", self.choose_reference)))
        self.name = QLineEdit()
        self.name.setPlaceholderText("也用作导出的音色文件名")
        form.addRow("音色名称", self.name)
        self.transcript = QPlainTextEdit()
        self.transcript.setPlaceholderText("填写参考录音中实际说过的文字")
        self.transcript.setMaximumHeight(92)
        form.addRow("参考逐字稿", self.transcript)
        self.gender = QComboBox()
        self.gender.addItems(["未标注", "男声", "女声"])
        form.addRow("声音类型", self.gender)
        self.tags = QLineEdit()
        self.tags.setMaxLength(200)
        self.tags.setPlaceholderText("如：青年、成熟、旁白")
        form.addRow("角色标签", self.tags)
        layout.addLayout(form)
        self.clone_button = self.button("制作或载入音色", self.clone_voice)
        self.open_button = self.button("打开项目…", self.open)
        self.save_button = self.button("保存项目…", self.save)
        layout.addWidget(self.row(self.clone_button, self.open_button, self.save_button))

        self.sample = QLineEdit(SAMPLE)
        self.sample.setMaxLength(240)
        playback = QFormLayout()
        playback.addRow("试听文本", self.sample)
        layout.addLayout(playback)
        self.preview_button = self.button("合成并试听", self.preview)
        self.stop_button = self.button("停止试听", self.player.stop)
        self.measure_button = self.button("分析音色", self.analyze)
        layout.addWidget(self.row(self.preview_button, self.stop_button, self.measure_button))
        self.measurements = QLabel("分析音色会用固定样文测量音高、语速、亮度和响度。")
        self.measurements.setWordWrap(True)
        self.measurements.setMinimumHeight(42)
        layout.addWidget(self.measurements)
        layout.addStretch(1)
        self.status = QLabel("请选择一段录音并填写逐字稿。")
        self.status.setWordWrap(True)
        self.export_button = self.button("导出阅读器 ZIP…", self.export)
        self.export_button.setDefault(True)
        layout.addWidget(self.row(self.status, self.export_button))

        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.poll)
        self.transcript.textChanged.connect(self.update_buttons)
        self.update_buttons()

    @staticmethod
    def button(label, callback):
        button = QPushButton(label)
        button.clicked.connect(callback)
        return button

    @staticmethod
    def row(first, *remaining):
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(first, 1)
        for item in remaining:
            layout.addWidget(item)
        return widget

    def update_buttons(self):
        busy = self.pending is not None
        valid = self.voice is not None and self.transcript.toPlainText().strip() == self.voice_transcript
        self.clone_button.setEnabled(not busy and self.reference is not None)
        self.open_button.setEnabled(not busy)
        for button in (self.save_button, self.export_button, self.preview_button, self.measure_button):
            button.setEnabled(not busy and valid)

    def choose_models(self):
        folder = QFileDialog.getExistingDirectory(self, "选择 NeuTTS Mini 1 模型目录", self.models.text())
        if folder:
            self.models.setText(folder)

    def choose_reference(self):
        file, _ = QFileDialog.getOpenFileName(
            self, "选择参考文件", "", "录音与音色 (*.wav *.flac *.ogg *.aiff *.aif *.mp3 *.mtv);;所有文件 (*)"
        )
        if file:
            self.reference = Path(file)
            self.reference_label.setText(self.reference.name)
            if not self.name.text():
                self.name.setText(self.reference.stem)
            self.update_buttons()

    def run(self, status, work, done):
        self.settings.setValue("models", self.models.text().strip())
        self.status.setText(status)
        self.pending = (self.pool.submit(work), done)
        self.update_buttons()
        self.timer.start()

    def poll(self):
        future, done = self.pending
        if not future.done():
            return
        self.timer.stop()
        self.pending = None
        try:
            done(future.result())
        except Exception as error:
            self.status.setText(str(error))
        self.update_buttons()

    def clone_voice(self):
        try:
            transcript = reference_text(self.transcript.toPlainText())
        except ValueError as error:
            self.status.setText(str(error))
            return
        folder, path = self.models.text(), self.reference

        def done(voice):
            self.voice = voice
            self.voice_transcript = transcript
            self.profile = None
            self.show_profile()
            self.status.setText("音色就绪，可试听、分析或导出。")

        self.run("正在准备模型和音色…", lambda: self.engine.clone(folder, path, transcript), done)

    def preview(self):
        folder, voice, transcript = self.models.text(), self.voice, self.voice_transcript
        text = self.sample.text()
        self.player.stop()

        def play(data):
            self.player.setSource(QUrl())
            path = Path(self.sample_dir.name, "试听.wav")
            path.write_bytes(data)
            self.player.setSource(QUrl.fromLocalFile(str(path)))
            self.player.play()
            self.status.setText("试听已生成。")

        self.run("正在合成试听…", lambda: self.engine.preview(folder, voice, transcript, text), play)

    def analyze(self):
        folder, voice, transcript = self.models.text(), self.voice, self.voice_transcript

        def work():
            return measure(*self.engine.render(folder, voice, transcript, SAMPLE))

        def done(profile):
            self.profile = profile
            self.show_profile()
            self.status.setText("音色分析完成。")

        self.run("正在合成固定样文并测量…", work, done)

    def show_profile(self):
        if self.profile is None:
            self.measurements.setText("尚无实测数据。")
            return
        p = self.profile
        pitch = f"{p['pitch_hz']} Hz" if p["pitch_hz"] is not None else "未测得"
        self.measurements.setText(
            f"音高 {pitch}　语速 {p['characters_per_second']} 字/秒　时长 {p['duration_seconds']} 秒\n"
            f"响度 {p['rms_dbfs']} dBFS（RMS）　亮度 {p['brightness_db']} dB（高频代理指标）"
        )

    def open(self):
        file, _ = QFileDialog.getOpenFileName(self, "打开本地项目", "", "音色项目 (*.nvstudio)")
        if not file:
            return
        try:
            data, voice = load_project(Path(file))
            self.voice = voice
            self.voice_transcript = data["transcript"]
            self.name.setText(data["name"])
            self.transcript.setPlainText(self.voice_transcript)
            self.gender.setCurrentText(data["gender"])
            self.tags.setText(data["tags"])
            self.profile = data["profile"]
            self.show_profile()
            self.status.setText("项目已载入。")
        except Exception as error:
            self.status.setText(str(error))
        self.update_buttons()

    def save(self):
        file, _ = QFileDialog.getSaveFileName(self, "保存本地项目", "音色.nvstudio", "音色项目 (*.nvstudio)")
        if file:
            try:
                save_project(Path(file), self.name.text(), self.voice_transcript, self.voice,
                             self.gender.currentText(), self.tags.text(), self.profile)
                self.status.setText("项目已保存，包括角色标签和分析结果。")
            except Exception as error:
                self.status.setText(str(error))

    def export(self):
        file, _ = QFileDialog.getSaveFileName(self, "导出阅读器音色", "音色.zip", "ZIP (*.zip)")
        if file:
            try:
                export_reader(Path(file), self.name.text(), self.voice_transcript, self.voice)
                self.status.setText("ZIP 已导出，可在阅读器的 NeuTTS 音色库导入。")
            except Exception as error:
                self.status.setText(str(error))

    def closeEvent(self, event):
        if self.pending is not None:
            QMessageBox.information(self, "正在处理", "请等待当前音色任务完成。")
            event.ignore()
            return
        self.player.stop()
        self.player.setSource(QUrl())
        self.pool.shutdown(wait=False)
        self.sample_dir.cleanup()
        self.settings.setValue("models", self.models.text().strip())
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    studio = Studio()
    studio.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
