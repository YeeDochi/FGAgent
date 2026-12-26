package io.github.fate_grand_automata.scripts.hud

import io.github.lib_automata.Location
import io.github.lib_automata.Pixels
import org.junit.jupiter.api.Assumptions.assumeTrue
import java.io.File
import javax.imageio.ImageIO

/**
 * Pictures of battles with what FGAgent reads from them (`python -m harness.port_samples`).
 *
 * Set the environment variable `BATTLE_HUD_SAMPLES` to a folder to use other samples than the ones in the folder of the tests.
 */
object BattleSamples {
    /** One line of `expected.tsv` */
    class Sample(line: String) {
        private val columns = line.split('\t')
        val file = columns[0]
        val layout = parseLayout(columns[1])
        val hud = columns[2]
        val skills = columns[3]
        val cards = columns[4]
        val owners = columns[5]
        val isSameWave = columns[6] == "same"
        val battle = columns[7]

        val picture by lazy { load(folder.resolve(file)) }

        override fun toString() = file
    }

    val folder = File(System.getenv("BATTLE_HUD_SAMPLES") ?: "src/test/resources/battle-hud")

    val all by lazy { local(folder.resolve("expected.tsv")).readLines().map { Sample(it) } }

    val numbers = NumberReader { char ->
        val name = mapOf(',' to "comma", '%' to "percent", '/' to "slash", '(' to "open", ')' to "close")[char]
        asset("Kr/battle_digits/${name ?: char}.png")
    }

    /** An image of the app, in gray */
    fun asset(path: String): Pixels {
        val file = File("../app/src/main/assets/$path")
        if (ImageIO.read(file).raster.numBands < 3) return load(file, channels = 1)
        val gray = GrayImage.of(load(file))

        return Pixels(gray.width, gray.height, ByteArray(gray.values.size) { gray.values[it].toInt().toByte() })
    }

    /**
     * Crops of screenshots show a real account, and portraits are art of the game. So they are not in git, and a test
     * that needs them is skipped where their folder is missing.
     */
    fun local(file: File): File {
        assumeTrue(file.parentFile.isDirectory) { "${file.parentFile} is not on this PC" }

        return file
    }

    fun load(file: File, channels: Int = 3): Pixels {
        val raster = ImageIO.read(file).raster

        return Pixels(
            raster.width,
            raster.height,
            ByteArray(raster.width * raster.height * channels) { i ->
                // ImageIO has red first
                val band = channels - 1 - i % channels
                raster.getSample(i / channels % raster.width, i / channels / raster.width, band).toByte()
            },
        )
    }

    private fun parseLayout(text: String): BattleHudLayout {
        val values = text.split(' ').map { it.toInt() }
        val points = values.subList(1, 9).chunked(2) { (x, y) -> Location(x, y) }

        return BattleHudLayout(
            isWide = values[0] == 1,
            firstSkills = points.take(3),
            attack = points[3],
            stageCountX = values[9],
        )
    }
}
