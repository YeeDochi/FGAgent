package io.github.fate_grand_automata.scripts.ai.sheba.v2

import ai.onnxruntime.NodeInfo
import ai.onnxruntime.OnnxJavaType
import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo

/** The inputs of [ShebaNet] by their names: arrays of numbers or flags, one row for each servant, Craft Essence or Mystic Code */
typealias ShebaInputs = Map<String, Any>

/**
 * The rows that the model has picked.
 *
 * @param servants by place in the party, the front line first
 * @param craftEssences for the own ones of them, in the same order
 * @param win what the model expects of this party, 0 to 1
 */
class ShebaPicks(val servants: List<Int>, val craftEssences: List<Int>, val mysticCode: Int, val win: Float)

/**
 * Sheba v2: picks a whole party at once. It never picks anybody twice, or more than the party may cost, and takes exactly one friend.
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is another one
 */
class ShebaNet(model: ByteArray) : AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val session = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }

    init {
        val inputs = session.inputInfo.shapes()
        val outputs = session.outputInfo.shapes()
        if (inputs != INPUTS || outputs != OUTPUTS) {
            session.close()
            throw IllegalArgumentException("This is no Sheba v2: it makes $outputs of $inputs")
        }
    }

    fun pick(inputs: ShebaInputs): ShebaPicks {
        val tensors = mutableMapOf<String, OnnxTensor>()
        try {
            inputs.forEach { (name, rows) -> tensors[name] = OnnxTensor.createTensor(environment, rows) }

            return session.run(tensors).use { result ->
                fun picks(name: String) = (result.get(name).get().value as LongArray).map { it.toInt() }

                ShebaPicks(
                    picks("svt_picks"),
                    picks("ce_picks"),
                    picks("mc_pick").single(),
                    (result.get("win_score").get().value as FloatArray).single(),
                )
            }
        } finally {
            tensors.values.forEach { it.close() }
        }
    }

    override fun close() = session.close()

    private companion object {
        /** How many there are of these changes from one question to the next. */
        const val ANY = -1L

        val INPUTS = mapOf(
            "stage" to (OnnxJavaType.FLOAT to listOf(36L)),
            "svt_feats" to (OnnxJavaType.FLOAT to listOf(ANY, 24L)),
            "svt_cno" to (OnnxJavaType.INT64 to listOf(ANY)),
            "svt_cost" to (OnnxJavaType.INT64 to listOf(ANY)),
            "svt_is_friend" to (OnnxJavaType.BOOL to listOf(ANY)),
            "svt_is_empty" to (OnnxJavaType.BOOL to listOf(ANY)),
            "ce_feats" to (OnnxJavaType.FLOAT to listOf(ANY, 10L)),
            "ce_cost" to (OnnxJavaType.INT64 to listOf(ANY)),
            "ce_is_empty" to (OnnxJavaType.BOOL to listOf(ANY)),
            "mc_feats" to (OnnxJavaType.FLOAT to listOf(ANY, 8L)),
            "mc_ids" to (OnnxJavaType.INT64 to listOf(ANY)),
            "cost_limit" to (OnnxJavaType.INT64 to listOf(1L)),
            "places" to (OnnxJavaType.INT64 to listOf(1L)),
            "friend_allowed" to (OnnxJavaType.BOOL to listOf(1L)),
        )

        val OUTPUTS = mapOf(
            "svt_picks" to (OnnxJavaType.INT64 to listOf(6L)),
            "ce_picks" to (OnnxJavaType.INT64 to listOf(5L)),
            "mc_pick" to (OnnxJavaType.INT64 to listOf(1L)),
            "win_score" to (OnnxJavaType.FLOAT to listOf(1L)),
            "cost_used" to (OnnxJavaType.INT64 to listOf(1L)),
        )

        fun Map<String, NodeInfo>.shapes() =
            mapValues { (_, node) -> (node.info as? TensorInfo)?.let { it.type to it.shape.toList() } }
    }
}
