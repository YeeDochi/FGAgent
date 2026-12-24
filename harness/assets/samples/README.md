Crops of screenshots from FGA's `docs/reference-images` (MIT, `../LICENSE-FGA.txt`), used by `tests/test_harness.py`.

- `break*`: top edge of two battle screens (`Jp/battle`)
- `party_*`: not from FGA but from a Korean 1920x1080 screenshot of this project. The rows of the party screen with the
  SUPPORT ribbon (y = 272) and the status bars in the skill view (y = 606). `../party_digits` was cut from the same
  screenshot: 8 comes from a level, 4 from an HP value (thickened), the other digits from the status bars
- `support_tabs_*`: not from FGA. The class bar of the support screen (y = 130 at 1920x1080) in a normal quest and in a
  story quest with the extra tab. The second one was enlarged from a screenshot of 782x138. `../En/support_all.png` was
  cut from another screenshot of a normal quest
- `mini_hand_*`: not from FGA. The cards over the Attack button (x = 1440, y = 600 at 1920x1080), named after their colours,
  and once while they are being dealt. `mini_hand_faces.png` holds the faces of three servants, 55x30 each at 1280x720,
  from the card screen of another turn, and so does `../En/support_mini.png` the first half of the SUPPORT ribbon
- `ap_list_*`: the icon column of the AP recovery list, scrolled to the top and to the bottom (`En/quest`)

`../battle_digits` (used by `harness/battle_ocr.py`) was made from Korean 1920x1080 battle screenshots of this project:
each character is the average of up to 85 occurrences, with everything outside its outline set to black.
