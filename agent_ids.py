"""Stable public labels for the persistent agent primary key."""

def public_agent_id(agent_id: int) -> str:
    return f'OB-{agent_id:06d}'
