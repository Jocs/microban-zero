"""Torch counterpart of the zero-reference target limiter for the optional MjLab task."""

import torch
from mjlab.envs.mdp.actions import JointPositionAction, JointPositionActionCfg

from mb.joints import RATE, WALK


class GuardedPositionCfg(JointPositionActionCfg):
    def build(self, env):
        return GuardedPosition(self, env)


class GuardedPosition(JointPositionAction):
    def __init__(self, cfg, env):
        super().__init__(cfg, env)
        if tuple(self.target_names) != WALK:
            raise ValueError("Unexpected MjLab actuator order")
        self.delta = self.raw_action.new_tensor(RATE[:18] * env.step_dt)

    def process_actions(self, actions):
        last = self._processed_actions
        # MjLab scales and clips to each axis's interval once per control period.
        super().process_actions(actions)
        self._processed_actions = torch.clamp(
            self._processed_actions, last - self.delta, last + self.delta
        )

    def reset(self, env_ids=None):
        super().reset(env_ids)
        self._processed_actions[env_ids] = 0
