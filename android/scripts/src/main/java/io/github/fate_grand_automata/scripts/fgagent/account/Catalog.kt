package io.github.fate_grand_automata.scripts.fgagent.account

import io.github.fate_grand_automata.scripts.fgagent.FaceBook
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * A servant, a Craft Essence, or an ember or Fou.
 *
 * @param number the collection number, `0` for embers and Fous
 * @param className in small letters, only of servants
 * @param picture its file without the ending
 * @param isBond a Craft Essence that a servant gives at bond level 10
 */
class CardInfo(
    val number: Int,
    val name: String,
    val rarity: Int,
    val className: String = "",
    val picture: String = "",
    val kind: Kind = Kind.Card,
    val isBond: Boolean = false,
) {
    enum class Kind { Card, Ember, Fou }

    override fun toString() = name
}

/**
 * Everything that an account can have, with the names of the Korean server. `python -m harness.port_account assets` in
 * FGAgent makes the file.
 */
class Catalog(
    val servants: Map<Int, CardInfo>,
    val craftEssences: Map<Int, CardInfo>,
    val materials: List<CardInfo>,
    /** File name -> name, in the order of the game */
    val items: Map<String, String>,
    /** Collection number -> name */
    val commandCodes: Map<Int, String> = emptyMap(),
) {
    /** With what only [more] has. All that is in here keeps its place, which is how `faces/ces.bin` counts. */
    operator fun plus(more: Catalog) = Catalog(
        servants = servants + more.servants.minus(servants.keys),
        craftEssences = craftEssences + more.craftEssences.minus(craftEssences.keys),
        materials = materials + more.materials.filter { new -> materials.none { it.name == new.name } },
        items = items + more.items.minus(items.keys),
        commandCodes = commandCodes + more.commandCodes.minus(commandCodes.keys),
    )

    /** From 1, as in `faces/ces.bin`. `null` = there is no such Craft Essence */
    fun placeOf(craftEssence: Int) = (craftEssences.keys.indexOf(craftEssence) + 1).takeIf { it > 0 }

    companion object {
        /** @param codes the names of the command codes, which `python -m harness.port_codes` writes */
        fun parse(text: String, codes: String = "{}"): Catalog {
            val json = Json.parseToJsonElement(text).jsonObject
            fun <T> rows(name: String, read: (JsonArray) -> T) =
                json.getValue(name).jsonArray.map { read(it.jsonArray) }
            fun JsonArray.text(i: Int) = get(i).jsonPrimitive.content
            fun JsonArray.number(i: Int) = get(i).jsonPrimitive.int

            return Catalog(
                servants = rows("servants") {
                    CardInfo(it.number(0), it.text(1), it.number(3), className = it.text(2), picture = it.text(4))
                }.associateBy { it.number },
                craftEssences = rows("ces") {
                    CardInfo(it.number(0), it.text(1), it.number(2), picture = it.text(3), isBond = it.number(4) == 1)
                }.associateBy { it.number },
                materials = rows("materials") {
                    val kind = if (it.text(1) == "fou") CardInfo.Kind.Fou else CardInfo.Kind.Ember
                    CardInfo(0, it.text(0), it.number(2), kind = kind)
                },
                items = rows("items") { it.text(0) to it.text(1) }.toMap(),
                commandCodes = Json.parseToJsonElement(codes).jsonObject.entries
                    .associate { (number, name) -> number.toInt() to name.jsonPrimitive.content },
            )
        }
    }
}

/** Portraits, and what each of them shows */
class CardBook(internal val faces: FaceBook, internal val cardOf: (number: Int) -> CardInfo?)
