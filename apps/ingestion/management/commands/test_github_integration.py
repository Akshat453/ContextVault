from django.core.management.base import BaseCommand

from apps.documents.models import Document
from apps.ingestion.connectors.codebase_sync import CodebaseSyncPipeline
from apps.ingestion.embedder import EmbeddingGenerator
from apps.ingestion.loaders.code_extractor import CodeExtractor
from apps.ingestion.qdrant_service import QdrantService
from apps.retrieval.hybrid_search import HybridSearchEngine


class Command(BaseCommand):
    help = 'Test public GitHub code extraction and retrieval using the django/django repository.'

    def handle(self, *args, **options):
        import requests

        owner = 'django'
        repo = 'django'
        branch = 'main'
        files = [
            'django/db/migrations/executor.py',
            'django/db/migrations/loader.py',
            'django/db/migrations/operations/base.py',
            'django/db/backends/base/schema.py',
            'django/core/management/base.py',
        ]
        extractor = CodeExtractor()
        embedder = EmbeddingGenerator()
        qdrant = QdrantService()
        qdrant.create_collection()

        rendered_example = None
        upserts = []
        for index, file_path in enumerate(files):
            url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{file_path}"
            response = requests.get(url, timeout=30)
            response.raise_for_status()
            content = response.text
            github_url = f"https://github.com/{owner}/{repo}/blob/{branch}/{file_path}"
            units = extractor.extract_by_language(content, file_path, github_url, 'python')
            if not units:
                continue
            if rendered_example is None:
                rendered_example = units[0]['text_representation']
            for unit_index, unit in enumerate(units):
                unit['chunk_index'] = unit_index
                chunk_payload = extractor.build_chunk_dict(unit, repo_name=repo, org_name=owner)
                embedding = embedder.generate_embedding(chunk_payload['chunk_text'])
                point_id = qdrant.generate_point_id()
                metadata = chunk_payload['metadata']
                upserts.append({
                    'qdrant_point_id': point_id,
                    'embedding': embedding,
                    'chunk_text': chunk_payload['chunk_text'],
                    'chunk_index': chunk_payload['chunk_index'],
                    'document_id': f'public-{index}',
                    'document_title': f'{repo}/{file_path}',
                    'team_owner': 'Open Source',
                    'doc_category': Document.DocCategory.WIKI,
                    'source_type': Document.SourceType.GITHUB,
                    'metadata': metadata,
                })
        if rendered_example:
            self.stdout.write(self.style.SUCCESS('Example semantic text representation:'))
            self.stdout.write(rendered_example)
        qdrant.upsert_chunks(upserts)
        engine = HybridSearchEngine()
        results = engine.search(
            'how does Django handle database migrations?',
            top_k=3,
            filters={'source_type': 'github', 'file_type': 'code'},
        )
        self.stdout.write(self.style.SUCCESS('Top results:'))
        for result in results[:3]:
            self.stdout.write(
                f"- {result.get('document_title')} :: {result.get('github_url') or result.get('metadata', {}).get('github_url')}"
            )
