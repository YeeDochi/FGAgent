package io.github.fate_grand_automata.scripts.ai.trismegistus.v3

import ai.onnxruntime.NodeInfo
import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import io.github.fate_grand_automata.scripts.ai.trismegistus.GrowthPolicy
import java.nio.FloatBuffer

/**
 * Runs Trismegistus v3, which FGAgent exported (`python -m trismegistus.train_v3_curriculum`).
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is one, but not for this
 */
class CurriculumNet(model: ByteArray) :
    GrowthPolicy,
    AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val session = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }

    init {
        fun sizes(infos: Map<String, NodeInfo>) =
            infos.mapValues { (_, node) -> (node.info as? TensorInfo)?.shape?.takeIf { it.size == 2 }?.last() }
        val inputs = sizes(session.inputInfo)
        val outputs = sizes(session.outputInfo)
        if (inputs != INPUTS || LOGITS !in outputs) {
            session.close()
            throw IllegalArgumentException(
                "Trismegistus v3 has the inputs $INPUTS and the output $LOGITS, but this one has $inputs and $outputs",
            )
        }
    }

    override fun decide(observation: FloatArray, mask: BooleanArray): Int {
        require(mask.any { it }) { "No action is possible" }

        val logits = tensor(observation).use { obs ->
            tensor(FloatArray(mask.size) { if (mask[it]) 1f else 0f }).use { legal ->
                session.run(mapOf(OBS to obs, MASK to legal), setOf(LOGITS)).use { result ->
                    (result[0] as OnnxTensor).floatBuffer.let { out -> FloatArray(mask.size) { out[it] } }
                }
            }
        }

        // The first one if several are equal, like in Python
        return mask.indices.filter { mask[it] }.maxBy { logits[it] }
    }

    private fun tensor(numbers: FloatArray) =
        OnnxTensor.createTensor(environment, FloatBuffer.wrap(numbers), longArrayOf(1, numbers.size.toLong()))

    override fun close() = session.close()

    private companion object {
        const val OBS = "obs"
        const val MASK = "action_mask"
        const val LOGITS = "masked_logits"
        val INPUTS = mapOf(OBS to CurriculumView.OBS_SIZE.toLong(), MASK to CurriculumView.ACTIONS.toLong())
    }
}
