"""PC-side FGO battle harness: reads the screen over ADB, asks the bridge server, taps the answer.

Coordinates, templates and cast sequences are ported from Fate-Grand-Automata (MIT, see
`harness/assets/LICENSE-FGA.txt`).
"""
import os

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # read when cv2 is imported, so before every other module
