"""
EmbeddingGenerator — Converts text into 384-dimensional vectors using sentence-transformers.

==========================================================================
WHAT IS A 384-DIMENSIONAL VECTOR?
==========================================================================
Think of it like GPS coordinates — but instead of 2 dimensions (latitude,
longitude) describing a PHYSICAL location, we have 384 numbers describing
a MEANING location in "semantic space."

  2D GPS:    [37.7749, -122.4194]           → San Francisco
  384D embedding: [0.023, -0.156, ..., 0.087] → "How to deploy to Kubernetes"

Two texts with SIMILAR meanings will have vectors that are CLOSE together
in this 384-dimensional space. Qdrant finds "nearby" vectors using cosine
similarity — that's how semantic search works.

Example:
  "How to deploy to Kubernetes"  → vector A
  "Kubernetes deployment guide"  → vector B  (very close to A)
  "Italian pasta recipes"        → vector C  (far from A and B)

==========================================================================
WHY multi-qa-MiniLM-L6-cos-v1 SPECIFICALLY?
==========================================================================
  Model:       multi-qa-MiniLM-L6-cos-v1
  Dimensions:  384
  Speed:       ~2,500 sentences/sec on CPU
  Size:        ~80MB
  Trained on:  215M question-answer pairs from diverse sources

  WHY this model?
  1. "multi-qa" = trained specifically for QUESTION-ANSWERING retrieval.
     It understands that "How do I rollback?" is semantically close to
     "kubectl rollout undo deployment/myapp" even though they share few words.

  2. "MiniLM-L6" = 6 layers (small and fast). Good enough for our use case.
     Larger models (12+ layers) are marginally better but 4x slower.

  3. "cos-v1" = optimized for COSINE similarity (what Qdrant uses).
     The embeddings are normalized so cosine similarity = dot product.

  4. 384 dimensions is a great balance. 768+ dims are more expressive
     but use 2x memory and are slower to search in Qdrant.

  Alternatives and why we didn't pick them:
  - all-MiniLM-L6-v2: General-purpose, not QA-optimized. Lower recall.
  - all-mpnet-base-v2: 768 dims, 2x slower, marginally better quality.
  - OpenAI text-embedding-3-small: Great quality but costs $0.02/1M tokens.
    For an internship project, free is better.

==========================================================================
BI-ENCODER vs CROSS-ENCODER (WHY IT MATTERS)
==========================================================================
We use a BI-ENCODER here (sentence-transformers):
  - Encodes query and document INDEPENDENTLY into vectors
  - Fast: encode once, search millions of vectors in milliseconds
  - Used for: initial retrieval from Qdrant (find top 20 candidates)

Later, we'll use a CROSS-ENCODER (for reranking):
  - Takes query AND document TOGETHER as input
  - Slow: must process each (query, doc) pair individually
  - More accurate: sees the interaction between query and document
  - Used for: reranking top 20 → top 5 (much smaller set)

The two-stage pipeline: Bi-encoder (fast, rough) → Cross-encoder (slow, precise)

==========================================================================
WHY LOAD THE MODEL ONCE IN __init__?
==========================================================================
SentenceTransformer('model_name') does:
  1. Downloads the model from HuggingFace (~80MB) on first call
  2. Loads the PyTorch weights into memory
  3. Initializes the tokenizer

This takes ~2-5 seconds. If you did this inside generate_embedding(),
every single embedding would take 2+ seconds instead of ~2 milliseconds.
Loading once and reusing = ~1000x faster for batch processing.
"""

import logging
from typing import Optional

import numpy as np
from django.conf import settings
from django.core.cache import cache
from sentence_transformers import SentenceTransformer
from apps.core.cache_utils import EMBEDDING_CACHE_TTL_SECONDS, build_embedding_cache_key

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# MODULE-LEVEL SINGLETON (same pattern as OCR reader)
# ---------------------------------------------------------------------------
# WHY a module-level singleton for the embedding model?
# The model is ~80MB in memory. In a Celery worker processing many documents,
# we want ONE model instance shared across all tasks — not a new 80MB
# allocation for every document.
_embedding_model: Optional[SentenceTransformer] = None


def _get_embedding_model() -> SentenceTransformer:
    """Lazy-load the embedding model (singleton)."""
    global _embedding_model
    if _embedding_model is None:
        model_name = getattr(settings, 'EMBEDDING_MODEL', 'multi-qa-MiniLM-L6-cos-v1')
        logger.info(f"Loading embedding model: {model_name} (first-time load)...")
        _embedding_model = SentenceTransformer(model_name)
        logger.info(f"Embedding model loaded: {model_name}")
    return _embedding_model


class EmbeddingGenerator:
    """
    Generates 384-dimensional embeddings from text using sentence-transformers.

    Usage:
        embedder = EmbeddingGenerator()
        vector = embedder.generate_embedding("How to deploy to K8s?")
        # vector is a list of 384 floats
    """

    def __init__(self):
        """
        Initialize with the singleton embedding model.

        The model is loaded lazily on first use and shared across all
        EmbeddingGenerator instances in the same process.
        """
        self.model = _get_embedding_model()
        self.dimension = getattr(settings, 'EMBEDDING_DIMENSION', 384)
        logger.info(
            f"EmbeddingGenerator ready: model={self.model.get_sentence_embedding_dimension()}d"
        )

    def generate_embedding(self, text: str, *, use_cache: bool = True) -> list[float]:
        """
        Generate a single embedding vector for one text string.

        Args:
            text: The text to embed (a chunk, a query, etc.)

        Returns:
            List of 384 floats — the embedding vector.

        Under the hood, model.encode():
          1. Tokenizes the text into subword tokens
          2. Passes tokens through the MiniLM transformer (6 layers)
          3. Mean-pools the last hidden state across all tokens
          4. Normalizes the resulting vector to unit length
          5. Returns a numpy array of shape (384,)
        """
        if not text or not text.strip():
            logger.warning("Empty text provided for embedding, returning zero vector")
            return [0.0] * self.dimension

        cache_key = build_embedding_cache_key(text)
        if use_cache:
            cached_embedding = cache.get(cache_key)
            if cached_embedding is not None:
                return list(cached_embedding)

        # model.encode() returns a numpy array of shape (384,)
        # convert_to_numpy=True is the default, but explicit is better.
        # normalize_embeddings=True ensures unit vectors for cosine similarity.
        embedding = self.model.encode(
            text,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )

        # Convert numpy array to Python list (JSON-serializable for Qdrant)
        embedding_list = embedding.tolist()
        if use_cache:
            cache.set(cache_key, embedding_list, timeout=EMBEDDING_CACHE_TTL_SECONDS)
        return embedding_list

    def generate_batch_embeddings(self, texts: list[str]) -> list[list[float]]:
        """
        Generate embeddings for multiple texts at once (MUCH faster than one-by-one).

        Args:
            texts: List of text strings to embed.

        Returns:
            List of embedding vectors (each is a list of 384 floats).

        WHY BATCH IS FASTER:
          Batch processing is faster because:
          1. GPU/CPU parallelism: Modern hardware processes matrices, not
             individual vectors. A batch of 32 texts is processed in nearly
             the same time as 1 text.
          2. Reduced overhead: Each encode() call has fixed overhead
             (tokenizer startup, memory allocation). One call with 100 texts
             pays this overhead once instead of 100 times.
          3. Better cache utilization: Processing similar-length texts together
             improves CPU cache hit rates.

          Benchmarks (CPU, MiniLM):
            One-by-one (100 texts): ~5 seconds
            Batch (100 texts):      ~0.5 seconds  → 10x faster
        """
        if not texts:
            return []

        # Filter out empty strings but keep track of their positions
        # so we can insert zero vectors back in the right spots
        valid_indices = []
        valid_texts = []
        for i, text in enumerate(texts):
            if text and text.strip():
                valid_indices.append(i)
                valid_texts.append(text)

        if not valid_texts:
            return [[0.0] * self.dimension] * len(texts)

        logger.info(f"Generating batch embeddings for {len(valid_texts)} texts...")

        # batch_size=32 is optimal for CPU. For GPU, use 64-128.
        # show_progress_bar=False because we handle progress in the pipeline.
        embeddings = self.model.encode(
            valid_texts,
            batch_size=32,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )

        # Build result list with zero vectors for empty inputs
        result = [[0.0] * self.dimension] * len(texts)
        for idx, valid_idx in enumerate(valid_indices):
            result[valid_idx] = embeddings[idx].tolist()

        logger.info(f"Batch embedding complete: {len(valid_texts)} vectors generated")
        return result
