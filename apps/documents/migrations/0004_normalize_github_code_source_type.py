from django.db import migrations, models


def normalize_github_code_documents(apps, schema_editor):
    Document = apps.get_model("documents", "Document")
    Chunk = apps.get_model("ingestion", "Chunk")

    github_code_documents = Document.objects.filter(source_type="github_code")
    for document in github_code_documents.iterator():
        metadata = dict(document.metadata or {})
        metadata.setdefault("file_type", "code")
        metadata.setdefault("source_type", "github")

        document.source_type = "github"
        document.metadata = metadata
        document.save(update_fields=["source_type", "metadata", "updated_at"])

        for chunk in Chunk.objects.filter(document_id=document.id).iterator():
            chunk_metadata = dict(chunk.metadata or {})
            chunk_metadata.setdefault("file_type", "code")
            chunk_metadata["source_type"] = "github"
            chunk.metadata = chunk_metadata
            chunk.save(update_fields=["metadata"])


class Migration(migrations.Migration):

    dependencies = [
        ("ingestion", "0005_chunk_metadata_githuborgsyncconfig_and_more"),
        ("documents", "0003_document_github_code_source_type"),
    ]

    operations = [
        migrations.RunPython(normalize_github_code_documents, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="document",
            name="source_type",
            field=models.CharField(
                choices=[
                    ("pdf", "PDF Document"),
                    ("markdown", "Markdown File"),
                    ("github", "GitHub README / Wiki"),
                    ("confluence", "Confluence Page"),
                    ("email", "Email Thread"),
                ],
                db_index=True,
                default="pdf",
                help_text="Where this document came from (pdf, github, etc.)",
                max_length=20,
            ),
        ),
    ]
