package io.github.fate_grand_automata.ui.launcher

import androidx.annotation.StringRes
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.fate_grand_automata.BuildConfig
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.data.GameDataUpdates
import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.RefillResourceEnum
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.BattlePlan
import io.github.fate_grand_automata.scripts.fgagent.BattleSetupException
import io.github.fate_grand_automata.scripts.fgagent.ModelVersions
import io.github.fate_grand_automata.scripts.fgagent.StoryChapters
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.fgagent.account.AppleWalk
import io.github.fate_grand_automata.scripts.fgagent.account.DailyQuest
import io.github.fate_grand_automata.scripts.fgagent.account.MenuFont
import io.github.fate_grand_automata.scripts.fgagent.account.offers
import io.github.fate_grand_automata.scripts.models.SkillUpgradeState
import io.github.fate_grand_automata.scripts.prefs.IAppleAllowance
import io.github.fate_grand_automata.scripts.prefs.IDailyPreferences
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.scripts.prefs.PartyPick
import io.github.fate_grand_automata.scripts.safety.SafetyRules
import io.github.fate_grand_automata.ui.FGATheme
import io.github.fate_grand_automata.ui.laplace.LaplaceLook
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.util.AndroidAccountFiles
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * The [LaplaceSheet] with what can be started from this screen
 *
 * @param skills what stands on the screen to raise skills
 * @param scriptMode `Battle` stands for every screen that wasn't recognised, and `SupportImageMaker` for the support list
 */
@Composable
fun LaplaceLauncher(
    scriptMode: ScriptModeEnum,
    onResponse: (ScriptLauncherResponse) -> Unit,
    prefs: IPreferences,
    aiFiles: AiFiles,
    accountFiles: AndroidAccountFiles,
    mock: MockBattle,
    skills: SkillUpgradeState,
    updates: GameDataUpdates,
) {
    val isBattle = scriptMode == ScriptModeEnum.AiBattle || scriptMode == ScriptModeEnum.SupportImageMaker
    val tool = remember { ScreenTool.of(scriptMode, prefs, skills) }
    val runs = remember { listOfNotNull(tool?.run) + LaplaceRun.entries.filter { !it.isTool } }
    var run by remember {
        mutableStateOf(
            when {
                isBattle -> LaplaceRun.Battle
                mock.isAsked -> LaplaceRun.Party
                accountFiles.isAsked -> LaplaceRun.Account
                else -> runs.first()
            },
        )
    }
    // All that belongs to the account is looked up again when another one is chosen
    var account by remember { mutableStateOf(accountFiles.chosen) }
    var isChoosing by remember { mutableStateOf(false) }
    val isAccountKnown = remember(account) { accountFiles.account().isComplete(accountFiles.values) }
    var scan by remember(account) {
        mutableStateOf(
            accountFiles.scan.takeIf { accountFiles.isAsked }
                ?: if (isAccountKnown) AccountScan.Changes else AccountScan.Everything,
        )
    }
    val names = remember(account) { mock.names }
    val problem = remember { aiFiles.problem() }
    // Off every time, so that no other run is held back by it
    var isRehearsal by remember { mutableStateOf(false.also { prefs.isRehearsal = it }) }
    // Only the farming decides by itself when it can start
    var canFarm by remember { mutableStateOf(false) }

    val response = when (run) {
        LaplaceRun.Story -> ScriptLauncherResponse.AiStory.takeIf { problem == null }

        // The way to the maps starts at a menu
        LaplaceRun.Quartz -> ScriptLauncherResponse.AiFreeQuests.takeIf { !isBattle && problem == null }

        LaplaceRun.Raise -> ScriptLauncherResponse.AiRaise.takeIf { !isBattle && problem == null }

        LaplaceRun.Interludes -> ScriptLauncherResponse.AiInterludes.takeIf { !isBattle && problem == null }

        LaplaceRun.Daily -> ScriptLauncherResponse.AiDaily.takeIf { !isBattle && problem == null }

        LaplaceRun.Battle -> ScriptLauncherResponse.AiBattle.takeIf { isBattle && problem == null }

        LaplaceRun.Farm -> ScriptLauncherResponse.Battle.takeIf { canFarm }

        // The way to the lists starts at a menu
        LaplaceRun.Party -> ScriptLauncherResponse.AiParty.takeIf { !isBattle && names.isNotEmpty() }

        LaplaceRun.Account -> ScriptLauncherResponse.AiAccount(scan).takeIf { !isBattle }

        else -> tool?.response
    }

    LaplaceSheet(
        runs = runs,
        selected = run,
        onSelect = {
            run = it
            isChoosing = false
        },
        onCancel = { onResponse(ScriptLauncherResponse.Cancel) },
        onStart = response?.takeIf { !isChoosing }?.let { { onResponse(it) } },
        news = {
            News(updates)
            Notice(account.name, stringResource(R.string.laplace_account_change).takeIf { accountFiles.hasOthers }) {
                isChoosing = !isChoosing
            }
        },
    ) {
        if (isChoosing) {
            ScrollingPlate(run) {
                About(stringResource(R.string.laplace_account_choose))
                remember { accountFiles.entries }.forEach { entry ->
                    Choice(entry.text(), isPicked = entry.id == account.id) {
                        accountFiles.choose(entry.id)
                        account = accountFiles.chosen
                        isChoosing = false
                    }
                }
            }
            return@LaplaceSheet
        }

        if (run == LaplaceRun.Farm) {
            About(stringResource(run.about))
            FarmPlate {
                val launcher = battleLauncher(prefs, Modifier.weight(1f))
                SideEffect { canFarm = launcher.canBuild() }
            }
            return@LaplaceSheet
        }

        ScrollingPlate(run) {
            key(account) {
                About(stringResource(run.about))
                when {
                    run.isTool -> tool?.Settings()

                    run == LaplaceRun.Story -> if (problem ==
                        null
                    ) {
                        StoryFacts(prefs, accountFiles, aiFiles)
                        Versions(aiFiles)
                    } else {
                        Problem(problem)
                    }

                    run in LaplaceRun.quests && problem != null -> Problem(problem)

                    run in listOf(LaplaceRun.Raise, LaplaceRun.Quartz, LaplaceRun.Interludes) && !isBattle -> {
                        val mode = when (run) {
                            LaplaceRun.Raise -> ScriptModeEnum.AiRaise
                            LaplaceRun.Quartz -> ScriptModeEnum.AiFreeQuests
                            else -> ScriptModeEnum.AiInterludes
                        }
                        if (run == LaplaceRun.Raise) Note(stringResource(R.string.laplace_raise_note))
                        PartyChoice(prefs, accountFiles, mode)
                        MissionRewards(prefs)
                        Apples(prefs.freeQuestApples)
                        Versions(aiFiles)
                    }

                    run == LaplaceRun.Daily && !isBattle -> {
                        PartyChoice(prefs, accountFiles, ScriptModeEnum.AiDaily)
                        DailyQuests(prefs.daily)
                        MissionRewards(prefs)
                        Apples(prefs.freeQuestApples)
                        Versions(aiFiles)
                    }

                    run == LaplaceRun.Battle && !isBattle -> Note(stringResource(R.string.laplace_no_battle))

                    run == LaplaceRun.Battle -> {
                        if (problem == null) {
                            Note(stringResource(R.string.ai_battle_sees_party))
                            if (!isRehearsal) BattleTimes(prefs)
                            GimmickBattle(prefs)
                            if (scriptMode == ScriptModeEnum.AiBattle) {
                                Toggle(stringResource(R.string.laplace_rehearsal), isRehearsal) {
                                    isRehearsal = it
                                    prefs.isRehearsal = it
                                }
                                Note(stringResource(R.string.laplace_rehearsal_note))
                            }
                            PartyChoice(prefs, accountFiles, ScriptModeEnum.AiBattle)
                            Versions(aiFiles)
                        } else {
                            Problem(problem)
                        }
                        if (scriptMode == ScriptModeEnum.SupportImageMaker) {
                            TextButton(onClick = { onResponse(ScriptLauncherResponse.SupportImageMaker) }) {
                                Text(
                                    stringResource(R.string.p_script_mode_support_image_maker),
                                    color = LaplaceLook.blue,
                                    fontSize = 13.sp,
                                )
                            }
                        }
                    }

                    isBattle -> Note(stringResource(R.string.laplace_no_menu))

                    run == LaplaceRun.Party && names.isEmpty() -> Note(stringResource(R.string.laplace_party_none))

                    run == LaplaceRun.Party -> PartyFacts(mock.number, names)

                    else -> AccountScan.entries.filter {
                        accountFiles.values.offers(it) && (it != AccountScan.Changes || isAccountKnown)
                    }.forEach {
                        Choice(stringResource(it.text), isPicked = scan == it, onPick = { scan = it })
                    }
                }
            }
        }
    }
}

@Composable
private fun AndroidAccountFiles.Entry.text() = if (isUnreadable) {
    stringResource(R.string.laplace_account_unreadable, name)
} else if (readAt == null) {
    stringResource(R.string.laplace_account_unread, name)
} else {
    stringResource(R.string.laplace_account_servants, name, servants)
}

/** That there is newer game data, with the button for it */
@Composable
private fun News(updates: GameDataUpdates) {
    LaunchedEffect(updates) { updates.look() }
    updates.app?.let { Notice(stringResource(R.string.laplace_app_new, it.name)) }
    when (val now = updates.state) {
        GameDataUpdates.State.Current -> Unit

        GameDataUpdates.State.NeedsApp -> Notice(stringResource(R.string.laplace_data_needs_app))

        is GameDataUpdates.State.Offered -> Notice(
            when (now.problem) {
                null -> stringResource(R.string.laplace_data_new, now.offer.size / 1e6)
                GameDataUpdates.Problem.Internet -> stringResource(R.string.laplace_data_no_internet)
                GameDataUpdates.Problem.Files -> stringResource(R.string.laplace_data_bad)
            },
            stringResource(R.string.laplace_data_get),
            updates::download,
        )

        is GameDataUpdates.State.Loading -> Notice(stringResource(R.string.laplace_data_loading, now.percent))

        is GameDataUpdates.State.Waiting -> Notice(stringResource(R.string.laplace_data_waiting))

        is GameDataUpdates.State.Done -> Notice(stringResource(R.string.laplace_data_done))
    }
}

/** For the runs of the model. What is wrong with the files, or `null` */
private fun AiFiles.problem() = try {
    setup()?.let { BattlePlan(it, tables) }
    null
} catch (e: BattleSetupException) {
    e.message.orEmpty()
}

/** Everything below the title can be longer than the plate, on a small phone or with large letters. */
@Composable
private fun ColumnScope.ScrollingPlate(run: LaplaceRun, content: @Composable ColumnScope.() -> Unit) {
    val scroll = remember(run) { ScrollState(0) }

    Column(
        verticalArrangement = Arrangement.spacedBy(2.dp),
        content = content,
        modifier = Modifier
            .weight(1f)
            .fillMaxWidth()
            .graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }
            .drawWithContent {
                drawContent()
                if (scroll.canScrollForward) {
                    // It goes on below
                    val from = 1 - 26.dp.toPx() / size.height
                    drawRect(
                        Brush.verticalGradient(from to Color.Black, 1f to Color.Transparent),
                        blendMode = BlendMode.DstIn,
                    )
                }
            }
            .verticalScroll(scroll),
    )
}

/** Which party goes into battle. Kept at once, so that the run finds it. */
@Composable
private fun PartyChoice(prefs: IPreferences, accountFiles: AndroidAccountFiles, mode: ScriptModeEnum) {
    // The player has chosen the quest already, so nobody knows which party would be good for it
    val picks = if (mode == ScriptModeEnum.AiBattle) PartyPick.all - PartyPick.Ai else PartyPick.all
    var pick by remember(mode) { mutableStateOf(prefs.parties[mode]) }
    val account = remember { accountFiles.account() }

    Counter(
        stringResource(R.string.laplace_fact_party),
        picks.indexOf(pick).coerceAtLeast(0),
        picks.indices,
        {
            when (val shown = picks[it]) {
                PartyPick.Ai -> stringResource(R.string.laplace_party_ai)
                PartyPick.Shown -> stringResource(R.string.laplace_party_shown)
                is PartyPick.Own -> stringResource(R.string.laplace_party_own, shown.number)
            }
        },
    ) {
        pick = picks[it]
        prefs.parties[mode] = pick
    }
    Note(
        when (val now = pick) {
            PartyPick.Ai -> stringResource(R.string.laplace_party_ai_note, prefs.recommendedParty)

            PartyPick.Shown -> stringResource(R.string.laplace_party_shown_note)

            is PartyPick.Own -> account.ownParties[now.number]?.members?.ifEmpty { null }?.let { members ->
                val names = members.joinToString {
                    accountFiles.catalog.servants[it.servant]?.name ?: "No.${it.servant}"
                }
                stringResource(R.string.laplace_party_own_note, names)
            } ?: stringResource(R.string.laplace_party_unseen_note, now.number)
        },
    )
}

/** Which models play, and which app this is */
@Composable
private fun Versions(files: AiFiles) {
    // The files are read whole for it
    val versions by produceState<ModelVersions?>(null) {
        value = withContext(Dispatchers.IO) { files.modelVersions }
    }

    Fact(stringResource(R.string.laplace_model_laplace), versions?.laplace.orEmpty())
    Fact(stringResource(R.string.laplace_model_sheba), versions?.sheba.orEmpty())
    Fact(stringResource(R.string.laplace_model_trismegistus), versions?.trismegistus.orEmpty())
    Fact(stringResource(R.string.laplace_app_version), BuildConfig.VERSION_NAME)
}

/** What the settings of the app say about a run through the story */
@Composable
private fun StoryFacts(prefs: IPreferences, accountFiles: AndroidAccountFiles, aiFiles: AiFiles) {
    val defeats = remember { prefs.storyMaxDefeats }

    PartyChoice(prefs, accountFiles, ScriptModeEnum.AiStory)
    // The names and banners of the other servers are not known
    if (MenuFont.isKnown(prefs.gameServer)) LastChapter(prefs, aiFiles)
    Apples(prefs.storyApples)
    var raises by remember { mutableStateOf(prefs.storyRaises) }
    Toggle(stringResource(R.string.laplace_raises), raises) {
        raises = it
        prefs.storyRaises = it
    }
    Note(stringResource(R.string.laplace_raises_note))
    Fact(
        stringResource(R.string.laplace_fact_retry),
        if (defeats > 0) {
            stringResource(R.string.laplace_fact_retry_times, defeats)
        } else {
            stringResource(R.string.laplace_fact_retry_never)
        },
    )
    Fact(
        stringResource(R.string.laplace_fact_quartz),
        // It is only used for coming back from a defeat
        stringResource(
            if (defeats > 0 && remember { prefs.storyQuartzSummons }) {
                R.string.laplace_fact_quartz_used
            } else {
                R.string.laplace_fact_quartz_kept
            },
        ),
    )
    // The words on the button are only known in Korean
    val revivals = remember { prefs.storyRevivals }
    if (revivals > 0 && prefs.gameServer is GameServer.Kr) {
        Fact(
            stringResource(R.string.laplace_fact_revivals),
            stringResource(R.string.laplace_fact_revivals_most, revivals),
        )
    }
}

/** After which chapter the story stops. Kept at once, so that the run finds it. */
@Composable
private fun LastChapter(prefs: IPreferences, files: AiFiles) {
    var last by remember { mutableIntStateOf(prefs.storyLastChapter) }
    // The player can have files of their own that can't be read. A run says the same
    var problem by remember { mutableStateOf<String?>(null) }
    // All battles are read for it
    val known by produceState<StoryChapters?>(null) {
        value = withContext(Dispatchers.IO) {
            try {
                StoryChapters(files.storyBattles)
            } catch (e: BattleSetupException) {
                problem = e.message
                StoryChapters(emptyList())
            }
        }
    }
    val chapters = known?.choices(last)
    val noEnd = stringResource(R.string.laplace_last_chapter_none)
    val names = listOf(noEnd) + chapters.orEmpty().map { it.shortName }

    Counter(
        stringResource(R.string.laplace_last_chapter),
        chapters.orEmpty().indexOfFirst { it.war == last } + 1,
        names.indices,
        { if (chapters == null) "…" else names[it] },
    ) {
        last = chapters.orEmpty().getOrNull(it - 1)?.war ?: 0
        prefs.storyLastChapter = last
    }
    problem?.let { Problem(it) }
    if (chapters != null) {
        Note(
            chapters.find { it.war == last }?.let { stringResource(R.string.laplace_last_chapter_note, it.name) }
                ?: stringResource(R.string.laplace_last_chapter_none_note),
        )
    }
}

/** Some names are too long to stand beside a label on a narrow phone. Then the last part is what players call it, e.g. 페이퍼 문. */
private val StoryChapters.Chapter.shortName
    get() = if (name.length > LONGEST_NAME) name.substringAfter(' ') else name

/** How often to play the quest that is open. Once every time the sheet opens, so that nothing is farmed by accident. */
@Composable
private fun BattleTimes(prefs: IPreferences) {
    var times by remember { mutableIntStateOf(1.also { prefs.battleTimes = it }) }
    val untilNoAp = stringResource(R.string.laplace_battle_no_end)

    Counter(stringResource(R.string.laplace_battle_times), times, 0..MAX_TIMES, { if (it == 0) untilNoAp else "$it" }) {
        times = it
        prefs.battleTimes = it
    }
    if (times != 1) {
        Note(stringResource(R.string.laplace_battle_times_note))
        MissionRewards(prefs)
        Apples(prefs.freeQuestApples)
    }
}

/** How often to clear each kind, and how hard they may be. Kept at once, so that the run finds it. */
@Composable
private fun DailyQuests(daily: IDailyPreferences) {
    DailyQuest.Kind.entries.forEach { kind ->
        var times by remember { mutableIntStateOf(daily[kind]) }

        Counter(stringResource(kind.title), times, 0..MAX_TIMES) {
            times = it
            daily[kind] = it
        }
    }
    val levels = DailyQuest.LEVELS
    var level by remember { mutableIntStateOf(levels.indexOf(daily.level).coerceAtLeast(0)) }
    Counter(stringResource(R.string.laplace_daily_level), level, levels.indices, { "Lv.${levels[it]}" }) {
        level = it
        daily.level = levels[it]
    }
    Note(stringResource(R.string.laplace_daily_note))
    var isWeekly by remember { mutableStateOf(daily.fillsWeekly) }
    Toggle(stringResource(R.string.laplace_weekly), isWeekly) {
        isWeekly = it
        daily.fillsWeekly = it
    }
    Note(stringResource(R.string.laplace_weekly_note))
}

@Composable
private fun MissionRewards(prefs: IPreferences) {
    var isOn by remember { mutableStateOf(prefs.receivesMissionRewards) }

    Toggle(stringResource(R.string.laplace_rewards), isOn) {
        isOn = it
        prefs.receivesMissionRewards = it
    }
    Note(stringResource(R.string.laplace_rewards_note))
}

/** Off every time the sheet opens, because usual quests would take much longer with it. */
@Composable
private fun GimmickBattle(prefs: IPreferences) {
    var isOn by remember { mutableStateOf(false.also { prefs.isGimmickBattle = it }) }

    Toggle(stringResource(R.string.laplace_gimmick), isOn) {
        isOn = it
        prefs.isGimmickBattle = it
    }
    Note(stringResource(R.string.laplace_gimmick_note))
}

/** What there is to get */
val DailyQuest.Kind.title
    @StringRes get() = when (this) {
        DailyQuest.Kind.Embers -> R.string.laplace_daily_embers
        DailyQuest.Kind.Qp -> R.string.laplace_daily_qp
        DailyQuest.Kind.Training -> R.string.laplace_daily_training
    }

/** How many of each kind may be eaten. Kept at once, so that the run finds it. */
@Composable
private fun Apples(allowance: IAppleAllowance) {
    Text(
        stringResource(R.string.laplace_apples),
        color = LaplaceLook.ink,
        style = SMALL,
        modifier = Modifier.padding(bottom = 2.dp),
    )
    AppleWalk.KINDS.asReversed().forEach { kind ->
        var count by remember { mutableIntStateOf(allowance[kind]) }

        Counter(stringResource(kind.apple), count, 0..MAX_APPLES) {
            count = it
            allowance[kind] = it
        }
    }
    Note(stringResource(R.string.laplace_quartz_party))
}

/** Its name, and how much AP it gives */
private val RefillResourceEnum.apple
    @StringRes get() = when (this) {
        RefillResourceEnum.Copper -> R.string.laplace_apple_copper
        RefillResourceEnum.Bronze -> R.string.laplace_apple_bronze
        RefillResourceEnum.Silver -> R.string.laplace_apple_silver
        RefillResourceEnum.Gold -> R.string.laplace_apple_gold
        RefillResourceEnum.SQ -> SafetyRules.forbidden("refilling AP with Saint Quartz")
    }

/** Who goes into which party of the game */
@Composable
private fun PartyFacts(number: Int, names: List<String>) {
    Text(
        stringResource(R.string.laplace_party_number, number),
        color = LaplaceLook.ink,
        fontFamily = LaplaceLook.serif(),
        style = BODY,
    )
    Note(names.joinToString(", "))
}

private val AccountScan.text
    @StringRes get() = when (this) {
        AccountScan.Everything -> R.string.laplace_account_everything
        AccountScan.Changes -> R.string.laplace_account_changes
        AccountScan.CraftEssences -> R.string.laplace_account_ces
        AccountScan.Items -> R.string.laplace_account_items
        AccountScan.Copies -> R.string.laplace_account_copies
        AccountScan.MysticCodes -> R.string.laplace_account_mystic_codes
    }

/** The settings of FGA, on the white of the sheet */
@Composable
private fun ColumnScope.FarmPlate(content: @Composable ColumnScope.() -> Unit) {
    Box(Modifier.weight(1f)) {
        FGATheme(darkTheme = false, background = Color.Transparent) { Column(content = content) }
    }
}

private const val MAX_APPLES = 999
private const val LONGEST_NAME = 10
private const val MAX_TIMES = 99
