package io.github.fate_grand_automata.scripts.ai

import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder1611
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.sheba.DeckEncoder
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.mockk.every
import io.mockk.mockk
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.FileNotFoundException
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith

/** Models that are not ready have to be found before a run taps anything, and before new game data is used. */
class NetFilesTest {
    @TempDir
    lateinit var phone: File

    /** Nets of the right size that know nothing */
    private val good = mapOf(
        NetFiles.BATTLE to battleNet(ObsBuilder1611.SIZE),
        BundledModel.LaplaceV9.path to battleNet(ObsBuilder338.SIZE),
        NetFiles.PARTIES to tinyNet("out", "x" to DeckEncoder.SIZE),
        NetFiles.GROWTH to tinyNet("out", "obs" to GrowthState.OBS_SIZE, "action_mask" to GrowthState.ACTIONS),
    )

    /** What each of them could have become in a training with other numbers */
    private val wrong = mapOf(
        NetFiles.BATTLE to battleNet(ObsBuilder1611.SIZE + 1),
        NetFiles.PARTIES to tinyNet("out", "x" to DeckEncoder.SIZE + 1),
        NetFiles.GROWTH to tinyNet("out", "obs" to GrowthState.OBS_SIZE + 1, "action_mask" to GrowthState.ACTIONS),
    )

    private fun opener(nets: Map<String, ByteArray>) =
        { path: String -> nets[path]?.inputStream() ?: throw FileNotFoundException(path) }

    private fun prepare(nets: ModelFiles, known: ServantTables = TABLES) {
        val files = mockk<AiFiles> { every { tables } returns known }

        CheckedModels(CurrentModels(nets, files, decks = mockk(), accounts = mockk())).use { it.prepare() }
    }

    @Test
    fun `a run starts with models that can be used`() {
        prepare(NetFiles(opener(good)))
        prepare(NetFiles(opener(good + (NetFiles.BATTLE to battleNet(ObsBuilder338.SIZE)))))
    }

    @Test
    fun `no run starts with a model of the wrong size, a broken one or without one`() {
        for ((path, net) in wrong) {
            for (nets in listOf(good + (path to net), good + (path to "not a model".toByteArray()), good - path)) {
                val problem = assertFailsWith<BattleSetupException>(path) { prepare(NetFiles(opener(nets))) }

                assertContains(problem.message.orEmpty(), path)
            }
        }
    }

    @Test
    fun `a file of the user goes first, and is named if it can't be used`() {
        fun nets(own: Map<AiModel, ByteArray>) = NetFiles(
            opener(good),
            own = { model -> own[model]?.let { File(phone, model.file).apply { writeBytes(it) } } },
            problem = { path, model -> "$path $model" },
        )

        prepare(nets(mapOf(AiModel.Battle to battleNet(ObsBuilder338.SIZE))))
        for (model in AiModel.entries) {
            val path = BundledModel.usual(model).path
            val problem =
                assertFailsWith<BattleSetupException> { prepare(nets(mapOf(model to wrong.getValue(path)))) }

            assertEquals("$path $model", problem.message)
        }
    }

    @Test
    fun `another model of the app plays if it is chosen`() {
        val nets = NetFiles(
            opener(good),
            chosen = { if (it == AiModel.Battle) BundledModel.LaplaceV9 else BundledModel.usual(it) },
        )

        prepare(nets)
        nets.openPolicy().use { assertEquals(ObsBuilder338.SIZE, it.obsSize) }
        NetFiles(opener(good)).openPolicy().use { assertEquals(ObsBuilder1611.SIZE, it.obsSize) }
    }

    /** The settings know them by these. */
    @Test
    fun `the models of the app`() {
        assertEquals(
            mapOf(
                AiModel.Battle to listOf("token_v1", "v9"),
                AiModel.Parties to listOf("deck_net"),
                AiModel.Growth to listOf("mlp_v2"),
            ),
            AiModel.entries.associateWith { kind -> BundledModel.of(kind).map { it.key } },
        )
    }

    /** Even if nobody has chosen it yet */
    @Test
    fun `new game data has to work with each model of the app`() {
        val broken = good + (BundledModel.LaplaceV9.path to battleNet(ObsBuilder338.SIZE + 1))

        assertFailsWith<BattleSetupException> { checkModels(TABLES, opener(broken)) }
    }

    @Test
    fun `which model the user has picked`() {
        assertEquals(AiModel.Battle, NetFiles.kindOf(battleNet(ObsBuilder338.SIZE)))
        assertEquals(AiModel.Battle, NetFiles.kindOf(battleNet(ObsBuilder1611.SIZE)))
        assertEquals(AiModel.Parties, NetFiles.kindOf(good.getValue(NetFiles.PARTIES)))
        assertEquals(AiModel.Growth, NetFiles.kindOf(good.getValue(NetFiles.GROWTH)))
        for (other in wrong.values + "not a model".toByteArray()) {
            assertFailsWith<Exception> { NetFiles.kindOf(other) }
        }
    }

    @Test
    fun `new game data has to work with the models`() {
        checkModels(TABLES, opener(good))

        for ((path, net) in wrong) {
            assertFailsWith<BattleSetupException>(path) { checkModels(TABLES, opener(good + (path to net))) }
        }
    }

    /** They take in what they should, so they can be opened. */
    @Test
    fun `new game data with a model that has too few answers`() {
        val short = mapOf(
            NetFiles.BATTLE to battleNet(ObsBuilder1611.SIZE, op = MEAN),
            NetFiles.PARTIES to tinyNet("out", "x" to DeckEncoder.SIZE, op = MEAN),
            NetFiles.GROWTH to
                tinyNet("out", "obs" to GrowthState.OBS_SIZE, "action_mask" to GrowthState.ACTIONS, op = MEAN),
        )

        for ((path, net) in short) {
            assertFailsWith<IndexOutOfBoundsException>(path) { checkModels(TABLES, opener(good + (path to net))) }
        }
    }

    @Test
    fun `tables for another model`() {
        val others = ServantTables.parse(JSON.replaceFirst("\"obs_dim\":338", "\"obs_dim\":339"))

        assertFailsWith<IllegalArgumentException> { checkModels(others, opener(good)) }
        assertFailsWith<IllegalArgumentException> { prepare(NetFiles(opener(good)), others) }
    }

    /** With the files that go into the app */
    @Test
    fun `the models of the app work`() {
        checkModels(TABLES) { File(ASSETS, it).inputStream() }
    }

    private companion object {
        val ASSETS = File("../app/src/main/assets")
        val JSON = File(ASSETS, "ai/fgo_android_tables.json").readText()
        val TABLES = ServantTables.parse(JSON)

        /** Only one number comes out */
        const val MEAN = "ReduceMean"

        fun battleNet(size: Int, op: String = "Identity") =
            tinyNet("masked_logits", "obs" to size, "action_mask" to ActionMask56.SIZE, op = op)

        /**
         * The bytes of an ONNX file with a single step, which gives back its last input. The numbers are those of
         * the fields in `onnx.proto`.
         *
         * @param inputs their names and sizes
         */
        fun tinyNet(output: String, vararg inputs: Pair<String, Int>, op: String = "Identity"): ByteArray {
            val step = text(1, inputs.last().first) + text(2, output) + text(4, op)
            val graph = part(1, step) + text(2, "tiny") +
                inputs.map { (name, size) -> part(11, value(name, part(2, dimension(1) + dimension(size)))) }
                    .reduce(ByteArray::plus) +
                part(12, value(output))

            // The versions of the format and of the steps
            return number(1, 8) + part(7, graph) + part(8, number(2, 13))
        }

        /** Numbers of the type float, which is the first one */
        private fun value(name: String, shape: ByteArray = byteArrayOf()) =
            text(1, name) + part(2, part(1, number(1, 1) + shape))

        private fun dimension(size: Int) = part(1, number(1, size))

        private fun text(field: Int, text: String) = part(field, text.toByteArray())

        private fun part(field: Int, content: ByteArray) = varint(field shl 3 or 2) + varint(content.size) + content

        private fun number(field: Int, value: Int) = varint(field shl 3) + varint(value)

        /** Seven bits in each byte, the lowest ones first */
        private fun varint(value: Int): ByteArray = if (value < 0x80) {
            byteArrayOf(value.toByte())
        } else {
            byteArrayOf((value and 0x7f or 0x80).toByte()) + varint(value shr 7)
        }
    }
}
