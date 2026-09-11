from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout


class FundingGoalWidget(QFrame):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(3)
        self.title = QLabel("FUNDING GOAL")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.summary = QLabel("--")
        layout.addWidget(self.title)
        layout.addWidget(self.progress)
        layout.addWidget(self.summary)
        self.setVisible(False)

    def update_goal(self, progress):
        self.setVisible(progress is not None)
        if progress is None:
            return
        self.title.setText(progress["label"])
        self.progress.setValue(round(progress["percentage"]))
        self.summary.setText(
            f"${progress['collected']:,.2f} / ${progress['target']:,.2f} "
            f"({progress['percentage']:.1f}%)"
        )
