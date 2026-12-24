"""Optional performance adapters for the engineering agent.

Every module here plugs into an existing extension point (a constructor argument of ``EngineeringAgent``, ``Router``
or a provider) and leaves the shared modules untouched. Nothing here can approve an action, widen a permission,
skip a verification or change what a repair does:

    fastnet        the diagnosis network from a compact binary cache; same outputs
    memory_index   procedural memory with an in-memory index; same answers
    decide         one-pass hypothesis ranking; same ranking (for the owners of knowledge.py / loop.py)
    planner        shorter, cache-friendly prompts for the local or remote model, no repeated questions
    procedures     verified edits stored as project-independent templates, tried before asking a model
    local_llm      the local model in about half the memory; same answers; optional warm-up
    parallel       independent objectives side by side, one agent and one folder each
    resources      usable CPUs and memory, and how many objectives and model threads they allow
    accounting     time, CPU, memory, tokens and money per objective

``benchmarks/performance`` measures each against the unmodified code. Standard library only.
"""
