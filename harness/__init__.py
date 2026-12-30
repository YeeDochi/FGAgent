"""Makes the data of the app and checks what it did. The app itself plays the game, see `android/`.

Coordinates, templates and cast sequences are ported from Fate-Grand-Automata (MIT, see
`harness/assets/LICENSE-FGA.txt`).
"""
import os

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # read when cv2 is imported, so before every other module
