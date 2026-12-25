"""SIA — Self-Improving Agentic learning platform (v2).

Layering, outermost last:
    sia.models        entities (behaviour), ORM mapping, repositories
    sia.services      domain services: mastery, scheduling, planning, LLM ports
    sia.views         presenters and API contracts
    sia.controllers   HTTP controllers (FastAPI routers) and app wiring
    sia.db            schema migrations, engine/session, seed curriculum
"""

__version__ = "2.0.0"
