package io.github.fate_grand_automata.scripts.ai

import ai.onnxruntime.OrtEnvironment
import io.github.fate_grand_automata.scripts.ai.laplace.ActionMask56
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder1611
import io.github.fate_grand_automata.scripts.ai.laplace.ObsBuilder338
import io.github.fate_grand_automata.scripts.ai.sheba.DeckEncoder
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthState
import io.github.fate_grand_automata.scripts.contract.CheckedModels
import io.github.fate_grand_automata.scripts.contract.FakeModels
import io.github.fate_grand_automata.scripts.contract.NextQuestion
import io.github.fate_grand_automata.scripts.contract.PartyQuestion
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.decks.StoryFriend
import io.mockk.every
import io.mockk.mockk
import org.junit.jupiter.api.io.TempDir
import java.io.File
import java.io.FileNotFoundException
import kotlin.test.Test
import kotlin.test.assertContains
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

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

    /** The other models of the app, as they are */
    private val real = BundledModel.entries.map { it.path }.filter { it !in good }

    /** What each of them could have become in a training with other numbers */
    private val wrong = mapOf(
        NetFiles.BATTLE to battleNet(ObsBuilder1611.SIZE + 1),
        NetFiles.PARTIES to tinyNet("out", "x" to DeckEncoder.SIZE + 1),
        NetFiles.GROWTH to tinyNet("out", "obs" to GrowthState.OBS_SIZE + 1, "action_mask" to GrowthState.ACTIONS),
    )

    private fun opener(nets: Map<String, ByteArray>) = { path: String ->
        nets[path]?.inputStream()
            ?: if (path in real ||
                path.endsWith(".json")
            ) {
                File(ASSETS, path).inputStream()
            } else {
                throw FileNotFoundException(path)
            }
    }

    private fun file(model: ByteArray) = File(phone, "file").apply { writeBytes(model) }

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
                AiModel.Battle to listOf("token_v1", "v9", "v2_gdn"),
                AiModel.Parties to listOf("deck_net", "v2"),
                AiModel.Growth to listOf("mlp_v2", "v3"),
            ),
            AiModel.entries.associateWith { kind -> BundledModel.of(kind).map { it.key } },
        )
    }

    /** The three of now, but with other inputs. The app has never heard of them. */
    private class NewFormat(override val kind: AiModel) : ModelFormat {
        val input = "new_$kind"
        val bundled = BundledModel("new", "ai/$input.onnx", this)
        val net = tinyNet("out", input to 7)
        val fakes = FakeModels()

        override fun open(model: ByteArray): AutoCloseable {
            val session = OrtEnvironment.getEnvironment().createSession(model)
            if (input !in session.inputNames) {
                session.close()
                throw IllegalArgumentException("Another model")
            }

            return session
        }

        override fun check(files: ModelFiles) = files.open(this, ::open).close()

        /** How often something of this one was made ready for a run */
        var prepared = 0

        override fun slot(parts: ModelParts): ModelSlot = object : BattleModel, PartyModel, GrowthModel {
            override fun prepare() {
                prepared++
                check(parts.nets)
                assertEquals("a table", parts.nets.asset("ai/table").reader().readText())
            }

            override fun begin() = fakes.begin()
            override fun act(state: AiBattleState, legal: List<AiAction>) = fakes.act(state, legal)
            override fun lookFor(question: PartyQuestion) = fakes.lookFor(question)
            override fun party(question: PartyQuestion) = fakes.party(question)
            override fun next(question: NextQuestion) = fakes.next(question)
            override fun close() {}
        }
    }

    private val newFormats = AiModel.entries.map(::NewFormat)
    private val withNew =
        good + newFormats.associate { it.bundled.path to it.net } + ("ai/table" to "a table".toByteArray())

    private fun newNets(chosen: AiModel?, own: AiModel? = null) = NetFiles(
        opener(withNew),
        own = { kind ->
            newFormats.find { kind == own && it.kind == kind }?.let { File(phone, "own").apply { writeBytes(it.net) } }
        },
        chosen = { kind -> newFormats.find { kind == chosen && it.kind == kind }?.bundled ?: BundledModel.usual(kind) },
        models = BundledModel.entries + newFormats.map { it.bundled },
        formats = ModelFormat.ALL + newFormats,
    )

    /** As a model of the app and as a file of the user. The other two go on as they are. */
    @Test
    fun `a model with other inputs can take the place of any of the three`() {
        for (new in newFormats) {
            for (nets in listOf(newNets(chosen = new.kind), newNets(chosen = null, own = new.kind))) {
                prepare(nets)
                for (kind in AiModel.entries) {
                    assertEquals(if (kind == new.kind) new else BundledModel.usual(kind).format, nets.formatOf(kind))
                }
                // Trismegistus still asks the Sheba that it knows
                nets.openDeckNet().close()
                nets.openPolicy().close()
                nets.openGrowthNet().close()
            }
            assertEquals(2, new.prepared)
        }
    }

    @Test
    fun `the questions go to the model with other inputs`() {
        val files = mockk<AiFiles> { every { tables } returns TABLES }
        val state = mockk<AiBattleState>()
        val friend = StoryFriend(1, 90)
        val party = PartyQuestion(
            Account(),
            battle = null,
            current = null,
            mayChange = false,
            wasLost = false,
            friends = listOf(friend),
        )
        val next = mockk<NextQuestion>()
        val action = AiAction.CommandCard(0)

        for (new in newFormats) {
            CurrentModels(newNets(chosen = new.kind), files, decks = mockk(), accounts = mockk()).use {
                it.prepare()
                when (new.kind) {
                    AiModel.Battle -> {
                        it.begin()
                        assertEquals(action, it.act(state, listOf(action)).action)
                        assertEquals(listOf(0), new.fakes.begun)
                        assertEquals(listOf<Any>(state), new.fakes.asked)
                    }

                    AiModel.Parties -> {
                        it.lookFor(party)
                        assertEquals(friend, it.party(party)?.friend)
                        assertEquals(listOf<Any>(party, party), new.fakes.asked)
                    }

                    AiModel.Growth -> {
                        it.next(next)
                        assertEquals(listOf<Any>(next), new.fakes.asked)
                    }
                }
            }
        }
    }

    /** What is no ONNX file at all for the others can still be one for a new format. */
    @Test
    fun `a file that only a new format can read`() {
        val packed = object : ModelFormat {
            override val kind = AiModel.Battle
            override fun open(model: ByteArray) = AutoCloseable { }.also { require(String(model) == "packed") }
            override fun check(files: ModelFiles) = files.open(this, ::open).close()
            override fun slot(parts: ModelParts) = mockk<BattleModel>()
        }
        val formats = ModelFormat.ALL + packed

        assertEquals(AiModel.Battle, NetFiles.kindOf(file("packed".toByteArray()), formats, opener(good)))
        val nets = NetFiles(opener(good), own = { file("packed".toByteArray()) }, formats = formats)
        assertEquals(packed, nets.formatOf(AiModel.Battle))

        // It has been deleted during a run, and the app has none of these
        val without = NetFiles(opener(good), problem = { path, model -> "$path $model" }, formats = formats)
        val problem = assertFailsWith<BattleSetupException> { without.open(packed, packed::open) }
        assertEquals(" ${AiModel.Battle}", problem.message)
    }

    @Test
    fun `a file with other inputs is known, and has to work too`() {
        for (new in newFormats) {
            assertEquals(new.kind, NetFiles.kindOf(file(new.net), ModelFormat.ALL + newFormats, opener(good)))
            assertFailsWith<IllegalArgumentException> { NetFiles.kindOf(file(new.net), open = opener(good)) }

            val models = BundledModel.entries + new.bundled
            checkModels(TABLES, models, opener(withNew))
            val broken = withNew + (new.bundled.path to good.getValue(NetFiles.PARTIES))
            assertFailsWith<BattleSetupException> { checkModels(TABLES, models, opener(broken)) }
        }
    }

    /** With more than one that it could be, it still says whose file it is. */
    @Test
    fun `a broken file where there are several formats`() {
        val nets = NetFiles(
            opener(withNew),
            own = { kind -> File(phone, "own").apply { writeText("not a model") }.takeIf { kind == AiModel.Parties } },
            problem = { path, model -> "$path $model" },
            formats = ModelFormat.ALL + newFormats,
        )

        val problem = assertFailsWith<BattleSetupException> { prepare(nets) }
        assertEquals("${NetFiles.PARTIES} ${AiModel.Parties}", problem.message)
    }

    @Test
    fun `every format is one that the app knows, and plays in its place`() {
        assertTrue(ModelFormat.ALL.containsAll(BundledModel.entries.map { it.format }))
        val parts = ModelParts(mockk(), mockk(), mockk(), mockk())
        for (format in ModelFormat.ALL) {
            val slot = format.slot(parts)
            val isRight = when (format.kind) {
                AiModel.Battle -> slot is BattleModel
                AiModel.Parties -> slot is PartyModel
                AiModel.Growth -> slot is GrowthModel
            }
            assertTrue(isRight, "$format")
        }
    }

    /** Even if nobody has chosen it yet */
    @Test
    fun `new game data has to work with each model of the app`() {
        val broken = good + (BundledModel.LaplaceV9.path to battleNet(ObsBuilder338.SIZE + 1))

        assertFailsWith<BattleSetupException> { checkModels(TABLES, open = opener(broken)) }
    }

    @Test
    fun `which model the user has picked`() {
        fun kindOf(model: ByteArray) = NetFiles.kindOf(file(model), open = opener(good))

        assertEquals(AiModel.Battle, kindOf(battleNet(ObsBuilder338.SIZE)))
        assertEquals(AiModel.Battle, kindOf(battleNet(ObsBuilder1611.SIZE)))
        assertEquals(AiModel.Parties, kindOf(good.getValue(NetFiles.PARTIES)))
        assertEquals(AiModel.Growth, kindOf(good.getValue(NetFiles.GROWTH)))
        // The last one takes in what it should, but has too few answers
        for (other in wrong.values + "not a model".toByteArray() + battleNet(ObsBuilder338.SIZE, op = MEAN)) {
            assertFailsWith<Exception> { kindOf(other) }
        }
    }

    @Test
    fun `new game data has to work with the models`() {
        checkModels(TABLES, open = opener(good))

        for ((path, net) in wrong) {
            assertFailsWith<BattleSetupException>(path) { checkModels(TABLES, open = opener(good + (path to net))) }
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
            assertFailsWith<IndexOutOfBoundsException>(path) {
                checkModels(TABLES, open = opener(good + (path to net)))
            }
        }
    }

    @Test
    fun `tables for another model`() {
        val others = ServantTables.parse(JSON.replaceFirst("\"obs_dim\":338", "\"obs_dim\":339"))

        assertFailsWith<IllegalArgumentException> { checkModels(others, open = opener(good)) }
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
