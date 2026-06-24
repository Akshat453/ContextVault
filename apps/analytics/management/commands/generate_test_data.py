import random
import datetime
import uuid
from django.utils import timezone
from django.core.management.base import BaseCommand
from apps.retrieval.models import SearchLog
from apps.analytics.models import Feedback

class Command(BaseCommand):
    help = "Generates 50 fake SearchLog records and 30 fake Feedback records spread across the last 30 days."

    def handle(self, *args, **options):
        # List of realistic query phrases
        queries = [
            "How to rollback a Kubernetes deployment?",
            "How do I renew our SSL certificate in staging?",
            "Where is the Helm chart for auth-service?",
            "How to resolve ORA-00942 table not found?",
            "What is the procedure for updating database schemas?",
            "How to spin up a local instance of frontend?",
            "Where are the SRE incident channels?",
            "Steps to configure Redis caching in Django",
            "How to create a new Kafka topic?",
            "What is the SLA for P1 incident resolution?",
            "How to renew Postgres DB credentials?",
            "Where are internal docker registries hosted?",
            "How to debug Celery memory leaks?",
            "How do I setup mock OAuth tokens for backend testing?",
            "Who owns the payments service component?"
        ]

        responses = [
            "To rollback a Kubernetes deployment, use: `kubectl rollout undo deployment/<service>`.",
            "SSL certificates are renewed automatically via Let's Encrypt in staging. Check credentials config.",
            "Helm charts for all services reside in the shared platform git repo under `/helm/charts/auth-service`.",
            "ORA-00942 indicates the user lacks privileges or the table doesn't exist. Check your db schema grants.",
            "Database migrations must be approved by the Database Guild. See schema change policy on wiki.",
            "Run `npm run dev` in the frontend directory. Make sure you set your env variables matching local config.",
            "SRE incident channels are `#incident-response` and `#incidents` on Slack.",
            "Add CACHES setting in Django settings with RedisCache backend and configure client location.",
            "Request Kafka topics via Terraform pull request to the platform repo under infrastructure folder.",
            "P1 incidents have a target resolution SLA of 30 minutes, P2 has 2 hours.",
            "Database credential renewal is automated via Vault. Fetch them using our platform CLI tool.",
            "Our internal Docker registry is hosted at `registry.corp.internal`. Authenticate via LDAP.",
            "Celery memory leaks can be mitigated by configuring `--max-tasks-per-child=100`.",
            "Generate mock JWTs using the `/api/test/jwt/` endpoint under debug mode.",
            "The Payments service is owned and maintained by the Transaction & Billing Team."
        ]

        # Titles for citation sources
        titles = [
            "Incident Response Runbook (Test)",
            "SRE Kubernetes Cheat Sheet",
            "Authentication Services Architecture",
            "Oracle Database Common Errors",
            "Relational Database Standards",
            "Frontend Quick Start Guide",
            "Security & Slack Guidelines",
            "Caching and Performance Optimization",
            "Kafka Cluster Management",
            "Engineering SLA Documents",
            "Vault Credentials Integration",
            "Docker Registry Internal Guide",
            "Celery Queue Management Runbook",
            "Auth Testing Reference Guide",
            "Engineering Teams & Components Owner Matrix"
        ]

        now = timezone.now()
        search_logs_created = []

        self.stdout.write("Generating fake SearchLog records...")
        
        # 1. Generate 50 SearchLog records
        for i in range(50):
            # Pick query and response index
            idx = random.randint(0, len(queries) - 1)
            query = queries[idx]
            response = responses[idx]
            citation_title = titles[idx]

            # Generate random timestamp spread over the last 30 days
            days_ago = random.randint(0, 30)
            hours_ago = random.randint(0, 23)
            minutes_ago = random.randint(0, 59)
            created_at = now - datetime.timedelta(days=days_ago, hours=hours_ago, minutes=minutes_ago)

            # Random confidence score, response times, and reranker scores
            confidence = round(random.uniform(0.15, 0.98), 4)
            response_time = random.randint(500, 4000)
            reranker_score = round(random.uniform(-2.0, 10.0), 4)

            # Chunks IDs
            chunk_ids = [str(uuid.uuid4()) for _ in range(random.randint(1, 5))]
            citations = [citation_title]

            # Save SearchLog
            log = SearchLog.objects.create(
                query_text=query,
                response_text=response,
                confidence_score=confidence,
                response_time_ms=response_time,
                retrieved_chunk_ids=chunk_ids,
                citation_sources=citations,
                top_reranker_score=reranker_score
            )
            
            # Manually override the auto_now_add field
            SearchLog.objects.filter(id=log.id).update(created_at=created_at)
            
            # Fetch updated log object
            log.refresh_from_db()
            search_logs_created.append(log)

        self.stdout.write(f"Successfully generated 50 SearchLog records.")
        self.stdout.write("Generating 30 fake Feedback records...")

        # 2. Pick 30 unique SearchLogs to add Feedback to
        logs_for_feedback = random.sample(search_logs_created, 30)
        feedback_comments = [
            "This answered my query perfectly.",
            "Command syntax worked without issues.",
            "Useful link provided.",
            "A bit generic but helpful.",
            "Did not resolve my error code.",
            "Answer was completely irrelevant.",
            "Incorrect team owner returned.",
            "Command threw a parameter error.",
            "Missing environment setup instructions."
        ]

        for log in logs_for_feedback:
            # High confidence log gets helpful rating mostly, low gets not_helpful
            if log.confidence_score > 0.5:
                rating = random.choice(['helpful', 'helpful', 'helpful', 'not_helpful'])
            else:
                rating = random.choice(['not_helpful', 'not_helpful', 'helpful'])

            comment = ""
            if rating == 'not_helpful' or random.random() > 0.6:
                comment = random.choice(feedback_comments)

            Feedback.objects.create(
                search_log=log,
                rating=rating,
                comment=comment,
                created_at=log.created_at + datetime.timedelta(minutes=random.randint(1, 15))
            )

        self.stdout.write("Successfully generated 30 Feedback records.")
        self.stdout.write(self.style.SUCCESS("All fake analytics data generated successfully!"))
