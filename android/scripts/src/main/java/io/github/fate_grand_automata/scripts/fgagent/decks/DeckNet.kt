package io.github.fate_grand_automata.scripts.fgagent.decks

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import ai.onnxruntime.TensorInfo
import java.nio.FloatBuffer

/**
 * What the party model expects of a party. It has learned this from battles in the simulator, and none are played here.
 *
 * @param win chance to win, 0..1
 * @param strength 0..1, also tells parties apart that win equally often. It has the wins, the speed and who survives in it,
 * and how far a lost battle got.
 */
data class DeckForecast(val win: Float, val strength: Float)

fun interface DeckRating {
    fun rate(parties: List<FloatArray>): List<DeckForecast>
}

/**
 * Sheba: runs a party model that FGAgent exported.
 *
 * @throws ai.onnxruntime.OrtException if [model] isn't an ONNX model
 * @throws IllegalArgumentException if it is one, but not for parties
 */
class DeckNet(model: ByteArray) :
    DeckRating,
    AutoCloseable {
    private val environment = OrtEnvironment.getEnvironment()
    private val session = OrtSession.SessionOptions().use { options ->
        options.setIntraOpNumThreads(1)
        environment.createSession(model, options)
    }
    private val input = session.inputNames.first()

    init {
        val shape = (session.inputInfo.getValue(input).info as? TensorInfo)?.shape
        if (session.inputNames.size != 1 || shape?.lastOrNull() != DeckEncoder.SIZE.toLong()) {
            val found = session.inputInfo.values.toString()
            session.close()
            throw IllegalArgumentException(
                "A party model has one input of ${DeckEncoder.SIZE} numbers, but this one has $found",
            )
        }
    }

    override fun rate(parties: List<FloatArray>): List<DeckForecast> {
        if (parties.isEmpty()) return emptyList()
        val numbers = FloatBuffer.allocate(parties.size * DeckEncoder.SIZE)
        parties.forEach(numbers::put)
        numbers.rewind()

        return OnnxTensor.createTensor(
            environment,
            numbers,
            longArrayOf(parties.size.toLong(), DeckEncoder.SIZE.toLong()),
        ).use { tensor ->
            session.run(mapOf(input to tensor)).use { result ->
                val out = (result[0] as OnnxTensor).floatBuffer
                List(parties.size) { DeckForecast(win = out[2 * it], strength = out[2 * it + 1]) }
            }
        }
    }

    override fun close() = session.close()
}
