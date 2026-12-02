"""The modules the admin console shows: every folder of `modules/` that exposes a `contract.py`.

`admin_console` itself is in the list. A test compares this constant with the disk, so a new module cannot be
forgotten: a missing name fails the suite.
"""

MODULE_NAMES: tuple[str, ...] = (
    "admin_console",
    "agent",
    "audit",
    "dalila_activities",
    "dalila_assistant",
    "dalila_conversation",
    "dalila_data",
    "dalila_learning",
    "dalila_ontology",
    "dalila_semantic",
    "dalila_sources",
    "dalila_study",
    "dalila_tools",
    "dalila_widget",
    "grounding",
    "guards",
    "identity",
    "inference",
    "insights",
    "language",
    "ocr",
    "proc_assistant",
    "proc_contracts",
    "proc_conversation",
    "proc_drafts",
    "proc_evaluation",
    "proc_execution",
    "proc_importers",
    "proc_legal",
    "proc_legal_assistant",
    "proc_or",
    "proc_preparation",
    "proc_rules",
    "proc_watch",
    "retrieval",
    "voice",
)
