package io.github.fate_grand_automata.ui.launcher

import androidx.annotation.StringRes
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.fgagent.account.AccountScan
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.util.AndroidAccountFiles

/** What Laplace can be asked to do. The names and texts are those of `harness/overlay.py`. */
private enum class LaplaceRun(@StringRes val title: Int, @StringRes val about: Int) {
    Story(R.string.laplace_story, R.string.laplace_story_about),
    Battle(R.string.laplace_battle, R.string.laplace_battle_about),
    Farm(R.string.laplace_farm, R.string.laplace_farm_about),
    Party(R.string.laplace_party, R.string.laplace_party_about),
    Account(R.string.laplace_account, R.string.laplace_account_about),
}

/** Whether Laplace has something to offer on this screen. FGA has scripts of its own for the others. */
val ScriptModeEnum.isForLaplace
    get() = when (this) {
        // `Battle` stands for every screen that wasn't recognised, and `SupportImageMaker` for the support list
        ScriptModeEnum.Battle,
        ScriptModeEnum.AiBattle,
        ScriptModeEnum.AiStory,
        ScriptModeEnum.AiAccount,
        ScriptModeEnum.AiParty,
        ScriptModeEnum.SupportImageMaker,
        -> true

        else -> false
    }

/** The sheet over the game. */
@Composable
fun laplaceLauncher(
    scriptMode: ScriptModeEnum,
    prefs: IPreferences,
    aiFiles: AiFiles,
    accountFiles: AndroidAccountFiles,
    mock: MockBattle,
    modifier: Modifier = Modifier,
): ScriptLauncherResponseBuilder {
    val isBattle = scriptMode != ScriptModeEnum.Battle
    var run by remember {
        mutableStateOf(
            when {
                isBattle -> LaplaceRun.Battle
                mock.isAsked -> LaplaceRun.Party
                accountFiles.isAsked -> LaplaceRun.Account
                else -> LaplaceRun.Story
            },
        )
    }
    var response = NOTHING_TO_START

    Column(modifier) {
        // Not all fit side by side on a 16:9 screen, and one that is out of sight is not looked for
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 8.dp),
        ) {
            LaplaceRun.entries.forEach {
                FilterChip(
                    selected = run == it,
                    onClick = { run = it },
                    label = { Text(stringResource(it.title)) },
                )
            }
        }

        Text(
            stringResource(run.about),
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp),
        )

        when {
            run == LaplaceRun.Farm -> response = battleLauncher(prefs, Modifier.weight(1f))

            // The way to the lists starts at a menu
            run == LaplaceRun.Account && !isBattle -> response = accountLauncher(accountFiles, Modifier.weight(1f))

            run == LaplaceRun.Party && !isBattle -> response = partyLauncher(mock, Modifier.weight(1f))

            run == LaplaceRun.Account || run == LaplaceRun.Party -> Note(R.string.laplace_no_menu)

            run == LaplaceRun.Story ->
                response =
                    aiLauncher(aiFiles, ScriptLauncherResponse.AiStory, Modifier.weight(1f))

            !isBattle -> Note(R.string.laplace_no_battle)

            else -> response = aiLauncher(aiFiles, ScriptLauncherResponse.AiBattle, Modifier.weight(1f))
        }
    }

    return response
}

/** Which part of the account to read */
@Composable
private fun accountLauncher(files: AndroidAccountFiles, modifier: Modifier): ScriptLauncherResponseBuilder {
    val isKnown = remember { files.account().isComplete }
    var picked by remember {
        mutableStateOf(
            files.scan.takeIf {
                files.isAsked
            } ?: if (isKnown) AccountScan.Changes else AccountScan.Everything,
        )
    }

    Column(modifier.fillMaxWidth().verticalScroll(rememberScrollState())) {
        AccountScan.entries.filter { it != AccountScan.Changes || isKnown }.forEach { scan ->
            Row(
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier
                    .fillMaxWidth()
                    .selectable(selected = picked == scan, role = Role.RadioButton, onClick = { picked = scan })
                    .padding(horizontal = 16.dp, vertical = 10.dp),
            ) {
                RadioButton(selected = picked == scan, onClick = null)
                Text(
                    stringResource(
                        when (scan) {
                            AccountScan.Everything -> R.string.laplace_account_everything
                            AccountScan.Changes -> R.string.laplace_account_changes
                            AccountScan.CraftEssences -> R.string.laplace_account_ces
                            AccountScan.Items -> R.string.laplace_account_items
                        },
                    ),
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(start = 12.dp),
                )
            }
        }
    }

    return ScriptLauncherResponseBuilder(canBuild = { true }, build = { ScriptLauncherResponse.AiAccount(picked) })
}

/** Who goes into which party of the game */
@Composable
private fun partyLauncher(mock: MockBattle, modifier: Modifier): ScriptLauncherResponseBuilder {
    val names = remember { mock.names }
    if (names.isEmpty()) {
        Note(R.string.laplace_party_none)
        return NOTHING_TO_START
    }

    Column(
        verticalArrangement = Arrangement.spacedBy(8.dp),
        modifier = modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp),
    ) {
        Text(stringResource(R.string.laplace_party_number, mock.number), style = MaterialTheme.typography.titleMedium)
        Text(names.joinToString(", "), style = MaterialTheme.typography.bodyMedium)
    }

    return ScriptLauncherResponseBuilder(canBuild = { true }, build = { ScriptLauncherResponse.AiParty })
}

@Composable
private fun Note(@StringRes text: Int) {
    Text(
        stringResource(text),
        style = MaterialTheme.typography.bodyMedium,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(16.dp),
    )
}

private val NOTHING_TO_START = ScriptLauncherResponseBuilder(
    canBuild = { false },
    build = { ScriptLauncherResponse.Cancel },
)
