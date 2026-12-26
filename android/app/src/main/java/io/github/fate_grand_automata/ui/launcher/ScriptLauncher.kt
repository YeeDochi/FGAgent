package io.github.fate_grand_automata.ui.launcher

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.CutCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import io.github.fate_grand_automata.R
import io.github.fate_grand_automata.prefs.core.PrefsCore
import io.github.fate_grand_automata.scripts.enums.ScriptModeEnum
import io.github.fate_grand_automata.scripts.fgagent.AiFiles
import io.github.fate_grand_automata.scripts.models.SkillUpgradeState
import io.github.fate_grand_automata.scripts.prefs.IPreferences
import io.github.fate_grand_automata.ui.FgaScreen
import io.github.fate_grand_automata.ui.laplace.MockBattle
import io.github.fate_grand_automata.util.AndroidAccountFiles

@Composable
fun ScriptLauncher(
    scriptMode: ScriptModeEnum,
    onResponse: (ScriptLauncherResponse) -> Unit,
    prefs: IPreferences,
    prefsCore: PrefsCore,
    skillUpgradeState: SkillUpgradeState,
    aiFiles: AiFiles,
    accountFiles: AndroidAccountFiles,
    mock: MockBattle,
) {
    FgaScreen {
        Column(
            modifier = Modifier
                .fillMaxSize(),
        ) {
            val modifier = Modifier.weight(1f)

            val responseBuilder = when (scriptMode) {
                // See `isForLaplace`
                ScriptModeEnum.Battle,
                ScriptModeEnum.AiBattle,
                ScriptModeEnum.AiStory,
                ScriptModeEnum.AiAccount,
                ScriptModeEnum.AiParty,
                ScriptModeEnum.SupportImageMaker,
                ->
                    laplaceLauncher(scriptMode, prefs, aiFiles, accountFiles, mock, modifier)

                ScriptModeEnum.FP -> fpLauncher(prefs, modifier)

                ScriptModeEnum.Lottery -> lotteryLauncher(prefs, modifier)

                ScriptModeEnum.PresentBox -> giftBoxLauncher(prefs, modifier)

                ScriptModeEnum.CEBomb -> ceBombLauncher(prefs, modifier)

                ScriptModeEnum.ServantLevel -> servantLevelLauncher(prefsCore.servantEnhancement, modifier)

                ScriptModeEnum.Skill -> skillLauncher(skillUpgradeState, modifier)
            }

            HorizontalDivider()

            Row(
                horizontalArrangement = Arrangement.SpaceBetween,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Row {
                    if (scriptMode == ScriptModeEnum.SupportImageMaker) {
                        TextButton(onClick = { onResponse(ScriptLauncherResponse.SupportImageMaker) }) {
                            Text(stringResource(R.string.p_script_mode_support_image_maker))
                        }
                    }
                }

                Row {
                    TextButton(onClick = { onResponse(ScriptLauncherResponse.Cancel) }) {
                        Text(stringResource(android.R.string.cancel))
                    }

                    if (scriptMode.isForLaplace) {
                        // The button of the app's pages
                        Button(
                            onClick = { onResponse(responseBuilder.build()) },
                            enabled = responseBuilder.canBuild(),
                            shape = CutCornerShape(percent = 50),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MaterialTheme.colorScheme.secondary,
                                contentColor = MaterialTheme.colorScheme.onSecondary,
                            ),
                            contentPadding = PaddingValues(horizontal = 40.dp),
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 4.dp),
                        ) {
                            Text(stringResource(R.string.laplace_start))
                        }
                    } else {
                        TextButton(
                            onClick = { onResponse(responseBuilder.build()) },
                            enabled = responseBuilder.canBuild(),
                        ) {
                            Text(stringResource(android.R.string.ok))
                        }
                    }
                }
            }
        }
    }
}
