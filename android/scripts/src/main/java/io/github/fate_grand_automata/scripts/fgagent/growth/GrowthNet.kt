package io.github.fate_grand_automata.scripts.fgagent.growth

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import java.nio.FloatBuffer

fun interface GrowthPolicy {
    /** @return the number of an action that [mask] allows */
    fun decide(observation: FloatArray, mask: BooleanArray): Int
}

/**
 * Trismegistus: runs a growth model that FGAgent exported (`python -m trismegistus.trismegistus`).
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is one, but not for this
 */
class GrowthNet(model: ByteArray) :
    GrowthPolicy,
    AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val session = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }

    init {
        fun size(input: String) = (session.inputInfo[input]?.info as? TensorInfo)?.shape?.lastOrNull()
        if (size(OBS) != GrowthState.OBS_SIZE.toLong() || size(MASK) != GrowthState.ACTIONS.toLong()) {
            val found = session.inputInfo.values.toString()
            session.close()
            throw IllegalArgumentException(
                "A growth model has the inputs $OBS (${GrowthState.OBS_SIZE}) and $MASK (${GrowthState.ACTIONS}), but this one has $found",
            )
        }
    }

    override fun decide(observation: FloatArray, mask: BooleanArray): Int {
        require(mask.any { it }) { "No action is possible" }

        val logits = tensor(observation).use { obs ->
            tensor(FloatArray(mask.size) { if (mask[it]) 1f else 0f }).use { legal ->
                session.run(mapOf(OBS to obs, MASK to legal)).use { result ->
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
    }
}
