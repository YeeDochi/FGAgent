package io.github.fate_grand_automata.ui.laplace

/** The user can't have what they asked for. The message is shown to them. */
class LaplaceException(message: String, cause: Exception? = null) : Exception(message, cause)
