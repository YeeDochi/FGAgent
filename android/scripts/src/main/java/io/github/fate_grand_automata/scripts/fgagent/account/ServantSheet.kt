package io.github.fate_grand_automata.scripts.fgagent.account

/** What the details of one servant have shown so far, while they are scrolled from the top to the bottom */
class ServantSheet {
    var head: DetailReader.Head? = null
    var codes: List<Int> = emptyList()
    private val own = mutableMapOf<Int, DetailReader.Skill>()
    private val appends = mutableMapOf<Int, Int>()
    private var np: Int? = null
    private var isBelowTitle = false

    fun add(page: DetailReader.Page) {
        for (skill in page.skills) {
            val level = skill.level ?: continue
            if (skill.isOwn) {
                if (skill.number <= SKILLS) own.getOrPut(skill.number) { skill }
            } else if (isBelowTitle || page.appendsFrom?.let { skill.y > it } == true) {
                // The class skills above the title are green too
                appends.getOrPut(skill.number) { level }
            }
        }
        if (page.appendsFrom != null) isBelowTitle = true
        np = np ?: page.np
    }

    /** As the game shows them, 0 = not unlocked yet. `null` if one is missing */
    private val skills: List<Int>? get() = (1..SKILLS).map { own[it]?.level ?: return null }
    private val appendLevels: List<Int>? get() = (1..APPENDS).map { appends[it] ?: return null }

    /** Whether there is nothing more to scroll for. The command codes are further down than all the rest. */
    fun isComplete(values: Set<AccountValue>) = AccountValue.CommandCodes !in values &&
        (np != null || AccountValue.NpLevels !in values) &&
        (skills != null || (AccountValue.Skills !in values && AccountValue.RankUps !in values)) &&
        (appendLevels != null || AccountValue.AppendSkills !in values)

    /** @param before the same servant until now. @param values what is needed. @return `null` if not all of it could be read */
    fun servant(
        number: Int,
        level: Int,
        maxLevel: Int,
        before: OwnedServant? = null,
        values: Set<AccountValue> = AccountValue.ALL,
    ): OwnedServant? {
        val top = head
        if (top == null && (AccountValue.Fous in values || AccountValue.RankUps in values)) return null
        val upgrades = (1..SKILLS).map { own[it]?.upgrades }
        // The top says how many there are
        if (AccountValue.RankUps in values && upgrades.sumOf { it ?: return null } != top?.doneSkills) return null
        val details = ServantDetails(
            top?.fouHp ?: 0,
            top?.fouAtk ?: 0,
            upgrades.map { it ?: 0 },
            top?.doneNp ?: 0,
            codes,
        )

        return OwnedServant(
            number,
            level,
            maxLevel,
            np ?: if (AccountValue.NpLevels in values) return null else 1,
            appends = appendLevels ?: if (AccountValue.AppendSkills in values) return null else List(APPENDS) { 0 },
            details = details.keeping(before?.details, values),
        ).withSkills(
            skills ?: if (AccountValue.Skills in
                values
            ) {
                return null
            } else {
                List(SKILLS) { 1 }
            },
        ).keeping(before, values)
    }

    /** What [servant] is `null` for, for the log */
    fun missing(values: Set<AccountValue>): List<String> {
        val top = head
        val upgrades = (1..SKILLS).map { own[it]?.upgrades }

        return listOfNotNull(
            "위쪽".takeIf { top == null },
            "스킬 ${(1..SKILLS).filter { own[it]?.level == null }}".takeIf {
                skills == null &&
                    AccountValue.Skills in values
            },
            "강화 표시 $upgrades, 위쪽에는 ${top?.doneSkills}".takeIf {
                AccountValue.RankUps in values && top != null &&
                    (null in upgrades || upgrades.sumOf { it ?: 0 } != top.doneSkills)
            },
            "보구".takeIf { np == null && AccountValue.NpLevels in values },
            "어펜드 ${(1..APPENDS).filter { it !in appends }}".takeIf {
                appendLevels == null && AccountValue.AppendSkills in values
            },
        )
    }

    /** For the user to fill in */
    fun unclear(number: Int, level: Int, maxLevel: Int) =
        UnclearCard(AccountPart.Servants, number, isKnown = true, level, maxLevel, np, skills, appendLevels)

    private companion object {
        const val SKILLS = 3
        const val APPENDS = 5
    }
}
