"""Attention policy for MaskablePPO: servants, enemies and cards are tokens, and every action is scored from the tokens it
is about. The critic is a plain MLP of its own, because its much larger gradients would drown the policy's.

Works with the 338 numbers of FGOSimEnv and with `rich_obs=True`. export_onnx.py converts it like the MLP.
"""
from __future__ import annotations

import sys

import torch
import torch.nn as nn
import torch.nn.functional as nnf
from sb3_contrib.common.maskable.policies import MaskableActorCriticPolicy

from env.fgo_sim_env import (
    ENEMY_DIM, FRONT_DIM, HAND_DIM, MASTER_SKILL_DIM, NUM_ACTIONS, OBS_DIM, RESERVE_DIM, SKILL_FEAT_DIM,
)
from env.rich_obs import CODE_DIM, ENEMY_X, FRONT_E, FRONT_X, GLOBAL_X, HAND_X, MASTER_X, RESERVE_E, RESERVE_X, RICH_DIM

SKILL = 1 + SKILL_FEAT_DIM
# (tokens, numbers in the first block, numbers in the rich block) in the order of the observation
GROUPS = {"global": (1, 10, GLOBAL_X), "front": (3, FRONT_DIM, FRONT_X), "reserve": (3, RESERVE_DIM, RESERVE_X),
          "master": (3, MASTER_SKILL_DIM, MASTER_X), "enemy": (3, ENEMY_DIM, ENEMY_X), "hand": (5, HAND_DIM, HAND_X)}

END = {"front": FRONT_E, "reserve": RESERVE_E}  # numbers per token at the end of the rich block


class Block(nn.Module):
    def __init__(self, dim: int, heads: int) -> None:
        super().__init__()
        self.heads = heads
        self.norm1, self.norm2 = nn.LayerNorm(dim), nn.LayerNorm(dim)
        self.qkv, self.out = nn.Linear(dim, 3 * dim), nn.Linear(dim, dim)
        self.mlp = nn.Sequential(nn.Linear(dim, 2 * dim), nn.GELU(), nn.Linear(2 * dim, dim))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        n, t, d = x.shape
        q, k, v = self.qkv(self.norm1(x)).reshape(n, t, 3, self.heads, d // self.heads).permute(2, 0, 3, 1, 4).unbind(0)
        x = x + self.out(nnf.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(n, t, d))
        return x + self.mlp(self.norm2(x))


def _head(inputs: int, dim: int) -> nn.Sequential:
    return nn.Sequential(nn.Linear(inputs, dim), nn.GELU(), nn.Linear(dim, 1))


class TokenActor(nn.Module):
    """Observation -> logits of the 56 actions."""

    def __init__(self, obs_dim: int, dim: int, layers: int, heads: int) -> None:
        super().__init__()
        if obs_dim not in (OBS_DIM, OBS_DIM + RICH_DIM):
            raise ValueError(f"expected {OBS_DIM} or {OBS_DIM + RICH_DIM} observations, got {obs_dim}")
        self.rich = obs_dim > OBS_DIM
        self.embed = nn.ModuleDict({k: nn.Linear(a + (b + END.get(k, 0)) * self.rich, dim) for k, (_, a, b) in GROUPS.items()})
        self.slot = nn.Parameter(torch.randn(1, sum(n for n, _, _ in GROUPS.values()), dim) * 0.02)
        self.blocks = nn.Sequential(*(Block(dim, heads) for _ in range(layers)), nn.LayerNorm(dim))
        self.skill = nn.Linear(SKILL + CODE_DIM * self.rich, dim)
        self.on_skill, self.on_master = _head(3 * dim, dim), _head(2 * dim, dim)
        self.on_change = _head(2 * dim, dim)
        self.on_target, self.on_card, self.on_np = _head(dim, dim), _head(dim, dim), _head(dim, dim)

    def forward(self, obs: torch.Tensor) -> torch.Tensor:
        n, tokens, base, extra, skills = obs.shape[0], [], 0, OBS_DIM, None
        end = OBS_DIM + RICH_DIM - 3 * sum(END.values())
        for name, (count, a, b) in GROUPS.items():
            x = obs[:, base:base + count * a].reshape(n, count, a)
            base += count * a
            if name == "front":
                skills = x[:, :, -3 * SKILL:].reshape(n, 3, 3, SKILL)
            if self.rich:
                x = torch.cat((x, obs[:, extra:extra + count * b].reshape(n, count, b)), dim=2)
                extra += count * b
                if name == "front":
                    skills = torch.cat((skills, x[:, :, -3 * CODE_DIM:].reshape(n, 3, 3, CODE_DIM)), dim=3)
                if name in END:
                    x = torch.cat((x, obs[:, end:end + 3 * END[name]].reshape(n, 3, END[name])), dim=2)
                    end += 3 * END[name]
            tokens.append(self.embed[name](x))
        x = self.blocks(torch.cat(tokens, dim=1) + self.slot)
        _, front, reserve, master, enemy, hand = x.split([count for count, _, _ in GROUPS.values()], dim=1)

        d = x.shape[2]
        ally = front[:, None, None].expand(n, 3, 3, 3, d)  # [user, skill, ally]
        user = front[:, :, None, None].expand(n, 3, 3, 3, d)
        by_front, by_other = front[:, :, None].expand(n, 3, 3, d), front[:, None].expand(n, 3, 3, d)
        return torch.cat((
            self.on_skill(torch.cat((user, self.skill(skills)[:, :, :, None].expand(n, 3, 3, 3, d), ally), dim=4)).reshape(n, 27),
            self.on_master(torch.cat((master[:, :, None].expand(n, 3, 3, d), by_other), dim=3)).reshape(n, 9),
            self.on_change(torch.cat((by_front, reserve[:, None].expand(n, 3, 3, d)), dim=3)).reshape(n, 9),
            self.on_target(enemy).reshape(n, 3), self.on_card(hand).reshape(n, 5), self.on_np(front).reshape(n, 3),
        ), dim=1)


class _ActorCritic(nn.Module):
    """What SB3 calls the mlp_extractor. The actor's "latent" is already the logits, so action_net does nothing."""

    def __init__(self, obs_dim: int, dim: int, layers: int, heads: int) -> None:
        super().__init__()
        self.latent_dim_pi, self.latent_dim_vf = NUM_ACTIONS, 256
        self.policy_net = TokenActor(obs_dim, dim, layers, heads)
        self.value_net = nn.Sequential(nn.Linear(obs_dim, 256), nn.Tanh(), nn.Linear(256, 256), nn.Tanh())

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        return self.policy_net(x), self.value_net(x)

    def forward_actor(self, x: torch.Tensor) -> torch.Tensor:
        return self.policy_net(x)

    def forward_critic(self, x: torch.Tensor) -> torch.Tensor:
        return self.value_net(x)


class TokenPolicy(MaskableActorCriticPolicy):
    def __init__(self, *args, dim: int = 64, layers: int = 2, heads: int = 4, **kwargs) -> None:
        self.token_args = dict(dim=dim, layers=layers, heads=heads)
        super().__init__(*args, **kwargs)

    def _get_constructor_parameters(self) -> dict:
        return super()._get_constructor_parameters() | self.token_args

    def _build_mlp_extractor(self) -> None:
        self.mlp_extractor = _ActorCritic(self.features_dim, **self.token_args)

    def _build(self, lr_schedule) -> None:
        self.ortho_init = False
        super()._build(lr_schedule)
        self.action_net = nn.Identity()
        actor = self.mlp_extractor.policy_net
        for head in (actor.on_skill, actor.on_master, actor.on_change, actor.on_target, actor.on_card, actor.on_np):
            nn.init.normal_(head[2].weight, std=0.01)  # start close to a uniform policy
            nn.init.zeros_(head[2].bias)
        self.optimizer = self.optimizer_class(self.parameters(), lr=lr_schedule(1), **self.optimizer_kwargs)


# Checkpoints made before this file moved into the package (fgo_sim_token_v1_best.zip) have TokenPolicy pickled under this name
sys.modules.setdefault("token_policy", sys.modules[__name__])
