"""Composition root: dependencies and resource ownership are explicit."""

from contextlib import ExitStack

from app.agents.advisor import init_advisor
from app.agents.orchestrator import ChatService, init_motor_agent
from app.infra.database import Database
from app.infra.object_store import ObjectStore
from app.providers import DemoProvider, HttpProvider
from app.providers.model_gateway import ModelGateway
from app.providers.native import NativeProvider
from app.rag.embedding import build_embedding
from app.rag.generation import GroundedAnswer
from app.rag.repository import KnowledgeRepository
from app.rag.reranking import HttpReranker
from app.rag.retrieval import HybridRetriever
from app.rag.service import KnowledgeService
from app.rag.vector_store import VectorStore
from app.repositories.auth import AuthRepository
from app.repositories.cases import CaseRepository
from app.services.advisor import AdvisorService
from app.services.batch import BatchService
from app.services.documents import DocumentService
from app.services.handoff import HandoffService
from app.services.intake import IntakeService
from app.services.payments import PaymentService
from app.services.plans import PlanService
from app.services.quotes import QuoteService
from app.services.workflow import WorkflowService


class Container:
    def __init__(self, settings, provider=None, embedding=None, reranker=None, models=None):
        self.resources = ExitStack()
        self.settings = settings
        try:
            self.db = Database(settings)
            self.resources.callback(self.db.close)
            self.db.check()
            self.objects = ObjectStore(settings)
            self.resources.callback(self.objects.close)
            self.objects.initialize()
            self.vectors = VectorStore(settings)
            self.resources.callback(self.vectors.close)
            self.vectors.initialize()
            self.models = models or ModelGateway(settings)
            self.resources.callback(self.models.close)
            self.embedding = embedding or build_embedding(settings, self.models)
            self.reranker = reranker or (
                HttpReranker(settings, self.models) if settings.reranker_enabled else None
            )
            self.generator = GroundedAnswer(settings, self.models)
            self.cases = CaseRepository(self.db)
            self.provider = provider or self.build_provider(settings)
            self.auth = AuthRepository(
                self.db,
                settings.auth_tokens_map,
                demo_allowed=settings.demo_allowed and self.provider.mode == "demo",
            )
            if hasattr(self.provider, "close"):
                self.resources.callback(self.provider.close)
            self.handoffs = HandoffService(self.cases, self.provider)
            self.intake = IntakeService(self.cases, self.provider, self.handoffs)
            self.plans = PlanService(self.cases, self.provider, self.handoffs)
            self.quotes = QuoteService(self.cases, self.provider, self.handoffs)
            self.payments = PaymentService(self.cases, self.provider)
            self.documents = DocumentService(self.cases, self.provider, self.objects, settings)
            self.workflow = WorkflowService(
                self.cases, self.plans, self.quotes, self.payments, self.handoffs
            )
            self.batch = BatchService(self.cases, self.intake, self.plans, self.workflow)
            self.knowledge_repository = KnowledgeRepository(self.db)
            retriever = HybridRetriever(
                self.knowledge_repository, self.vectors, self.embedding, settings, self.reranker
            )
            self.knowledge = KnowledgeService(retriever, self.generator, settings)
            self.advisor = AdvisorService(
                self.cases, init_advisor(self.knowledge), allow_unreviewed=settings.demo_allowed
            )
            self.chat = ChatService(
                self.cases,
                init_motor_agent(
                    self.workflow,
                    self.plans,
                    self.handoffs,
                    self.knowledge,
                    settings,
                    self.models,
                ),
            )
        except Exception:
            self.close()
            raise

    def build_provider(self, settings):
        if settings.provider_mode == "demo":
            return DemoProvider()
        if settings.provider_mode == "native":
            return NativeProvider(settings, self.models, self.cases)
        return HttpProvider(settings, self.objects)

    def close(self):
        self.resources.close()
