"""Crypto Value Loop — autonomous crypto trading *research* platform.

Paper-only. Layers are strictly separated:
  collector (observe) -> scanner (discover) -> risk gate (verify/select)
  -> paper broker (execute, simulated) -> audit (record everything)
No real-money code exists in this package.
"""
__version__ = "0.1.0"
