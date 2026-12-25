Crops of screenshots from FGA's `docs/reference-images` (MIT, `../LICENSE-FGA.txt`), used by `tests/test_harness.py`.

- `break*`: top edge of two battle screens (`Jp/battle`)
- `party_*`: not from FGA but from a Korean 1920x1080 screenshot of this project. The rows of the party screen with the
  SUPPORT ribbon (y = 272) and the status bars in the skill view (y = 606). `../party_digits` was cut from the same
  screenshot: 8 comes from a level, 4 from an HP value (thickened), the other digits from the status bars
- `support_tabs_*`: not from FGA. The class bar of the support screen (y = 130 at 1920x1080) in a normal quest and in a
  story quest with the extra tab. The second one was enlarged from a screenshot of 782x138. `../En/support_all.png` was
  cut from another screenshot of a normal quest
- `support_arrows_story.png`: not from FGA. The class bar of a story quest (x = 40, y = 140) with the arrows of good and bad classes
- `support_rows_*`: not from FGA. From the support list, side by side: the portraits (x = 60, 270 wide) and the buttons
  (x = 1625, 175 wide). `good` begins at y = 280 with a guest of the story, the others at y = 580. What is between the two is
  left out, because it has the names of players
- `party_*_gaps.png`: like `party_*`, from a party with two empty places and skills that are still locked
- `mini_hand_*`: not from FGA. The cards over the Attack button (x = 1440, y = 600 at 1920x1080), named after their colours,
  and once while they are being dealt. `mini_hand_faces.png` holds the faces of three servants, 55x30 each at 1280x720,
  from the card screen of another turn, and so does `../En/support_mini.png` the first half of the SUPPORT ribbon
- `part1_*`: not from FGA. The titles (x = 1100, y = 0 at 1920x1080) in an account that is still in the first part of the
  story, where the menus have another background and the letters of some titles stand closer
- `party_cost.png`: not from FGA. The total cost and its limit (x = 360, y = 165, 280x60 each) from four lists of the party screen
- `skill_icons.png`: not from FGA. Two rows of skill icons (x = 20, y = 800, 1400x130 each) from battles on the second account
- `battle_hud_wide_kr.png`: the numbers and gauges of the wide Korean battle screen (`Kr/battle`), everything else black
- `ap_list_*`: the icon column of the AP recovery list, scrolled to the top and to the bottom (`En/quest`)

`../battle_digits` (used by `harness/battle_ocr.py`) was made from Korean 1920x1080 battle screenshots of this project:
each character is the average of up to 85 occurrences, with everything outside its outline set to black.
