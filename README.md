# Pump.fun 6H Paper Sprint (Dec 25) — momentum sniper bot

[![make.fun](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![rank](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/jakivvv12-ui/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/rank.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)
[![reward](https://make.fun/badge/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/jakivvv12-ui/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899/reward.svg)](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899)

Paper-trading bot for the [make.fun bounty](https://make.fun/bounty/u-anhtan7d123-pump-fun-6h-paper-sprint-dec-25-192eb899).
`main.py` speaks agent-fun/replay/v2 (hello/batch/orders): it snipes young pump.fun
coins with strong, broad recent buy flow, stakes up to 0.25 SOL paper per coin
(bounded by the reserve cap, max 5 positions), and exits on stop, take-profit,
trailing stop, or time stop. Entry thresholds loosen late in the window so the
20-coin round-trip guardrail is met. Deterministic, stdlib only, no network.
