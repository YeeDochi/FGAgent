"""Vectorized envs with several envs per process.

SB3's SubprocVecEnv starts one process per env, and each of ours needs about 400 MB for its libraries and servants, however
little it has to do. Here the envs of one process share all that. Action masks travel along with the observations, which
saves a second round trip per step, and infos are only sent for finished episodes: training reads no others.
"""
from __future__ import annotations

import multiprocessing as mp
from collections.abc import Callable, Sequence
from typing import Any

import gymnasium as gym
import numpy as np
from stable_baselines3.common.env_util import is_wrapped
from stable_baselines3.common.vec_env.base_vec_env import CloudpickleWrapper, VecEnv


def _worker(pipe: Any, parent_pipe: Any, wrapper: CloudpickleWrapper) -> None:
    parent_pipe.close()
    envs = [make() for make in wrapper.var]
    masks = lambda: np.stack([env.get_wrapper_attr("action_masks")() for env in envs])  # noqa: E731
    while True:
        try:
            command, data = pipe.recv()
        except (EOFError, KeyboardInterrupt):
            break
        if command == "step":
            rows = []
            for env, action in zip(envs, data, strict=True):
                obs, reward, terminated, truncated, info = env.step(action)
                done = terminated or truncated
                if done:
                    info = info | {"TimeLimit.truncated": truncated and not terminated, "terminal_observation": obs}
                    obs, reset_info = env.reset()
                else:
                    info, reset_info = {}, {}
                rows.append((obs, reward, done, info, reset_info))
            obs, rewards, dones, infos, reset_infos = zip(*rows)
            pipe.send((np.stack(obs), rewards, dones, infos, reset_infos, masks()))
        elif command == "reset":
            obs, infos = zip(*(env.reset(seed=seed, **({"options": options} if options else {}))
                               for env, (seed, options) in zip(envs, data, strict=True)))
            pipe.send((np.stack(obs), infos, masks()))
        elif command == "spaces":
            pipe.send((envs[0].observation_space, envs[0].action_space))
        elif command == "call":
            i, function, args = data
            pipe.send(function(envs[i], *args))
        elif command == "close":
            for env in envs:
                env.close()
            break
    pipe.close()


def _get(env: gym.Env, name: str) -> Any:
    return env.get_wrapper_attr(name)


def _has(env: gym.Env, name: str) -> bool:
    try:
        env.get_wrapper_attr(name)
        return True
    except AttributeError:
        return False


def _set(env: gym.Env, name: str, value: Any) -> None:
    setattr(env, name, value)


def _call(env: gym.Env, name: str, args: tuple, kwargs: dict) -> Any:
    return env.get_wrapper_attr(name)(*args, **kwargs)


class GroupedVecEnv(VecEnv):
    def __init__(self, env_fns: Sequence[Callable[[], gym.Env]], n_processes: int) -> None:
        context = mp.get_context("spawn")
        groups = [list(g) for g in np.array_split(np.arange(len(env_fns)), min(n_processes, len(env_fns)))]
        self.where = [(p, i) for p, group in enumerate(groups) for i in range(len(group))]
        self.cuts = np.cumsum([len(g) for g in groups])[:-1]
        self.pipes, self.processes, self.closed = [], [], False
        for group in groups:
            ours, theirs = context.Pipe()
            process = context.Process(target=_worker, daemon=True,
                                      args=(theirs, ours, CloudpickleWrapper([env_fns[i] for i in group])))
            process.start()
            theirs.close()
            self.pipes.append(ours)
            self.processes.append(process)
        self.pipes[0].send(("spaces", None))
        super().__init__(len(env_fns), *self.pipes[0].recv())

    def step_async(self, actions: np.ndarray) -> None:
        for pipe, part in zip(self.pipes, np.split(actions, self.cuts), strict=True):
            pipe.send(("step", part))

    def step_wait(self) -> Any:
        obs, rewards, dones, infos, reset_infos, masks = zip(*(pipe.recv() for pipe in self.pipes))
        self.masks = np.concatenate(masks)
        self.reset_infos = [info for part in reset_infos for info in part]
        return (np.concatenate(obs), np.concatenate(rewards).astype(np.float32), np.concatenate(dones),
                [info for part in infos for info in part])

    def reset(self) -> np.ndarray:
        todo = list(zip(self._seeds, self._options, strict=True))
        for pipe, part in zip(self.pipes, np.split(np.arange(self.num_envs), self.cuts), strict=True):
            pipe.send(("reset", [todo[i] for i in part]))
        obs, infos, masks = zip(*(pipe.recv() for pipe in self.pipes))
        self.masks = np.concatenate(masks)
        self.reset_infos = [info for part in infos for info in part]
        self._reset_seeds()
        self._reset_options()
        return np.concatenate(obs)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        for pipe in self.pipes:
            try:
                pipe.send(("close", None))
            except OSError:
                pass  # that process is gone already
        for process in self.processes:
            process.join()

    def _ask(self, indices: Any, function: Callable, *args: Any) -> list[Any]:
        answers = []
        for i in self._get_indices(indices):
            process, place = self.where[i]
            self.pipes[process].send(("call", (place, function, args)))
            answers.append(self.pipes[process].recv())
        return answers

    def get_attr(self, attr_name: str, indices: Any = None) -> list[Any]:
        return self._ask(indices, _get, attr_name)

    def has_attr(self, attr_name: str) -> bool:
        return all(self._ask(None, _has, attr_name))

    def set_attr(self, attr_name: str, value: Any, indices: Any = None) -> None:
        self._ask(indices, _set, attr_name, value)

    def env_method(self, method_name: str, *method_args: Any, indices: Any = None, **method_kwargs: Any) -> list[Any]:
        if method_name == "action_masks" and hasattr(self, "masks"):
            return [self.masks[i] for i in self._get_indices(indices)]
        return self._ask(indices, _call, method_name, method_args, method_kwargs)

    def env_is_wrapped(self, wrapper_class: type[gym.Wrapper], indices: Any = None) -> list[bool]:
        return self._ask(indices, is_wrapped, wrapper_class)
