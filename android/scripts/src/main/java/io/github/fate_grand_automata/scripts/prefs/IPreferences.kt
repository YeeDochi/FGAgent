package io.github.fate_grand_automata.scripts.prefs

import io.github.fate_grand_automata.scripts.enums.GameServer
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.lib_automata.PlatformPrefs
import kotlin.time.Duration

interface IPreferences {
    var scriptMode: ScriptModeEnum
    var gameServer: GameServer
    val battleConfigs: List<IBattleConfig>
    var showGameServers: List<GameServer>
    var selectedServerConfigPref: IPerServerConfigPrefs
    var selectedBattleConfig: IBattleConfig
    val storySkip: Boolean
    val withdrawEnabled: Boolean
    val stopOnCEGet: Boolean
    val stopOnFirstClearRewards: Boolean

    val useRootForScreenshots: Boolean
    val useShizuku: Boolean
    val recordScreen: Boolean
    val skillDelay: Duration
    val screenshotDrops: Boolean
    val screenshotDropsUnmodified: Boolean
    val screenshotBond: Boolean
    var hidePlayButton: Boolean

    var maxGoldEmberStackSize: Int
    var maxGoldEmberTotalCount: Int
    var stopAfterThisRun: Boolean
    val skipServantFaceCardCheck: Boolean
    val treatSupportLikeOwnServant: Boolean

    var shouldLimitFP: Boolean
    var limitFP: Int
    var receiveEmbersWhenGiftBoxFull: Boolean

    val stageCounterSimilarity: Double
    val stageCounterNew: Boolean

    /** The party of the game that recommended parties go into, from 1 */
    val recommendedParty: Int

    /** Which party goes into battle */
    val parties: IPartyPreferences

    /** Whether the best Mystic Code of the account is put on with that party */
    val storyMysticCodes: Boolean

    /** How many lost tries of one battle of the story to go on from by itself. 0 = none */
    val storyMaxDefeats: Int

    /** Whether embers and QP may be used for that */
    var storyRaises: Boolean

    /** The same for the materials of ascensions and skills */
    val storyMaterials: Boolean

    /** Whether it may summon with Friend Points if nobody can be raised */
    val storySummons: Boolean

    /** The same with Saint Quartz, which is used for nothing else */
    val storyQuartzSummons: Boolean

    /** How many Spirit Vein Stones a run through the story may use to go on with a lost battle. 0 = none */
    val storyRevivals: Int

    /** The number of the chapter after which the story stops, see `StoryBattle.war`. 0 = it goes on as far as it can */
    var storyLastChapter: Int

    /** How many apples may still be eaten in a run through the story, also for daily quests that it needs */
    val storyApples: IAppleAllowance

    /** How many apples may still be eaten to clear free quests and daily ones */
    val freeQuestApples: IAppleAllowance

    val daily: IDailyPreferences

    /** How often the model plays the quest that the player has opened. 0 = until the AP and the apples for it have run out */
    var battleTimes: Int

    /** Whether that quest has a gimmick, so that the windows with all buffs are worth the time */
    var isGimmickBattle: Boolean

    /** Whether the model only says what it would do in the next turn of that battle. Nothing else is stopped by this. */
    var isRehearsal: Boolean

    /** Whether the rewards of the master missions are taken after such quests, and before Saint Quartz is used for a summon */
    var receivesMissionRewards: Boolean

    val waitBeforeTurn: Duration
    val waitBeforeCards: Duration
    val waitAfterOrderChange: Duration
    val servantDetailsWait: Duration

    val npCardDetectionSimilarity: Double
    val npCardTypeSimilarity: Double

    val support: ISupportPreferencesCommon
    val platformPrefs: PlatformPrefs
    val gestures: IGesturesPreferences

    val servant: IServantEnhancementPreferences

    fun getPerServerConfigPref(server: GameServer): IPerServerConfigPrefs

    fun addPerServerConfigPref(server: GameServer): IPerServerConfigPrefs

    fun forBattleConfig(id: String): IBattleConfig
    fun addBattleConfig(id: String): IBattleConfig
    fun removeBattleConfig(id: String)
    fun isOnboardingRequired(): Boolean
    fun completedOnboarding()

    fun updateCompletedRuns(runs: Int)
    fun resetCompletedRuns()
}

val IPreferences.wantsMediaProjectionToken get() = !useRootForScreenshots && !useShizuku
