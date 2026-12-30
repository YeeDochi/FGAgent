package io.github.fate_grand_automata.scripts.fgagent

import io.github.fate_grand_automata.scripts.FgoGameAreaManager
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.hud.GrayImage
import io.github.fate_grand_automata.scripts.hud.findFast
import io.github.fate_grand_automata.scripts.locations.AttackScreenLocations
import io.github.fate_grand_automata.scripts.locations.BattleScreenLocations
import io.github.fate_grand_automata.scripts.locations.IScriptAreaTransforms
import io.github.fate_grand_automata.scripts.locations.Locations
import io.github.fate_grand_automata.scripts.locations.ScriptAreaTransforms
import io.github.fate_grand_automata.scripts.locations.ServantLevelLocations
import io.github.fate_grand_automata.scripts.locations.SkillLocations
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import io.github.lib_automata.PlatformImpl
import io.github.lib_automata.RealScale
import io.github.lib_automata.Region
import io.github.lib_automata.Size
import io.mockk.every
import io.mockk.mockk
import kotlin.math.roundToInt

private fun transforms(size: Size): IScriptAreaTransforms {
    val area = FgoGameAreaManager(size) { Location() }
    val prefs = mockk<IPreferences> { every { gameServer } returns GameServer.Kr }
    val platform = mockk<PlatformImpl> { every { canLongSwipe } returns true }

    return ScriptAreaTransforms(prefs, RealScale(area), area, platform)
}

/** Where the scripts look on a Korean screen of this size, without those of the support list. Those of a battle, but not its
 * master skills, are only there if [withBattle] */
internal fun locations(size: Size, withBattle: Boolean = false): Locations {
    val transforms = transforms(size)

    return Locations(
        transforms,
        mockk(),
        mockk(),
        mockk(),
        if (withBattle) AttackScreenLocations(transforms) else mockk(),
        if (withBattle) BattleScreenLocations(transforms, mockk()) else mockk(),
        ServantLevelLocations(transforms),
        SkillLocations(transforms),
    )
}

/** Where only the scripts of Laplace look on a Korean screen of this size */
internal fun places(size: Size) = LaplaceLocations(transforms(size))

/** Where a picture of the app is on this screen, 720 pixels high, and how much alike it is. In script coordinates */
internal fun Pixels.match(picture: Pixels, place: Region): Pair<Region, Double>? {
    val scale = height / 1440.0
    val left = (place.x * scale).roundToInt().coerceAtLeast(0)
    val top = (place.y * scale).roundToInt()
    val part = GrayImage.of(
        this,
        left,
        top,
        minOf((place.width * scale).roundToInt(), width - left),
        minOf((place.height * scale).roundToInt(), height - top),
    )
    val match = GrayImage.of(picture).findFast(part) ?: return null
    fun Int.toScript() = (this / scale).roundToInt()

    return Region(
        (left + match.x).toScript(),
        (top + match.y).toScript(),
        picture.width.toScript(),
        picture.height.toScript(),
    ) to match.score.toDouble()
}

internal fun Pixels.score(picture: Pixels, place: Region) = match(picture, place)?.second ?: 0.0
