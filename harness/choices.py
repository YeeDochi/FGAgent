"""Skills that open a choice dialog or change the servant's form. The list follows FGA's Command Editor guide."""
from __future__ import annotations

from .config import ChoiceSkill, Config, ConfigError

# (Atlas name, class, skill index) -> dialog layout and default option. NP type changes default to Arts.
BUILTIN: dict[tuple[str, str, int], ChoiceSkill] = {
    ("Emiya", "archer", 2): ChoiceSkill("np2", 0),  # Arts, Buster
    ("BB Dubai", "moonCancer", 2): ChoiceSkill("np2", 0),
    ("Space Ishtar", "avenger", 1): ChoiceSkill("np3", 1),  # Quick, Arts, Buster
    ("Kukulcan", "foreigner", 0): ChoiceSkill("choice2", 0),  # keep the stars, spend 10 stars
    ("Kukulcan", "foreigner", 1): ChoiceSkill("choice2", 0),
    ("Kukulcan", "foreigner", 2): ChoiceSkill("choice2", 0),
    ("UDK-Barghest", "archer", 2): ChoiceSkill("choice2", 0),  # NP stays AoE, NP becomes single-target
    ("Van Gogh (Miner)", "lancer", 0): ChoiceSkill("choice3", 1),  # Quick, Arts, Buster
    ("Kishinami Hakuno", "moonCancer", 2): ChoiceSkill("choice3", 0),  # Sky, Earth, Man
    ("Sizuki Soujyuro", "berserker", 2): ChoiceSkill("choice3", 1),  # Quick, Arts, Buster
    ("Charlotte Corday", "assassin", 2): ChoiceSkill("choice3", 0),  # Arts, crit damage, NP damage
    ("Mélusine", "lancer", 2): ChoiceSkill("transform"),  # no dialog, but new face cards
    ("Ptolemaîos", "archer", 2): ChoiceSkill("transform"),
}


def resolve_choices(cfg: Config) -> dict[tuple[int, int], ChoiceSkill]:
    """(party index, skill index) -> choice, from the built-in list plus the config's overrides."""
    from server.advisor import _find_servant

    out: dict[tuple[int, int], ChoiceSkill] = {}
    for member, name in enumerate(cfg.party):
        try:
            servant = _find_servant(name)
        except ValueError:
            servant = None  # `check` reports unknown servants
        for skill in range(3):
            known = BUILTIN.get((servant.name, servant.class_name, skill)) if servant else None
            override = cfg.choice_skills.get(name, {}).get(f"s{skill + 1}")
            if isinstance(override, int):
                if known is None:
                    raise ConfigError(
                        f"choice_skills.{name}.s{skill + 1} is not a known choice skill; "
                        'use {"kind": ..., "option": ...}'
                    )
                known = ChoiceSkill(known.kind, override)
            elif override is not None:
                known = override
            if known is not None and known.kind != "none":
                out[member, skill] = known
    return out
