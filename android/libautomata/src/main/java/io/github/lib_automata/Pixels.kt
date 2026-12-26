package io.github.lib_automata

/**
 * A copy of the pixels of a [Pattern], for reading what template matching can't.
 *
 * @param data the pixels row by row. Colour images have blue, green and red for each pixel, others only the gray value.
 */
class Pixels(val width: Int, val height: Int, val data: ByteArray) {
    val channels = data.size / (width * height)

    init {
        require(channels == 1 || channels == 3) { "Expected 1 or 3 channels, got $channels" }
        require(data.size == width * height * channels) { "${data.size} bytes are not ${width}x${height}x$channels" }
    }

    operator fun get(x: Int, y: Int, channel: Int = 0) = data[(y * width + x) * channels + channel].toInt() and 0xFF
}
