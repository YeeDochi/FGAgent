package io.github.fate_grand_automata.scripts.ai.laplace.v2

import ai.onnxruntime.OnnxJavaType
import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import java.nio.ByteBuffer
import java.nio.FloatBuffer
import java.nio.IntBuffer

/** What goes in. The names are those of the model, and all arrays are flat. */
class GdnInput {
    val global = FloatArray(GLOBALS)
    val numbers = FloatArray(UNITS * NUMBERS)
    val classes = IntArray(UNITS)
    val attributes = IntArray(UNITS)
    val exists = BooleanArray(UNITS)

    /** Rows of the skills and the Noble Phantasm of each unit */
    val effects = IntArray(UNITS * EFFECTS)
    val buffs = IntArray(FIGHTERS * BUFFS)
    val amounts = FloatArray(FIGHTERS * BUFFS * AMOUNTS)
    val marks = IntArray(FIGHTERS * BUFFS * MARKS)
    val who = IntArray(ALLIES)
    val master = IntArray(SKILLS)
    val owner = IntArray(HAND)
    val color = IntArray(HAND)
    val npColor = IntArray(SKILLS)
    val card = FloatArray(HAND * 2)

    /** Rows of the Command Codes. The table of the model has none, so they stay 0. */
    val codes = IntArray(HAND * 2)

    companion object {
        const val GLOBALS = 25

        /** Three in front, six enemies, three in the reserve, and six enemies of each of the next two waves */
        const val UNITS = 24

        /** Those of this wave */
        const val FIGHTERS = 12
        const val ALLIES = 6
        const val NUMBERS = 33
        const val SKILLS = 3
        const val EFFECTS = SKILLS + 1
        const val BUFFS = 16
        const val AMOUNTS = 3
        const val MARKS = 4
        const val HAND = 5
    }
}

/**
 * @param logits for each action, see [GdnActions]
 * @param win the logit of how likely that is
 * @param memory for the next question of this battle
 */
class GdnAnswer(val logits: FloatArray, val win: Float, val memory: FloatArray)

/**
 * Laplace v2: it remembers what it has seen of the battle.
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is one, but not for these inputs
 */
class GdnNet(model: ByteArray) : AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val session = OrtSession.SessionOptions().use { options ->
        // The model is so small that handing work to other threads takes longer than doing it
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }

    init {
        try {
            val sizes = session.inputInfo.mapValues { (_, input) -> (input.info as? TensorInfo)?.shape?.toList() }
            require(sizes == SHAPES && session.outputNames.containsAll(OUTPUTS)) {
                "The model needs the inputs $SHAPES and the outputs $OUTPUTS, but it has $sizes and ${session.outputNames}"
            }
        } catch (e: IllegalArgumentException) {
            session.close()
            throw e
        }
    }

    /** @param memory that of the last answer, or [FloatArray] of [MEMORY] zeros when a battle begins */
    fun ask(input: GdnInput, memory: FloatArray): GdnAnswer {
        val tensors = LinkedHashMap<String, OnnxTensor>()
        fun put(name: String, make: (LongArray) -> OnnxTensor) =
            tensors.put(name, make(SHAPES.getValue(name).toLongArray()))
        fun put(name: String, data: FloatArray) =
            put(name) { OnnxTensor.createTensor(environment, FloatBuffer.wrap(data), it) }
        fun put(name: String, data: IntArray) =
            put(name) { OnnxTensor.createTensor(environment, IntBuffer.wrap(data), it) }
        try {
            put("global", input.global)
            put("unit_numbers", input.numbers)
            put("unit_class", input.classes)
            put("unit_attribute", input.attributes)
            put("unit_exists") { shape ->
                val bytes = ByteBuffer.wrap(ByteArray(input.exists.size) { if (input.exists[it]) 1 else 0 })
                OnnxTensor.createTensor(environment, bytes, shape, OnnxJavaType.BOOL)
            }
            put("unit_effects", input.effects)
            put("buffs", input.buffs)
            put("buff_amount", input.amounts)
            put("buff_marks", input.marks)
            put("who", input.who)
            put("master", input.master)
            put("owner", input.owner)
            put("color", input.color)
            put("np_color", input.npColor)
            put("card", input.card)
            put("codes", input.codes)
            put("state_in", memory)

            return session.run(tensors, OUTPUTS).use { result ->
                fun read(name: String) = (result[name].get() as OnnxTensor).floatBuffer.run {
                    FloatArray(remaining()).also { get(it) }
                }
                GdnAnswer(read("logits"), win = read("value")[0], read("state_out"))
            }
        } finally {
            tensors.values.forEach { it.close() }
        }
    }

    override fun close() = session.close()

    companion object {
        private const val HEADS = 4
        private const val HEAD = 32
        const val MEMORY = HEADS * HEAD * HEAD

        private val OUTPUTS = setOf("logits", "value", "state_out")
        private val SHAPES = with(GdnInput) {
            fun shape(vararg sizes: Int) = listOf(1L) + sizes.map { it.toLong() }

            mapOf(
                "global" to shape(GLOBALS),
                "unit_numbers" to shape(UNITS, NUMBERS),
                "unit_class" to shape(UNITS),
                "unit_attribute" to shape(UNITS),
                "unit_exists" to shape(UNITS),
                "unit_effects" to shape(UNITS, EFFECTS),
                "buffs" to shape(FIGHTERS, BUFFS),
                "buff_amount" to shape(FIGHTERS, BUFFS, AMOUNTS),
                "buff_marks" to shape(FIGHTERS, BUFFS, MARKS),
                "who" to shape(ALLIES),
                "master" to shape(SKILLS),
                "owner" to shape(HAND),
                "color" to shape(HAND),
                "np_color" to shape(SKILLS),
                "card" to shape(HAND, 2),
                "codes" to shape(HAND, 2),
                "state_in" to shape(HEADS, HEAD, HEAD),
            )
        }
    }
}
