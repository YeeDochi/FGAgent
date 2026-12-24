Crops of screenshots from FGA's `docs/reference-images` (MIT, `../LICENSE-FGA.txt`), used by `tests/test_harness.py`.

- `break*`: top edge of two battle screens (`Jp/battle`)
- `party_*`: not from FGA but from a Korean 1920x1080 screenshot of this project. The rows of the party screen with the
  SUPPORT ribbon (y = 272) and the status bars in the skill view (y = 606). `../party_digits` was cut from the same
  screenshot: 8 comes from a level, 4 from an HP value (thickened), the other digits from the status bars
- `ap_list_*`: the icon column of the AP recovery list, scrolled to the top and to the bottom (`En/quest`)

`../battle_digits` (used by `harness/battle_ocr.py`) was made from Korean 1920x1080 battle screenshots of this project:
each character is the average of up to 85 occurrences, with everything outside its outline set to black.
