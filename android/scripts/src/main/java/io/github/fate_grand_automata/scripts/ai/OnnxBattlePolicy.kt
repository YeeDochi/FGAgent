package io.github.fate_grand_automata.scripts.ai

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import java.io.File
import java.io.InputStream
import java.nio.FloatBuffer
import kotlin.math.exp

/**
 * Runs a battle model that FGAgent exported (`python -m laplace.export_onnx`).
 *
 * This module only knows the Java API of ONNX Runtime. The native part comes from `app` on Android, and from the
 * desktop build of the same version in unit tests.
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is one, but not for these inputs
 */
class OnnxBattlePolicy(model: ByteArray) :
    PolicyInference,
    AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()

    private val session = OrtSession.SessionOptions().use { options ->
        // The model is so small that handing work to other threads takes longer than doing it
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }

    override val obsSize: Int

    init {
        try {
            val obsShape = (session.inputInfo[OBS]?.info as? TensorInfo)?.shape
            val dim = obsShape?.lastOrNull()?.toInt()
            require(dim == ObsBuilder338.SIZE || dim == ObsBuilder1611.SIZE) {
                "The model needs an input '$OBS' of ${ObsBuilder338.SIZE} or ${ObsBuilder1611.SIZE} numbers, " +
                    "but it has ${session.inputInfo.values}"
            }
            obsSize = dim
            requireInput(MASK, ActionMask56.SIZE)
            require(LOGITS in session.outputNames) { "The model has no output '$LOGITS', only ${session.outputNames}" }
        } catch (e: IllegalArgumentException) {
            session.close()
            throw e
        }
    }

    private fun requireInput(name: String, size: Int) {
        val shape = (session.inputInfo[name]?.info as? TensorInfo)?.shape

        require(shape != null && shape.last() == size.toLong()) {
            "The model needs an input '$name' of $size numbers, but it has ${session.inputInfo.values}"
        }
    }

    override fun selectAction(obs338: FloatArray, mask56: BooleanArray): PolicyResult {
        require(obs338.size == obsSize && mask56.size == ActionMask56.SIZE) {
            "${obs338.size} inputs (expected $obsSize) and ${mask56.size} actions"
        }
        val legal = mask56.indices.filter { mask56[it] }
        require(legal.isNotEmpty()) { "No action is legal" }

        val start = System.nanoTime()
        val logits = run(obs338, FloatArray(mask56.size) { if (mask56[it]) 1f else 0f })
        val latencyMs = (System.nanoTime() - start) / 1e6

        // The first one if several are equal, like in Python
        val best = legal.maxBy { logits[it] }
        val confidence = 1 / legal.sumOf { exp(logits[it].toDouble() - logits[best]) }

        return PolicyResult(best, confidence.toFloat(), latencyMs)
    }

    private fun run(obs: FloatArray, mask: FloatArray): FloatArray = tensor(obs).use { obsTensor ->
        tensor(mask).use { maskTensor ->
            session.run(mapOf(OBS to obsTensor, MASK to maskTensor), setOf(LOGITS)).use { result ->
                val logits = (result[0] as OnnxTensor).floatBuffer
                FloatArray(logits.remaining()).also { logits.get(it) }
            }
        }
    }

    private fun tensor(values: FloatArray) =
        OnnxTensor.createTensor(environment, FloatBuffer.wrap(values), longArrayOf(1, values.size.toLong()))

    override fun close() = session.close()

    companion object {
        /** Default bundled model in the assets of the app (token_v1 1611-dim Attention). */
        const val BUNDLED_MODEL = "ai/fgo_sim_token_v1_best.onnx"

        /** Legacy 338-dim MLP model kept for fallback and 338-dim parity tests. */
        const val BUNDLED_V9_MODEL = "ai/fgo_sim_ppo_v9_best.onnx"

        private const val OBS = "obs"
        private const val MASK = "action_mask"
        private const val LOGITS = "masked_logits"

        /**
         * The model that the user picked, or else the one that comes with the app.
         *
         * A picked file that can't be used is an error. Playing on with another model would only hide that.
         *
         * @param userModel path of an `.onnx` file on the device. For a `content://` address, read its bytes and use the
         * constructor instead.
         * @param openAsset `context.assets::open`
         */
        fun load(userModel: String?, openAsset: (String) -> InputStream): OnnxBattlePolicy {
            val model = if (userModel.isNullOrBlank()) {
                openAsset(BUNDLED_MODEL).use { it.readBytes() }
            } else {
                File(userModel).readBytes()
            }

            return OnnxBattlePolicy(model)
        }
    }
}
