"""Planning for unattended sessions: understanding an objective, choosing between strategies, remembering how they
turned out, and algorithms compared in simulation (``simulate``, never imported by the runtime).

Nothing here executes anything or grants anything. The session engine asks for an order and a prediction; every action
still passes the executor's own authorization, limits and emergency stop. Nothing here changes model weights.
"""
