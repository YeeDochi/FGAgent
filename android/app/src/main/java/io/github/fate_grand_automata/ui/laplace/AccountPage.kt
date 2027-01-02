package io.github.fate_grand_automata.ui.laplace

import io.github.fate_grand_automata.scripts.fgagent.MysticCodeBook
import io.github.fate_grand_automata.scripts.fgagent.account.Account
import io.github.fate_grand_automata.scripts.fgagent.account.AccountPart
import io.github.fate_grand_automata.scripts.fgagent.account.AccountValue
import io.github.fate_grand_automata.scripts.fgagent.account.CardInfo
import io.github.fate_grand_automata.scripts.fgagent.account.Catalog
import io.github.fate_grand_automata.scripts.fgagent.account.ServantDetails
import io.github.fate_grand_automata.util.AndroidAccountFiles
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.add
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/** The account as the pages show it. `app.js` knows the names. */
class AccountPage(private val catalog: Catalog, private val values: Set<AccountValue> = AccountValue.ALL) {
    /**
     * @param isUnreadable whether the page has to say that there is a file of the account that can't be read
     * @param changes who is new or has grown, as far as the user has not seen it yet
     */
    fun toJson(
        account: Account,
        isUnreadable: Boolean = false,
        changes: List<AndroidAccountFiles.SeenChange> = emptyList(),
    ): JsonObject = buildJsonObject {
        putJsonArray("changes") {
            for (change in changes) {
                addJsonObject {
                    putInfo(change.number, catalog.servants[change.number])
                    putJsonArray("steps") {
                        for (step in change.steps) {
                            addJsonObject {
                                put("kind", step.kind)
                                put("before", step.before)
                                put("now", step.now)
                            }
                        }
                    }
                }
            }
        }
        put("exists", account.readAt.isNotEmpty())
        put("unreadable", isUnreadable)
        putJsonArray("servants") {
            for (servant in account.servants) {
                addJsonObject {
                    putInfo(servant.number, catalog.servants[servant.number])
                    put("level", servant.level)
                    put("max_level", servant.maxLevel)
                    put("np_level", servant.np)
                    putNumbers("skill_levels", servant.skills)
                    putNumbers("locked_skills", servant.lockedSkills)
                    putNumbers("append_skills", servant.appends)
                    put("cards", servant.cards)
                    putNames("unread", servant.unread)
                    servant.details?.let { putDetails(it) }
                    putJsonArray("others") {
                        for (other in servant.others) {
                            addJsonObject {
                                put("level", other.level)
                                put("np_level", other.np)
                                putNumbers("skill_levels", other.skills)
                            }
                        }
                    }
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
        putJsonArray("mystic_codes") {
            MysticCodeBook.PRIORITY.filter {
                it in account.mysticCodes
            }.forEach { add(MysticCodeBook.NAMES.getValue(it)) }
        }
        putJsonArray("unclear") {
            for (card in account.unclear) {
                addJsonObject {
                    put("part", PARTS.entries.first { it.value == card.part }.key)
                    put("guess", card.guess)
                    putInfo(card.guess, catalog.cards(card.part)[card.guess])
                    put("known", card.isKnown)
                    put("look", card.picture.takeIf { it.isNotEmpty() }?.let { "$it.bmp" })
                    put("cards", card.cards)
                    put("level", card.level)
                    put("max_level", card.maxLevel)
                    put("np_level", card.np)
                    card.skills?.let { putNumbers("skill_levels", it) }
                    card.appends?.let { putNumbers("append_skills", it) }
                    put("limit_breaks", card.limitBreaks)
                }
            }
        }
        putNames("left_out", AccountValue.inLists + AccountValue.inDetails - AccountValue.CommandCodes - values)
        put("updatable", account.isComplete(values))
        put("updated", account.readAt.values.maxOrNull())
    }

    /** All that a card can be, for the user to choose from */
    fun everyCard(part: AccountPart) = buildJsonObject {
        putJsonArray("cards") {
            catalog.cards(part).forEach { (number, card) -> addJsonObject { putInfo(number, card) } }
        }
    }

    private fun JsonObjectBuilder.putDetails(details: ServantDetails) {
        if (AccountValue.Fous !in details.unread) {
            put("fou_hp", details.fouHp)
            put("fou_atk", details.fouAtk)
        }
        if (AccountValue.RankUps !in details.unread) {
            putNumbers("skill_upgrades", details.skillUpgrades)
            put("np_upgrades", details.npUpgrades)
        }
        if (AccountValue.CommandCodes in details.unread) return
        putJsonArray("command_codes") {
            details.codes.forEach { code ->
                add(JsonPrimitive(if (code == 0) "" else catalog.commandCodes[code] ?: "No.$code"))
            }
        }
    }

    /** As they are called above. The page only shows the command codes. */
    private fun JsonObjectBuilder.putNames(name: String, values: Set<AccountValue>) {
        if (values.isEmpty()) return
        putJsonArray(name) {
            if (AccountValue.NpLevels in values) add(JsonPrimitive("np_level"))
            if (AccountValue.Skills in values) add(JsonPrimitive("skill_levels"))
            if (AccountValue.AppendSkills in values) add(JsonPrimitive("append_skills"))
            if (AccountValue.Fous in values) add(JsonPrimitive("fous"))
            if (AccountValue.RankUps in values) add(JsonPrimitive("upgrades"))
        }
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

/** The same with the class of a servant */
private fun JsonObjectBuilder.putInfo(number: Int, card: CardInfo?) {
    putCard(number, card)
    put("class", card?.className.orEmpty())
}

/** What the pages ask for behind `api/face/` */
internal val CardInfo.face get() = picture.takeIf { it.isNotEmpty() }?.let { "$it.webp" }
