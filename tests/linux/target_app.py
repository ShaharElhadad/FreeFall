"""A small Qt window for the Linux tests: a field, a button, a check box and a status line."""
import sys

from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

app = QApplication(sys.argv)
w = QWidget()
w.setWindowTitle("FreeFall Linux test")
lay = QVBoxLayout(w)
field = QLineEdit()
field.setAccessibleName("Message")
button = QPushButton("Send")
check = QCheckBox("Remember me")
status = QLabel("waiting")
button.clicked.connect(lambda: status.setText(f"sent: {field.text()}"))
for x in (field, button, check, status):
    lay.addWidget(x)
w.resize(420, 220)
w.move(200, 150)
w.show()
w.activateWindow()
print("ready", flush=True)
app.exec()
