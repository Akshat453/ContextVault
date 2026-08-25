from django.test import SimpleTestCase

from apps.chat.citation_processor import CitationProcessor


class CitationProcessorGitHubTests(SimpleTestCase):
    def test_readme_chunk_renders_as_github_citation(self):
        result = CitationProcessor.extract_citations(
            "See the setup guide [1].",
            [
                {
                    "chunk_text": "## Setup\nRun docker compose up",
                    "document_id": "doc-1",
                    "document_title": "README.md",
                    "source_type": "github",
                    "metadata": {
                        "repo_name": "platform-api",
                        "file_path": "README.md",
                        "file_type": "readme",
                        "github_url": "https://github.com/acme/platform-api/blob/main/README.md",
                        "start_line": 1,
                        "end_line": 12,
                    },
                }
            ],
        )

        citation = result["citations"]["1"]
        self.assertEqual(citation["source_type"], "github")
        self.assertEqual(citation["file_type"], "readme")
        self.assertEqual(citation["repo_name"], "platform-api")
        self.assertEqual(citation["file_path"], "README.md")
        self.assertEqual(citation["start_line"], 1)
        self.assertEqual(citation["end_line"], 12)
        self.assertIsNone(citation["viewer_url"])

    def test_code_chunk_includes_file_path_and_line_range(self):
        result = CitationProcessor.extract_citations(
            "The auth flow is implemented here [1].",
            [
                {
                    "chunk_text": "Python function authenticate in auth/views.py...",
                    "document_id": "doc-2",
                    "document_title": "auth/views.py",
                    "source_type": "github",
                    "metadata": {
                        "repo_name": "platform-api",
                        "file_path": "backend/auth/views.py",
                        "file_type": "code",
                        "github_url": "https://github.com/acme/platform-api/blob/main/backend/auth/views.py#L20-L64",
                        "start_line": 20,
                        "end_line": 64,
                        "code_type": "function",
                    },
                }
            ],
        )

        citation = result["citations"]["1"]
        self.assertEqual(citation["file_path"], "backend/auth/views.py")
        self.assertEqual(citation["file_type"], "code")
        self.assertEqual(citation["start_line"], 20)
        self.assertEqual(citation["end_line"], 64)
        self.assertIn("platform-api", citation["github_url"])

    def test_config_chunk_is_not_treated_as_pdf(self):
        result = CitationProcessor.extract_citations(
            "Use this configuration [1].",
            [
                {
                    "chunk_text": "services:\n  web:\n    image: api",
                    "document_id": "doc-3",
                    "document_title": "docker-compose.yml",
                    "source_type": "github",
                    "metadata": {
                        "repo_name": "platform-api",
                        "file_path": "docker-compose.yml",
                        "file_type": "config",
                        "start_line": 1,
                        "end_line": 18,
                    },
                }
            ],
        )

        citation = result["citations"]["1"]
        self.assertEqual(citation["source_type"], "github")
        self.assertEqual(citation["file_type"], "config")
        self.assertIsNone(citation["viewer_url"])
        self.assertIsNone(citation["page_primary"])

    def test_pdf_citation_remains_unchanged(self):
        result = CitationProcessor.extract_citations(
            "Rollback steps are here [1].",
            [
                {
                    "chunk_text": "Rollback by running kubectl rollout undo",
                    "document_id": "doc-4",
                    "document_title": "Runbook.pdf",
                    "source_type": "pdf",
                    "page_primary": 4,
                    "page_numbers": [4],
                    "chunk_id": "chunk-1",
                }
            ],
        )

        citation = result["citations"]["1"]
        self.assertEqual(citation["source_type"], "pdf")
        self.assertEqual(citation["page_primary"], 4)
        self.assertIn("/documents/doc-4?page=4", citation["viewer_url"])

    def test_missing_github_metadata_uses_safe_defaults(self):
        result = CitationProcessor.extract_citations(
            "See the repo note [1].",
            [
                {
                    "chunk_text": "Some GitHub content",
                    "document_id": "doc-5",
                    "document_title": "notes.md",
                    "source_type": "github",
                    "metadata": {},
                }
            ],
        )

        citation = result["citations"]["1"]
        self.assertEqual(citation["repo_name"], "Unknown repo")
        self.assertEqual(citation["branch"], "main")
        self.assertEqual(citation["file_path"], "notes.md")
        self.assertEqual(citation["file_name"], "notes.md")
        self.assertEqual(citation["file_type"], "markdown")
