"""Registry of QA Sentinel sub-agents, in lifecycle order (downstream agents read upstream outputs)."""
from .automation import AutomationEngineer
from .base import STAGES, Agent, AgentResult, Artifact, Finding, RunContext
from .defects import DefectIntelligence
from .delivery_risk import DeliveryRisk
from .execution import ExecutionAnalyst
from .exploratory import ExploratoryScout
from .hygiene import HygieneReviewer
from .reporting import RegressionReporting, ReleaseGate
from .requirements import RequirementReviewer
from .test_design import TestDesigner

REGISTRY: list[Agent] = [
    RequirementReviewer(), DeliveryRisk(),            # plan
    TestDesigner(), HygieneReviewer(),                # design
    AutomationEngineer(), ExploratoryScout(),         # automate
    ExecutionAnalyst(),                               # execute
    DefectIntelligence(),                             # analyze
    RegressionReporting(), ReleaseGate(),             # release (reads everything above)
]
BY_ID = {a.id: a for a in REGISTRY}

__all__ = ["REGISTRY", "BY_ID", "STAGES", "Agent", "AgentResult", "Artifact", "Finding", "RunContext"]
