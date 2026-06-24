"""
Management Command: test_answer

Runs the complete RAG pipeline end-to-end:
  Query → Retrieve → Rerank → Prompt → Groq → Citations → Display

Usage:
    python manage.py test_answer "How to rollback a Kubernetes deployment?"
    python manage.py test_answer "What is the incident response process?"
    python manage.py test_answer "some random unrelated question"  # Tests fallback
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Test the full RAG answer generation pipeline'

    def add_arguments(self, parser):
        parser.add_argument('query', type=str, help='The question to answer')
        parser.add_argument(
            '--no-llm', action='store_true',
            help='Skip the LLM call — only show retrieval results',
        )

    def handle(self, *args, **options):
        query = options['query']

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('RAG ANSWER GENERATION — END-TO-END TEST'))
        self.stdout.write(self.style.SUCCESS(f'Query: "{query}"'))
        self.stdout.write(self.style.SUCCESS('=' * 70))

        # =====================================================================
        # RUN THE FULL PIPELINE
        # =====================================================================
        self.stdout.write('\n🚀 Running full AnswerGenerator.answer()...')
        self.stdout.write('   (Retrieval + Reranking + Groq Llama 3.3 70B + Citations)\n')

        from apps.chat.answer_generator import AnswerGenerator
        generator = AnswerGenerator()
        result = generator.answer(query)

        # =====================================================================
        # DISPLAY: THE ANSWER
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO('📝 ANSWER'))
        self.stdout.write('-' * 60)

        if result['is_fallback']:
            self.stdout.write(self.style.WARNING('  [FALLBACK — LLM was NOT called]'))

        self.stdout.write(f"\n{result['answer']}\n")

        # =====================================================================
        # DISPLAY: CITATIONS
        # =====================================================================
        if result['citations']:
            self.stdout.write(self.style.HTTP_INFO('\n📚 CITATIONS'))
            self.stdout.write('-' * 60)
            for num, citation in result['citations'].items():
                self.stdout.write(
                    f"  [{num}] {citation['document_title']} "
                    f"— {citation['team_owner']} ({citation['doc_category']})"
                )
                preview = citation['chunk_preview'][:80].replace('\n', ' ')
                self.stdout.write(f"      \"{preview}...\"")

        # =====================================================================
        # DISPLAY: SOURCES
        # =====================================================================
        if result['sources']:
            self.stdout.write(self.style.HTTP_INFO('\n📄 UNIQUE SOURCE DOCUMENTS'))
            self.stdout.write('-' * 60)
            for src in result['sources']:
                self.stdout.write(
                    f"  • {src['document_title']} "
                    f"— {src['team_owner']} ({src['doc_category']})"
                )

        # =====================================================================
        # DISPLAY: METRICS
        # =====================================================================
        self.stdout.write(self.style.HTTP_INFO('\n📊 METRICS'))
        self.stdout.write('-' * 60)

        self.stdout.write(f"  Confidence:       {result['confidence']:.2f} ({result['confidence_level'].upper()})")
        self.stdout.write(f"  Chunks used:      {result['chunks_used']}")
        self.stdout.write(f"  Is fallback:      {result['is_fallback']}")

        if not result['is_fallback'] and not result['error']:
            self.stdout.write(f"  Model:            {result['model']}")
            self.stdout.write(f"  Prompt tokens:    {result['prompt_tokens']}")
            self.stdout.write(f"  Completion tokens:{result['completion_tokens']}")
            self.stdout.write(f"  Total tokens:     {result['tokens_used']}")

            # Cost estimation (Groq free tier)
            input_cost = result['prompt_tokens'] * 0.05 / 1_000_000
            output_cost = result['completion_tokens'] * 0.08 / 1_000_000
            total_cost = input_cost + output_cost
            self.stdout.write(f"  Estimated cost:   ${total_cost:.6f} (FREE tier: $0.00)")
            self.stdout.write(f"    Input:          ${input_cost:.6f} ({result['prompt_tokens']} tokens × $0.05/1M)")
            self.stdout.write(f"    Output:         ${output_cost:.6f} ({result['completion_tokens']} tokens × $0.08/1M)")

        self.stdout.write(self.style.HTTP_INFO('\n⏱️  TIMING'))
        self.stdout.write('-' * 60)
        self.stdout.write(f"  Retrieval:        {result['retrieval_time_ms']}ms")
        self.stdout.write(f"  LLM:              {result['llm_time_ms']}ms")
        self.stdout.write(f"  Total:            {result['total_time_ms']}ms")

        if result['error']:
            self.stdout.write(self.style.ERROR(f"\n❌ Error: {result['error']}"))

        self.stdout.write(self.style.SUCCESS('\n' + '=' * 70))
        self.stdout.write(self.style.SUCCESS('RAG PIPELINE TEST COMPLETE'))
        self.stdout.write(self.style.SUCCESS('=' * 70 + '\n'))
