package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.Images
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.lib_automata.Pixels
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

/** What the game shows while it loads. There is nothing to do but to wait, for much longer on a slow phone. */
@ScriptScope
class LoadingScreen @Inject constructor(api: HarnessApi) : HarnessApi by api {
    /** On all servers, the word TIPS is over the picture. Other screens reach 0.53. */
    fun isShown() = images[Images.LoadingTips] in locations.loadingTipsRegion ||
        locations.scriptArea.getPattern().use { it.pixels().isAlmostBlack() }

    companion object {
        /** Like "BATTLE 1/3" before a battle: 97% of that is black, and at most 71% of all others. */
        internal fun Pixels.isAlmostBlack(): Boolean {
            val gray = GrayImage.of(this).values

            return gray.count { it < 24 } > gray.size * 0.9
        }
    }
}
