package io.github.fate_grand_automata.scripts.locations

import io.github.lib_automata.Region
import io.github.lib_automata.dagger.ScriptScope
import javax.inject.Inject

@ScriptScope
class FPLocations @Inject constructor(scriptAreaTransforms: IScriptAreaTransforms) :
    IScriptAreaTransforms by scriptAreaTransforms {
    val summonCheck = Region(250, 1121, 100, 143).xFromCenter()

    val initialSummonCheck = Region(-305, 1121, 240, 183).xFromCenter()

    val continueSummonRegion = Region(-36, 1264, 580, 170).xFromCenter()
}
