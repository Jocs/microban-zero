"""Short native rollouts and PPO. Imported only by the optional trainer."""

import json
import platform
from dataclasses import asdict

import numpy as np

from mb.sim import load_model

from .task import TASK, TASKS, Domain, identity


def curriculum(rng, progress):
    if progress < 0.2 or rng.random() < 0.25:
        return np.zeros(3)
    if progress >= 0.65 and rng.random() < 0.5:
        return np.array([0.0, 0.0, rng.choice([-1, 1]) * rng.uniform(0.15, 0.5)])
    return np.array([rng.uniform(0.03, 0.10), 0.0, 0.0])


def save_actor(path, actor, observations, actions, *, contract=None):
    """Store only numeric tensors and the robot contract in the portable actor file."""
    np.savez(
        path,
        identity=json.dumps(identity() if contract is None else contract),
        w1=actor[0].weight.detach().T.cpu().numpy(),
        b1=actor[0].bias.detach().cpu().numpy(),
        w2=actor[2].weight.detach().T.cpu().numpy(),
        b2=actor[2].bias.detach().cpu().numpy(),
        observations=observations.detach().cpu().numpy(),
        actions=actions.detach().cpu().numpy(),
    )


class PPO:
    """Shared two-layer PPO update. The caller owns rollouts, seeds and storage."""

    def __init__(self, seed, device="cpu", width=63, lr=0.001):
        import torch
        from torch import nn

        torch.set_num_threads(1)
        torch.manual_seed(seed)
        self.device = device

        def net(out):
            return nn.Sequential(nn.Linear(width, 64), nn.Tanh(), nn.Linear(64, out)).to(device)

        self.actor, self.critic = net(18), net(1)
        nn.init.orthogonal_(self.actor[-1].weight, gain=0.01)
        nn.init.zeros_(self.actor[-1].bias)
        self.log_std = nn.Parameter(torch.full((18,), -2.0, device=device))
        self.params = (
            list(self.actor.parameters()) + list(self.critic.parameters()) + [self.log_std]
        )
        self.optimizer = torch.optim.Adam(self.params, lr=lr)

    def update(self, observations, step, rollout=24):
        import torch
        from torch import nn
        from torch.distributions import Normal

        device = self.device
        actor, critic = self.actor, self.critic
        optimizer = self.optimizer
        before = [p.detach().clone() for p in actor.parameters()]
        history = []
        with torch.no_grad():
            for _ in range(rollout):
                inputs = torch.as_tensor(observations, dtype=torch.float32, device=device)
                if not torch.isfinite(inputs).all():
                    raise ValueError("观测存在非有限数")
                dist = Normal(actor(inputs), self.log_std.exp())
                actions = dist.sample()
                observations, rewards, alive = step(actions.cpu().numpy())
                history.append(
                    (
                        inputs,
                        actions,
                        dist.log_prob(actions).sum(-1),
                        critic(inputs).squeeze(-1),
                        torch.as_tensor(rewards, dtype=torch.float32, device=device),
                        torch.as_tensor(alive, dtype=torch.float32, device=device),
                    )
                )
            x, a, logp, values, rewards, alive = map(torch.stack, zip(*history, strict=True))
            if not torch.isfinite(rewards).all():
                raise ValueError("奖励存在非有限数")
            next_value = critic(
                torch.as_tensor(observations, dtype=torch.float32, device=device)
            ).squeeze(-1)
            gae = torch.zeros_like(next_value)
            adv = torch.empty_like(values)
            for t in reversed(range(len(history))):
                delta = rewards[t] + 0.99 * alive[t] * next_value - values[t]
                gae = delta + 0.99 * 0.95 * alive[t] * gae
                adv[t] = gae
                next_value = values[t]
            returns = adv + values
            adv = (adv - adv.mean()) / (adv.std() + 1e-6)
            x, a, logp, returns, adv = (v.flatten(0, 1) for v in (x, a, logp, returns, adv))
        for _ in range(5):
            for idx in torch.randperm(len(x), device=device).chunk(4):
                dist = Normal(actor(x[idx]), self.log_std.exp())
                ratio = (dist.log_prob(a[idx]).sum(-1) - logp[idx]).exp()
                surrogate = torch.minimum(ratio * adv[idx], ratio.clamp(0.8, 1.2) * adv[idx])
                value_loss = (critic(x[idx]).squeeze(-1) - returns[idx]).square().mean()
                loss = value_loss - surrogate.mean() - 0.01 * dist.entropy().sum(-1).mean()
                if not torch.isfinite(loss):
                    raise ValueError("PPO 损失存在非有限数")
                optimizer.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(self.params, 1.0, error_if_nonfinite=True)
                optimizer.step()
        with torch.no_grad():
            if not all(torch.isfinite(p).all() for p in self.params):
                raise ValueError("训练参数存在非有限数")
            delta = sum(
                (p - q).square().sum() for p, q in zip(actor.parameters(), before, strict=True)
            ).sqrt()
            self.inputs, self.outputs = x, actor(x)
        return dict(reward_mean=rewards.mean().item(), loss=loss.item(), weight_delta=delta.item())


def train(directory, seed, iterations, nenv, device):
    if device == "cuda" and platform.system() != "Linux":
        raise RuntimeError(
            "CUDA training requires Linux NVIDIA. Use --device cpu for a short PPO test."
        )
    import torch

    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("No CUDA device detected")
    if iterations < 1 or nenv < 1:
        raise ValueError("iterations and envs must be positive")
    learner = PPO(seed, device)
    rng = np.random.default_rng(seed)
    envs = [TASKS[TASK](load_model()) for _ in range(nenv)]
    commands = np.zeros((nenv, 3))
    ages = np.zeros(nenv, dtype=int)

    def reset(i):
        ages[i] = 0
        envs[i].reset(int(rng.integers(2**31)), Domain.sample(rng))
        commands[i] = 0

    def obs():
        return torch.as_tensor(
            np.stack([e.observe(c) for e, c in zip(envs, commands, strict=True)]), device=device
        )

    for i in range(nenv):
        reset(i)
    config = {
        "device": device,
        "torch": str(torch.__version__),
        "envs": nenv,
        "iterations": iterations,
        "rollout": 24,
        "epochs": 5,
        "minibatches": 4,
        "gamma": 0.99,
        "lam": 0.95,
        "clip": 0.2,
        "lr": 0.001,
        "seed": seed,
        "identity": identity(),
        "initial_domains": [asdict(e.domain) for e in envs],
    }
    (directory / "config.json").write_text(json.dumps(config, indent=2))

    def step(actions):
        rewards, alive = [], []
        for i, (env, a) in enumerate(zip(envs, actions, strict=True)):
            reward, stat = env.step(a, commands[i])
            ages[i] += 1
            done = stat["fall"] or ages[i] >= 600
            rewards.append(reward)
            alive.append(float(not done))
            if done:
                reset(i)
            elif ages[i] % 75 == 0:
                commands[i] = curriculum(rng, epoch / iterations)
        return obs(), rewards, alive

    for epoch in range(iterations):
        stats = dict(iteration=epoch + 1, **learner.update(obs(), step))
        with (directory / "metrics.jsonl").open("a") as stream:
            print(json.dumps(stats, allow_nan=False), file=stream)
        if (epoch + 1) % 100 == 0 or epoch + 1 == iterations:
            print(stats, flush=True)
            with torch.no_grad():
                save_actor(directory / "actor.npz", learner.actor, learner.inputs, learner.outputs)
            torch.save(
                {
                    "actor": learner.actor.state_dict(),
                    "critic": learner.critic.state_dict(),
                    "optimizer": learner.optimizer.state_dict(),
                    "log_std": learner.log_std.detach(),
                    "iteration": epoch + 1,
                    "config": config,
                },
                directory / "training.pt",
            )
    from .export import file_hash

    return dict(
        checkpoint_sha256=file_hash(directory / "actor.npz"),
        **stats,
        observations=iterations * 24 * nenv,
        device=device,
        version=str(torch.__version__),
        checkpoint=str(directory / "actor.npz"),
        training=str(directory / "training.pt"),
    )
