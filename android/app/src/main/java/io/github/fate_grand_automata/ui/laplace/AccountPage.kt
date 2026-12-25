package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/** The account as the pages show it. The names are those of `App.account` in `harness/app.py`. */
class AccountPage(private val catalog: Catalog) {
    /** @param canFight whether the mock battle knows a servant */
    fun toJson(account: Account, canFight: (servant: Int) -> Boolean): JsonObject = buildJsonObject {
        put("exists", account.readAt.isNotEmpty())
        putJsonArray("servants") {
            for (servant in account.servants) {
                addJsonObject {
                    putCard(servant.number, catalog.servants[servant.number])
                    put("class", catalog.servants[servant.number]?.className.orEmpty())
                    put("level", servant.level)
                    put("max_level", servant.maxLevel)
                    put("np_level", servant.np)
                    putNumbers("skill_levels", servant.skills)
                    putNumbers("locked_skills", servant.lockedSkills)
                    putNumbers("append_skills", servant.appends)
                    put("cards", servant.cards)
                    put("simulated", canFight(servant.number))
                }
            }
        }
        putJsonArray("ces") {
            for (ce in account.craftEssences) {
                addJsonObject {
                    putCard(ce.number, catalog.craftEssences[ce.number])
                    put("copies", ce.copies)
                    put("limit_breaks", ce.limitBreaks)
                    put("level", ce.level)
                    put("mlb_copies", ce.fullCopies)
                }
            }
        }
        putJsonArray("items") {
            for (item in account.items) {
                addJsonObject {
                    put("key", item.key)
                    put("name", catalog.items[item.key].orEmpty())
                    put("count", item.count)
                }
            }
        }
        putJsonObject("materials") {
            putCounts("embers", account.materials.embers)
            putCounts("fous", account.materials.fous)
            putCounts("np_up", account.materials.npUp)
            putCounts("ce_exp", account.materials.ceExp)
        }
        putJsonObject("resources") { account.qp?.let { put("qp", it) } }
        put("updatable", account.isComplete)
        put("updated", account.readAt.values.maxOrNull())
    }

    private fun JsonObjectBuilder.putCounts(name: String, counts: Map<*, Int>) = putJsonObject(name) {
        counts.forEach { (what, count) -> put(what.toString(), count) }
    }
}

internal fun JsonObjectBuilder.putNumbers(name: String, numbers: List<Int>) = putJsonArray(name) {
    numbers.forEach { add(JsonPrimitive(it)) }
}

/** Name, stars and portrait. A card can be newer than the [catalog][Catalog]. */
private fun JsonObjectBuilder.putCard(number: Int, card: CardInfo?) {
    put("collection_no", number)
    put("name", card?.name ?: "No.$number")
    put("rarity", card?.rarity)
    put("face", card?.face)
}

/** What the pages ask for behind `api/face/` */
internal val CardInfo.face get() = picture.takeIf { it.isNotEmpty() }?.let { "$it.webp" }
